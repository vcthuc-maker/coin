"""V5 continuous observation journal. No trade execution or pump probability.

Public market snapshots and confirmed candles remain separate. SQLite preserves
observations across page reruns; the optional background JSON checkpoint is a
coarse, explicitly identified fallback, not a real-time market feed.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get('PREPUMP_TRACKER_DB', str(ROOT / 'data' / 'continuous_tracker' / 'tracker.sqlite3')))
CHECKPOINT = ROOT / 'data' / 'mexc_top_gainers' / 'tracker_v5.json'
WINDOWS = {1: 30, 3: 55, 5: 90, 15: 180, 30: 240, 60: 360}
OUTCOMES = {5: 90, 15: 180, 30: 240, 60: 360, 240: 900}
WATCH_SECONDS = 2 * 3600
FOLLOW_SECONDS = 4 * 3600 + 900
RETENTION = 7 * 86400
CANDLE_FRESH = 180
TICK_FRESH = 60
TICK_MIN_INTERVAL = 10
SNAPSHOT_RETENTION = 4300
INVALID = 'SUY YẾU / VÔ HIỆU'
WAIT = 'TĂNG TỐC — CHỜ XÁC MINH'
BASE = 'NÉN GIÁ'
EARLY = 'DẤU HIỆU PRE-PUMP'
BREAK = 'BẮT ĐẦU BREAKOUT'
TREND = 'DUY TRÌ ĐÀ TĂNG'
HOT = 'TĂNG XA — RỦI RO CAO'
PAUSE = 'ĐÀ TĂNG CHẬM / THEO DÕI'


def num(v):
    try:
        n = float(v)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError, OverflowError):
        return None


def positive(v):
    n = num(v)
    return n if n is not None and n > 0 else None


def change(price, ref):
    p, r = positive(price), positive(ref)
    return round((p/r-1)*100, 4) if p is not None and r is not None else None


def ge(v, x):
    return v is not None and v >= x


def le(v, x):
    return v is not None and v <= x


# Heuristic exclusions only; never claim this is a verified asset-type registry.
NON_CRYPTO = {'CL','GC','SI','NG','ES','NQ','YM','DXY','SPX','NVDA','NVIDIA','MU','TSLA','AAPL','MSFT',
              'GOOGL','GOOG','AMZN','META','NFLX','AMD','INTC','COIN','MSTR','QQQ','SPY','SHELL','SOXS',
              'SOXL','SKHYNIX','BABA','PLTR','HOOD','XOM','USO','SLV','GLD','SNDK','BITO'}


def crypto_candidate(coin):
    c=str(coin).upper().removesuffix('_USDT')
    return bool(c) and c not in NON_CRYPTO and not c.endswith(('STOCK','ETF','INDEX')) and not c.startswith(('XAU','XAG','USOIL','UKOIL'))


def compact(markets):
    out = {}
    for c, r in markets.items():
        if not crypto_candidate(c): continue
        p = positive(r.get('price'))
        if p is None:
            continue
        out[str(c)] = {'p': p, 'q': num(r.get('turnover24_usdt')), 'ch': num(r.get('change24_pct')),
                       'oi': num(r.get('oi_contracts')), 'f': num(r.get('funding_pct')),
                       'hi': positive(r.get('high24')), 'lo': positive(r.get('low24'))}
    return out


def _dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


@contextlib.contextmanager
def connection(path=None):
    path = Path(path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=8)
    try:
        con.execute('PRAGMA busy_timeout=8000')
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('CREATE TABLE IF NOT EXISTS snapshots (ts INTEGER PRIMARY KEY, payload TEXT NOT NULL)')
        con.execute('CREATE TABLE IF NOT EXISTS episodes (id TEXT PRIMARY KEY, coin TEXT NOT NULL, start INTEGER NOT NULL, last INTEGER NOT NULL, payload TEXT NOT NULL)')
        con.execute('CREATE INDEX IF NOT EXISTS episodes_start ON episodes(start)')
        con.execute('CREATE TABLE IF NOT EXISTS candles (coin TEXT PRIMARY KEY, bar INTEGER NOT NULL, payload TEXT NOT NULL)')
        con.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, val TEXT NOT NULL)')
        con.commit()
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def _meta(con, key, default=None):
    row = con.execute('SELECT val FROM meta WHERE key=?', (key,)).fetchone()
    return json.loads(row[0]) if row else default


def _set_meta(con, key, val):
    con.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, _dump(val)))


def _save(con, e):
    con.execute('INSERT OR REPLACE INTO episodes VALUES (?,?,?,?,?)',
                (e['id'], e['coin'], e['start'], e['last'], _dump(e)))


def _read_episodes(con, since):
    return [json.loads(x[0]) for x in con.execute('SELECT payload,coin FROM episodes WHERE start>=? ORDER BY start DESC', (since,)) if crypto_candidate(x[1])]


def _references(con, now):
    refs = {}
    for minutes, tolerance in WINDOWS.items():
        target = now-minutes*60
        row = con.execute('SELECT ts,payload FROM snapshots WHERE ts BETWEEN ? AND ? AND ts<? ORDER BY ABS(ts-?) LIMIT 1',
                          (target-tolerance, target+tolerance, now, target)).fetchone()
        refs[minutes] = (row[0], json.loads(row[1])) if row else (None, {})
    return refs


def observed_metrics(c, row, refs, now):
    out = {'price': row['p'], 'turnover24': row['q'], 'change24': row['ch'],
           'oi': row['oi'], 'funding': row['f'], 'drawdown24': (None if row['hi'] is None or row['hi'] < row['p'] else round(-change(row['p'], row['hi']), 3)),
           'returns': {}, 'reference_age': {}, 'oi5': None}
    for m, (ts, data) in refs.items():
        old = data.get(c, {})
        out['returns'][str(m)] = change(row['p'], old.get('p'))
        out['reference_age'][str(m)] = now-ts if ts is not None and positive(old.get('p')) else None
        if m == 5 and row['oi'] is not None:
            out['oi5'] = change(row['oi'], old.get('oi'))
    return out


def candle_record(m, now):
    if not isinstance(m, dict):
        return None
    ts = num(m.get('closed_ts'))
    if ts is None or not 0 <= now-ts <= CANDLE_FRESH:
        return None
    keys = ('1m', '3m', '5m', '15m', '30m', '60m', 'rvol', 'rvol1m', 'rvol5m', 'rvol15m',
            'volume5m', 'base_width', 'distance', 'held', 'wick', 'close_price', 'base_high', 'base_low',
            'buy_share', 'ema_spread_pct', 'ema_prior_spread_pct')
    result = {k: num(m.get(k)) for k in keys}
    result['closed_ts'] = int(ts)
    result['ema_expanding'] = bool(m.get('ema_expanding', False))
    return result


def fresh_candle(candle, now):
    return candle if candle and 0 <= now-candle.get('closed_ts', 0) <= CANDLE_FRESH else None


def evidence(metrics, candle, now):
    """Observed evidence only. Missing groups earn no points, never impute 0 return."""
    r = metrics['returns']; c = fresh_candle(candle, now)
    ret1, ret3, ret5, ret15 = (r.get(str(x)) for x in (1,3,5,15))
    # Evidence grades are intentionally transparent and are not a probability.
    points = 0; available = 0
    if c:
        available += 60
        if le(c.get('base_width'), 3) and ge(c.get('distance'), -1.5) and le(c.get('distance'), 1.0): points += 20
        if ge(c.get('rvol'), 1.5) and ge(c.get('volume5m'), 500): points += 20
        if ge(c.get('held'), 1) and le(c.get('wick'), .45): points += 10
        if ge(c.get('5m'), .15) and ge(c.get('15m'), 0): points += 10
    for ret, threshold, weight in ((ret1,.2,5),(ret3,.35,5),(ret5,.5,10),(ret15,1,5)):
        if ret is not None:
            available += weight
            if ge(ret,threshold): points += weight
    if metrics.get('oi5') is not None:
        available += 10
        if ge(metrics['oi5'], .5) and ge(ret5, .15): points += 10
    if metrics.get('turnover24') is not None:
        available += 5
        if ge(metrics['turnover24'], 100_000): points += 5
    return points, available


def _ticker_candidate(m):
    r = m['returns']
    # No 24H-only or turnover-proxy-only alert. Also reject clear current weakness.
    if le(r.get('1'), -.5) or le(r.get('3'), -.8) or le(r.get('5'), -1):
        return None
    for minute, threshold in ((1, .5), (3, .8), (5, 1.2), (15, 2.0)):
        if ge(r.get(str(minute)), threshold):
            return (f'Ticker {minute}M {r[str(minute)]:+.2f}%; chưa xác nhận volume/lực mua'
                    + ('; có thể là nhịp hồi trong bối cảnh giảm 24H' if le(m.get('change24'),-10) else ''))
    return None


def _candle_phase(m, c, now):
    c = fresh_candle(c, now)
    if not c:
        return None, None
    if le(c.get('5m'), -.6) or le(c.get('15m'), -1) or (ge(c.get('wick'), .55) and ge(c.get('rvol'), 2)):
        return INVALID, 'Nến giảm hoặc râu trên lớn kèm RVOL cao'
    live_vs_close = change(m['price'], c.get('close_price'))
    if le(live_vs_close, -.8):
        return INVALID, 'Ticker đã giảm so với nến xác nhận'
    if ge(m.get('change24'), 25) or ge(c.get('15m'), 5) or ge(c.get('distance'), 4):
        return HOT, 'Giá đã tăng xa; không gắn nhãn pre-pump'
    if ge(c.get('held'), 2) and ge(c.get('distance'), 0) and ge(c.get('5m'), .5) and ge(c.get('15m'), 1) and ge(c.get('rvol'), 1.3):
        return TREND, 'Giữ trên nền ít nhất 2 nến, động lượng 5M/15M và RVOL cùng cải thiện'
    if ge(c.get('distance'), 0) and ge(c.get('5m'), .3) and ge(c.get('15m'), 0) and ge(c.get('rvol'), 1.5) and le(c.get('wick'), .45):
        return BREAK, 'Đóng nến vượt nền, volume mở rộng; còn phải theo dõi giữ giá'
    near = le(c.get('base_width'), 3) and ge(c.get('distance'), -1.5) and le(c.get('distance'), .5)
    quiet = ge(c.get('5m'), -.2) and le(c.get('5m'), 1.2) and ge(c.get('15m'), -.3) and le(c.get('wick'), .45)
    # A large recent drawdown plus a negative 24h trend may be a relief bounce.
    if le(m.get('change24'), -10) and ge(m.get('drawdown24'), 10):
        return None, None
    if (near or c.get('ema_expanding')) and quiet and ge(c.get('rvol'), 1.5) and ge(c.get('volume5m'), 500) and (m.get('change24') is not None and m['change24'] < 15):
        return EARLY, 'Nền/EMA hội tụ gần cản, volume cải thiện; chưa xác nhận lực mua chủ động'
    if near and quiet and ge(c.get('volume5m'), 500) and m.get('change24') is not None and m['change24'] < 15:
        return BASE, 'Nền giá hẹp, gần cản; theo dõi dòng tiền tiếp theo'
    return None, None


def _risk(e, m, candle, now):
    if e.get('invalidated_at'):
        return INVALID, e.get('invalid_reason', 'Tín hiệu đã vô hiệu trước đó')
    r = m['returns']
    from_start = change(m['price'], e['entry'])
    from_peak = change(m['price'], e['peak'])
    if le(from_start, -1.5): return INVALID, 'Giảm ít nhất 1,5% từ giá cảnh báo đầu'
    if ge(change(e['peak'], e['entry']), 1) and le(from_peak, -2): return INVALID, 'Giảm ít nhất 2% từ đỉnh đã quan sát của chu kỳ'
    if le(r.get('1'), -.8) or le(r.get('3'), -1.2) or le(r.get('5'), -1.5): return INVALID, 'Biến động ticker ngắn hạn đảo chiều rõ'
    c = fresh_candle(candle, now)
    if e.get('ever_breakout'):
        # Use the level recorded at the first breakout, not a moving new ceiling.
        level = positive(e.get('breakout_level'))
        if level and le(change(m['price'], level), -.7): return INVALID, 'Mất vùng breakout đã ghi nhận'
    stage, reason = _candle_phase(m, c, now)
    if stage == INVALID and e['phase'] in (WAIT, EARLY, BREAK, TREND, HOT): return stage, reason
    return None, None


def _new_episode(coin, m, now, phase, reason, source):
    return {'id': f'{coin}:{now}', 'coin': coin, 'start': now, 'last': now, 'entry': m['price'],
            'peak': m['price'], 'low': m['price'], 'peak_ts': now, 'low_ts': now, 'price': m['price'],
            'phase': phase, 'since': now, 'reason': reason, 'first_phase': phase, 'source': source, 'last_source': source, 'entry_quote_ts': now,
            'ever_breakout': False, 'breakout_level': None, 'invalidated_at': None, 'invalid_reason': None,
            'points': [], 'transitions': [{'ts': now, 'phase': phase, 'reason': reason}],
            'outcomes': {str(k): None for k in OUTCOMES}, 'observations': 0, 'max_gap': 0,
            'last_candle': None, 'metrics': m, 'score': 0, 'coverage': 0}


def _set_phase(e, phase, reason, now):
    if phase != e['phase']:
        e['phase'] = phase; e['since'] = now
        e['transitions'] = (e['transitions'] + [{'ts': now, 'phase': phase, 'reason': reason}])[-60:]
    e['reason'] = reason
    if phase == INVALID and not e.get('invalidated_at'):
        e['invalidated_at'] = now; e['invalid_reason'] = reason


def _apply_candle(e, m, c, now):
    c = fresh_candle(c, now)
    if not c or (e.get('last_candle') or {}).get('closed_ts', -1) >= c['closed_ts']:
        return
    e['last_candle'] = c
    risk, reason = _risk(e, m, c, now)
    if risk:
        _set_phase(e, risk, reason, now)
        return
    phase, reason = _candle_phase(m, c, now)
    if phase in (BREAK, TREND) and not e.get('ever_breakout'):
        e['ever_breakout'] = True; e['breakout_level'] = c.get('base_high')
    if phase in (BASE, EARLY) and e.get('ever_breakout'):
        _set_phase(e, PAUSE, 'Sau breakout động lượng giảm; chưa mất vùng giá', now)
    elif phase:
        _set_phase(e, phase, reason, now)
    elif e['phase'] not in (BASE, WAIT, INVALID):
        _set_phase(e, PAUSE, 'Nến mới chưa duy trì đủ điều kiện trước đó', now)


def _observe(e, m, now, candle, is_tick=True):
    if is_tick and (now > e['last'] or not e['observations']):
        if e['observations']:
            e['max_gap'] = max(e['max_gap'], now-e['last'])
        e['last'] = now; e['price'] = m['price']; e['observations'] += 1
        if m['price'] > e['peak']: e['peak'], e['peak_ts'] = m['price'], now
        if m['price'] < e['low']: e['low'], e['low_ts'] = m['price'], now
        # At most one chart sample per 30 seconds, preserving the first observation.
        if len(e['points']) > 1 and now-e['points'][-1][0] < 30: e['points'][-1] = [now, m['price']]
        else: e['points'].append([now, m['price']])
        e['points'] = e['points'][:1] + e['points'][1:][-480:]
        elapsed = now-e['start']
        for minute, tolerance in OUTCOMES.items():
            k = str(minute); old = e['outcomes'].get(k); target = minute*60
            if abs(elapsed-target) <= tolerance and (old is None or ('ts' in old and abs(old['ts']-e['start']-target) > abs(elapsed-target))):
                e['outcomes'][k] = {'ts': now, 'return': change(m['price'], e['entry'])}
            elif elapsed > target+tolerance and old is None: e['outcomes'][k] = {'missing': True}
    e['metrics'] = m
    if now-e['start'] <= WATCH_SECONDS:
        risk, reason = _risk(e, m, candle, now)
        if risk: _set_phase(e, risk, reason, now)
        elif candle: _apply_candle(e, m, candle, now)
        if not e.get('invalidated_at') and e['phase'] in (EARLY, BREAK, TREND, WAIT) and fresh_candle(e.get('last_candle'), now) is None:
            if e['phase'] != WAIT and e.get('last_candle'): _set_phase(e, PAUSE, 'Nến xác nhận đã cũ; chờ phân tích lại, vẫn giữ hồ sơ', now)
        # Never claim current momentum solely from old candles.
    e['score'], e['coverage'] = evidence(m, e.get('last_candle'), now)
    return e


def _latest_for_coin(episodes):
    found = {}
    for e in episodes:
        if e['coin'] not in found: found[e['coin']] = e
    return found


def tick(markets, now=None, *, path=None, source='web', history_seed=()):
    now = int(time.time() if now is None else now)
    current = compact(markets)
    if not current: return False
    with connection(path) as con:
        con.execute('BEGIN IMMEDIATE')
        last = _meta(con, 'last_tick', 0)
        if now-last < TICK_MIN_INTERVAL: return False
        # Seed strictly prior, real background observations; never interpolate.
        for s in history_seed:
            ts = int(s.get('ts', 0))
            if 0 < now-ts <= SNAPSHOT_RETENTION:
                seed = compact(s.get('markets', {}).get('FUTURES', {}))
                if seed: con.execute('INSERT OR IGNORE INTO snapshots VALUES (?,?)', (ts, _dump(seed)))
        refs = _references(con, now)
        recent = _read_episodes(con, now-FOLLOW_SECONDS)
        latest = _latest_for_coin(recent)
        candles = {coin: json.loads(payload) for coin, payload in con.execute('SELECT coin,payload FROM candles WHERE bar>=?', (now-CANDLE_FRESH,))}
        for coin,row in current.items():
            m = observed_metrics(coin,row,refs,now)
            existing = latest.get(coin)
            c = candles.get(coin)
            # Continue BOTH active and expired episodes for forward outcomes.
            if existing and now-existing['start'] <= WATCH_SECONDS:
                if now >= existing['last']:
                    existing['last_source'] = source
                    _save(con,_observe(existing,m,now,c))
            else:
                reason = _ticker_candidate(m)
                if reason:
                    phase = HOT if ge(m.get('change24'),25) else WAIT
                    new = _new_episode(coin,m,now,phase,reason,source)
                    _save(con,_observe(new,m,now,c))
        for e in recent:
            if now-e['start'] > WATCH_SECONDS and e['coin'] in current and now>=e['last']:
                m = observed_metrics(e['coin'],current[e['coin']],refs,now)
                e['last_source'] = source
                _save(con,_observe(e,m,now,None))
        prev = con.execute('SELECT MAX(ts) FROM snapshots WHERE ts<?', (now,)).fetchone()[0]
        con.execute('INSERT OR REPLACE INTO snapshots VALUES (?,?)',(now,_dump(current)))
        con.execute('DELETE FROM snapshots WHERE ts<?',(now-SNAPSHOT_RETENTION,))
        con.execute('DELETE FROM candles WHERE bar<?',(now-3600,))
        con.execute('DELETE FROM episodes WHERE start<?',(now-RETENTION,))
        _set_meta(con,'last_tick',now); _set_meta(con,'last_gap',now-prev if prev is not None else None)
        _set_meta(con,'universe',len(current)); _set_meta(con,'source',source)
    return True


def ingest_candles(markets, details, now=None, *, path=None, source='web'):
    """One fresh, *closed* minute observation per coin; never use an outdated quote."""
    now = int(time.time() if now is None else now)
    with connection(path) as con:
        con.execute('BEGIN IMMEDIATE')
        last = _meta(con,'last_tick',0)
        if not 0 <= now-last <= (TICK_FRESH if source in ('web','worker') else 180): return 0
        snap = con.execute('SELECT payload FROM snapshots WHERE ts=?',(last,)).fetchone()
        if not snap: return 0
        current = json.loads(snap[0]); refs = _references(con,last)
        latest = _latest_for_coin(_read_episodes(con,now-WATCH_SECONDS))
        count = 0
        for coin,row in markets.items():
            if coin not in current: continue
            c = candle_record(details.get(('FUTURES',row.get('pair'))),now)
            if not c: continue
            prior = con.execute('SELECT bar FROM candles WHERE coin=?',(coin,)).fetchone()
            if prior and prior[0]>=c['closed_ts']: continue
            con.execute('INSERT OR REPLACE INTO candles VALUES (?,?,?)',(coin,c['closed_ts'],_dump(c))); count+=1
            m = observed_metrics(coin,current[coin],refs,last)
            existing = latest.get(coin)
            if existing:
                if last>=existing['last']:
                    existing['last_source'] = source
                    _save(con,_observe(existing,m,now,c,is_tick=False))
                continue
            phase, reason = _candle_phase(m,c,now)
            if phase not in (BASE, EARLY, BREAK, TREND): continue
            if le(m['returns'].get('1'),-.5) or le(m['returns'].get('3'),-.8): continue
            e = _new_episode(coin,m,now,phase,reason,source)
            e['entry_quote_ts'] = last
            _observe(e,m,last,None)
            _apply_candle(e,m,c,now)
            e['score'],e['coverage']=evidence(m,c,now)
            _save(con,e)
        _set_meta(con,'last_candle_scan',now); _set_meta(con,'candle_count',count)
        return count


def read_state(now=None, *, path=None):
    now=int(time.time() if now is None else now)
    with connection(path) as con:
        rows=_read_episodes(con,now-RETENTION)
        return {'ts': _meta(con,'last_tick',0), 'source': _meta(con,'source'), 'universe': _meta(con,'universe',0),
                'last_gap': _meta(con,'last_gap'), 'last_candle_scan': _meta(con,'last_candle_scan'),
                'candle_count': _meta(con,'candle_count',0), 'episodes': rows}


def priority_coins(now=None, *, path=None, limit=8):
    now=int(time.time() if now is None else now)
    with connection(path) as con:
        rows=_read_episodes(con,now-WATCH_SECONDS)
    # Revisit active and preliminary candidates; oldest missing candle first.
    rows=[e for e in rows if not e.get('invalidated_at') and 0 <= now-e['last'] <= 240]
    rows.sort(key=lambda e:((e.get('last_candle') or {}).get('closed_ts',0),-e['score'],-e['start']))
    return list(dict.fromkeys(e['coin'] for e in rows))[:limit]


def restore_checkpoint(payload, now=None, *, path=None):
    """Import non-overlapping background episodes only; local live evidence wins.

    An overlapping locally recorded cycle stays separate, never fabricate a joint peak.
    """
    if not isinstance(payload,dict): return 0
    now=int(time.time() if now is None else now); stamp=int(payload.get('ts',0))
    if not 0 < stamp <= now or now-stamp>RETENTION: return 0
    with connection(path) as con:
        con.execute('BEGIN IMMEDIATE')
        if stamp<=_meta(con,'imported_checkpoint',0): return 0
        local=_latest_for_coin(_read_episodes(con,now-FOLLOW_SECONDS))
        added=0
        for e in payload.get('episodes',[]):
            if not isinstance(e,dict) or not all(k in e for k in ('id','coin','start','last','entry','peak','phase','metrics','outcomes','points','transitions')): continue
            if not crypto_candidate(e['coin']) or not 0 <= now-e['last'] <= RETENTION or not positive(e['entry']): continue
            existing=local.get(e['coin'])
            if existing and abs(existing['start']-e['start'])<WATCH_SECONDS:
                if existing['id']==e['id'] and existing.get('last_source',existing.get('source'))=='background' and e['last']>existing['last']:
                    _save(con,e); added+=1
                continue
            if con.execute('SELECT 1 FROM episodes WHERE id=?',(e['id'],)).fetchone(): continue
            _save(con,e); added+=1
        _set_meta(con,'imported_checkpoint',stamp)
        return added


def export_checkpoint(path=None, *, target=CHECKPOINT, now=None):
    now=int(time.time() if now is None else now); state=read_state(now,path=path)
    # Keep 24h watch events plus recent 4h observations; full 7d stays in SQLite.
    state['episodes']=[e for e in state['episodes'] if now-e['start'] <= 86400][:1500]
    target=Path(target); target.parent.mkdir(parents=True,exist_ok=True)
    temp=target.with_suffix('.tmp'); temp.write_text(_dump(state),encoding='utf-8'); temp.replace(target)
    return state


def _background_history(path, target, now, restore=False):
    target=Path(target)
    if restore:
        try: rows=json.loads(target.read_text(encoding='utf-8')).get('snapshots',[])
        except (OSError,ValueError,TypeError): return
        with connection(path) as con:
            for snap in rows:
                ts=int(snap.get('ts',0)); data=snap.get('quotes',{})
                if 0<now-ts<=SNAPSHOT_RETENTION and isinstance(data,dict) and data:
                    con.execute('INSERT OR IGNORE INTO snapshots VALUES (?,?)',(ts,_dump(data)))
    else:
        with connection(path) as con:
            rows=con.execute('SELECT ts,payload FROM snapshots WHERE ts>=? ORDER BY ts DESC LIMIT 20',(now-SNAPSHOT_RETENTION,)).fetchall()
        result={'snapshots':[{'ts':ts,'quotes':{coin:{'p':r.get('p'),'oi':r.get('oi')} for coin,r in json.loads(blob).items()}} for ts,blob in reversed(rows)]}
        target.parent.mkdir(parents=True,exist_ok=True); temp=target.with_suffix('.tmp')
        temp.write_text(_dump(result),encoding='utf-8'); temp.replace(target)


def background_once(markets, history=(), now=None, *, path=None, checkpoint=CHECKPOINT, max_candles=6):
    """Called by the existing scheduled collector *after* its public ticker fetch."""
    from mexc_top_gainers import candle_momentum
    now=int(time.time() if now is None else now)
    path=path or DB_PATH
    history_path=Path(checkpoint).with_name('tracker_v5_history.json')
    _background_history(path,history_path,now,restore=True)
    try:
        payload=json.loads(Path(checkpoint).read_text(encoding='utf-8'))
        restore_checkpoint(payload,now,path=path)
    except (OSError,ValueError,TypeError): pass
    tick(markets,now,path=path,source='background',history_seed=history)
    keys=priority_coins(now,path=path,limit=max(0,max_candles-2))
    pool=sorted(c for c in markets if c not in keys and crypto_candidate(c))
    if pool:
        start=(now//300*2)%len(pool)
        keys += (pool[start:]+pool[:start])[:max(0,max_candles-len(keys))]
    details={}
    for coin in keys:
        if coin not in markets: continue
        pair=markets[coin]['pair']
        try: details[('FUTURES',pair)]=candle_momentum('FUTURES',pair,int(time.time()))
        except Exception as exc: print(f'V5 candle {coin}: {type(exc).__name__}: {str(exc)[:100]}',flush=True)
    stamp=int(time.time())
    ingest_candles(markets,details,stamp,path=path,source='background')
    _background_history(path,history_path,stamp)
    return export_checkpoint(path,target=checkpoint,now=stamp)


def main():
    parser=argparse.ArgumentParser(description='Continuous public MEXC Futures observation worker')
    parser.add_argument('--loop',action='store_true'); parser.add_argument('--interval',type=int,default=15)
    parser.add_argument('--candles',type=int,default=6,help='maximum candle requests per minute (0–12)')
    args=parser.parse_args()
    if args.interval<15 or not 0<=args.candles<=12: parser.error('interval >=15, candles 0–12')
    from mexc_top_gainers import _futures_markets,candle_momentum
    last_candle_minute=-1
    while True:
        started=time.monotonic()
        try:
            markets=_futures_markets(min_turnover=0); now=int(time.time())
            if not markets: raise RuntimeError('No valid Futures tickers')
            tick(markets,now,source='worker')
            if now//60!=last_candle_minute and args.candles:
                last_candle_minute=now//60
                keys=priority_coins(now,limit=max(0,args.candles-2)); pool=sorted(c for c in markets if c not in keys and crypto_candidate(c))
                if pool:
                    start=(now//60*2)%len(pool); keys+=(pool[start:]+pool[:start])[:args.candles-len(keys)]
                details={}
                for coin in keys:
                    if coin not in markets: continue
                    pair=markets[coin]['pair']
                    try: details[('FUTURES',pair)]=candle_momentum('FUTURES',pair,int(time.time()))
                    except Exception as exc: print(f'V5 candle {coin}: {exc}',flush=True)
                ingest_candles(markets,details,int(time.time()),source='worker')
            print(f'V5 {now}: {len(markets)} Futures tickers',flush=True)
        except Exception as exc:
            print(f'V5 worker error: {type(exc).__name__}: {str(exc)[:200]}',flush=True)
            if not args.loop: raise
        if not args.loop: break
        time.sleep(max(0,args.interval-(time.monotonic()-started)))


if __name__=='__main__': main()
