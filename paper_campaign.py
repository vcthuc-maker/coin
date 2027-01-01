"""One-time V13-only paper campaign migration; requires the worker's exclusive lock.

The predecessor is copied with SQLite's backup API and checked before changing
any ledger rows. A crash before commit leaves the old ledger intact. The live
database path, scheduled task, cloud configuration and quote/risk logic stay put.
"""
from __future__ import annotations
import copy, json, time, uuid
from pathlib import Path
import paper_survival as paper
import paper_adaptive as adaptive
from paper_backup import copy_db

CAMPAIGN = 'v13-independent-1'
ENGINE = 15


def measured_v13(f, now):
    """Retain V13 forward observations, including censoring, never legacy rows."""
    if (f.get('collector_engine') != ENGINE or f.get('strategy_version') != paper.STRATEGY_VERSION
            or f.get('adaptive_revision') != adaptive.REVISION
            or not adaptive.valid_group(f.get('adaptive_group'))
            or not isinstance(f.get('coin'), str)
            or not isinstance(f.get('adaptive_profiles'), list)
            or not adaptive.numeric(f.get('entry_ts'))
            or not adaptive.numeric(f.get('signal_ts'))
            or not 0 < f['signal_ts'] <= f['entry_ts'] <= now):
        return None
    f = copy.deepcopy(f)
    # A pending forecast cannot bridge downtime or be executed after the reset.
    if f.get('status') == 'open':
        f.update(status='missing_gap', completed_at=now)
        f.pop('return_pct', None)
    if f.get('status') not in adaptive.COMPLETED | {'missing_gap'}:
        return None
    if (not adaptive.numeric(f.get('completed_at'))
            or not f['entry_ts'] <= f['completed_at'] <= now):
        return None
    if f['status'] in adaptive.COMPLETED and not adaptive.numeric(f.get('return_pct')):
        return None
    f.update(paper_opened=False, imported_research=True,
             entry_decision='Mẫu nghiên cứu V13 lưu lại; không thuộc sổ vốn mới')
    return f


def _qualified(m):
    try:
        return isinstance(m, dict) and adaptive.v13_qualified(m)
    except (KeyError, TypeError, ValueError):
        return False


def migrated_adaptive(old, rows, now):
    """Keep V13 cohort boundaries and retry decisions; never inherit a legacy permit."""
    state = adaptive.fresh_state(now)
    state['v13_only'] = True
    old = old if isinstance(old, dict) and old.get('revision') == adaptive.REVISION else {}
    old_groups = old.get('groups', {})
    buckets = {}
    for f in rows:
        buckets.setdefault(f['adaptive_group'], []).append(f)
    for key in sorted(set(buckets) | set(old_groups)):
        if not adaptive.valid_group(key):
            continue
        previous = old_groups.get(key, {})
        shadow = previous.get('v13_shadow')
        samples = buckets.get(key, [])
        if not samples and not isinstance(shadow, dict) and previous.get('profile') not in adaptive.V13_PROFILE_NAMES:
            continue
        start = int(min((f['entry_ts'] for f in samples), default=now)) - 1
        g = adaptive.init_group(now)
        # Existing, explicitly qualified V13 permit only. Recheck its actual
        # original future cohort, not a new retrospective split.
        activated = previous.get('activated_at')
        selected = previous.get('selected_at')
        verified = previous.get('last_verified_at', activated)
        profile = previous.get('profile')
        active = (previous.get('stage') == 'active' and profile in adaptive.V13_PROFILE_NAMES
                  and all(adaptive.numeric(v) for v in (selected, activated, verified))
                  and 0 < selected < activated <= verified <= now
                  and now - verified < adaptive.VALIDITY
                  and _qualified(previous.get('training')) and _qualified(previous.get('validation'))
                  and _qualified(adaptive.v13_report(samples, profile, selected, activated)))
        # Re-evaluate recent actual performance using the previous saved guard:
        # a group known to have failed must not be relaunched on the new balance.
        prior_actual = previous.get('actual') or {}
        if prior_actual.get('n', 0) >= 10 and (prior_actual.get('wins', 0) / prior_actual['n'] < adaptive.TARGET_WIN or prior_actual.get('net_usdt', 0) <= 0):
            active = False
        if active:
            g.update({k: copy.deepcopy(previous[k]) for k in
                      ('stage','profile','training','validation','selected_at','activated_at','last_verified_at','monitor')
                      if k in previous})
            g['reason'] = 'V13 đã kiểm chứng trước đây; tiếp tục giám sát trên sổ mới'
        if isinstance(shadow, dict):
            ss, retry = shadow.get('started_at'), shadow.get('retry_at')
            valid_time = adaptive.numeric(ss) and 0 < ss <= now and adaptive.numeric(retry)
            if valid_time and shadow.get('stage') == 'collect':
                g['v13_shadow'] = adaptive.shadow_reset(ss, 'Tiếp tục thu mẫu V13', max(0, retry-ss))
            elif (valid_time and shadow.get('stage') == 'validate'
                  and shadow.get('profile') in adaptive.V13_PROFILE_NAMES
                  and adaptive.numeric(shadow.get('selected_at'))
                  and ss < shadow['selected_at'] <= now
                  and now-shadow['selected_at'] < adaptive.VALIDITY
                  and _qualified(shadow.get('training'))
                  and _qualified(adaptive.v13_report(samples, shadow['profile'], ss, shadow['selected_at']))):
                g['v13_shadow'] = copy.deepcopy(shadow)
            else:
                # Do not recycle a failed, expired or unverifiable cohort.
                g['v13_shadow'] = adaptive.shadow_reset(now, 'Cohort cũ không đủ kiểm chứng; thu mẫu mới', adaptive.RETRY)
        else:
            g['v13_shadow'] = adaptive.shadow_reset(start, 'Giữ mẫu V13, chọn trên tập học; kiểm chứng phải ở tương lai')
        if not active and previous.get('profile') in adaptive.V13_PROFILE_NAMES and previous.get('stage') == 'active':
            # No valid permit and no automatic reuse of its original holdout.
            g['v13_shadow'] = adaptive.shadow_reset(now, 'Quyền V13 cũ không thể xác minh lại; thu mẫu mới', adaptive.RETRY)
        retired = previous.get('last_retired') or {}
        if not active and retired.get('profile') in adaptive.V13_PROFILE_NAMES:
            retirement = previous.get('training_from')
            if not adaptive.numeric(retirement) or retirement > now:
                retirement = now
            if g['v13_shadow']['started_at'] < retirement:
                g['v13_shadow'] = adaptive.shadow_reset(retirement, 'Giữ nguyên quyết định khóa V13', adaptive.RETRY)
        state['groups'][key] = g
    return state


def prepare(path=None, now=None):
    """Return (account, archive_path, imported_count); safe on every restart."""
    path = Path(path or paper.DB)
    now = int(time.time() if now is None else now)
    existed = path.is_file()
    with paper.connect(path) as db:
        old = paper.load_account(db)
        if old.get('campaign') == CAMPAIGN:
            return old, None, 0
        if old.get('heartbeat',0)>now:
            raise RuntimeError('Local clock precedes ledger heartbeat; correct the clock before reset')
        # Do not silently reset a different future campaign.
        if old.get('campaign'):
            raise RuntimeError('Unrecognized paper campaign: refusing to reset')
    archive = None
    if existed:
        folder = path.parent / 'archive'
        folder.mkdir(parents=True, exist_ok=True)
        archive = folder / f'pre-v13-{now}-{uuid.uuid4().hex[:8]}.sqlite3'
        if not copy_db(path, archive):
            raise RuntimeError('Could not archive existing ledger; no reset applied')
    with paper.connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        old = paper.load_account(db)
        if old.get('campaign') == CAMPAIGN:
            return old, archive, 0
        if old.get('campaign'):
            raise RuntimeError('Unrecognized paper campaign: refusing to reset')
        saved = []
        for (raw,) in db.execute("SELECT payload FROM forecasts WHERE json_extract(payload,'$.collector_engine')=15"):
            f = measured_v13(json.loads(raw), now)
            if f is not None:
                saved.append(f)
        a = paper.initial()
        a.update(campaign=CAMPAIGN, campaign_started_at=now, account_id=uuid.uuid4().hex,
                 strategy_version=paper.STRATEGY_VERSION, heartbeat=now, last_equity=now,
                 last_reason='Sổ V13 mới — chờ dữ liệu và hồ sơ V13 đạt kiểm chứng',
                 feed={'engine_revision':ENGINE,'ws':False},
                 adaptive=migrated_adaptive(old.get('adaptive'), saved, now))
        if old.get('account_id') and old.get('heartbeat'):
            a.update(previous_account_id=old['account_id'], previous_heartbeat=old['heartbeat'],
                     previous_closed=old.get('closed',0))
        for table in ('forecasts','trades','equity','decision_log'):
            db.execute('DELETE FROM '+table)
        for f in saved:
            paper.save_forecast(db, f)
        db.execute('INSERT INTO equity VALUES (?,?,?,?)',(now,paper.START,paper.START,1))
        paper.save_account(db,a)
        return a, archive, len(saved)
