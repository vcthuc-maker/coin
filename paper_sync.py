"""Publish a bounded, explicitly public paper-only snapshot without Git commits.

The single mutable GitHub prerelease is just a read cache, never a database or
backup. Token stays on the posting machine; viewers require no credential.
"""
from __future__ import annotations
import argparse, getpass, json, math, os, re, threading, time
import httpx
from paper_survival import MODEL, read_snapshot, MISS_LABELS
from paper_flow_study import REASONS as FLOW_REASONS, ALTERNATIVES, MINUTES

REPO='vcthuc-maker/coin'
TAG='survival100-live-snapshot'
API=f'https://api.github.com/repos/{REPO}/releases'
BY_TAG=f'{API}/tags/{TAG}'
PREFIX='<!-- survival100-public-snapshot-v1 -->\n'
SERVICE='PrePump Survival100 Web Sync'
INTERVAL=120
READ_INTERVAL=130  # shared publicly unauthenticated cache, max ~28 calls/h per process
MAX_BODY=58000
ID_RE=re.compile(r'^[0-9a-f]{32}$')
TOKEN_URL='https://github.com/settings/personal-access-tokens/new?name=Survival100-Web-Sync&target_name=vcthuc-maker&contents=write&expires_in=90'

def fields(source, names):
    return {k:source[k] for k in names.split() if k in source}
def number(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)

def public_snapshot(data, now=None):
    """Allowlist only fields the remote UI needs. No arbitrary logs or host paths."""
    a=data['account']
    account=fields(a,'initial account_id cash equity equity_complete peak daily_lock halt halt_reason fees funding realized last_reason heartbeat closed wins strategy_version loss_pause_seconds campaign campaign_started_at previous_account_id previous_heartbeat previous_closed')
    if not ID_RE.fullmatch(str(account.get('account_id',''))):
        raise ValueError('Account identity not initialized')
    adaptive=a.get('adaptive_summary')
    if isinstance(adaptive,dict):
        summary=fields(adaptive,'revision started_at reviewed_at frozen v14 v15 profile_reviewed_at wide_revision')
        if isinstance(adaptive.get('policy'),dict):
            summary['policy']=fields(adaptive['policy'],'target_win min_lower')
        summary['groups']=[]
        for g in adaptive.get('groups',[])[:24]:
            row=fields(g,'group stage profile reason')
            for k in ('training','validation','monitor','actual'):
                if isinstance(g.get(k),dict):row[k]=fields(g[k],'n total wins win_rate lower mean pf censor days coins net_usdt net_pct_sum stress_mean positive_days blocks edge_vs_standard baseline_n baseline_censor day_mean hour_mean positive_blocks')
            profiles=g.get('training_profiles',{})
            if isinstance(profiles,dict):
                row['training_profiles']={name:fields(m,'n total wins win_rate lower mean pf censor days coins') for name,m in profiles.items() if name in ('standard','selective','strict','v12_early','v12_volume','v12_low_cost','v12_postpump','v12_context') and isinstance(m,dict)}
            shadow=g.get('v13_shadow')
            if isinstance(shadow,dict):
                row['v13_shadow']=fields(shadow,'stage profile reason started_at selected_at')
                for k in ('training','validation'):
                    if isinstance(shadow.get(k),dict):row['v13_shadow'][k]=fields(shadow[k],'n total wins win_rate lower mean pf censor days coins stress_mean positive_days blocks edge_vs_standard baseline_n baseline_censor day_mean hour_mean positive_blocks')
                from paper_adaptive import FORWARD_PROFILE_NAMES as V13_PROFILES
                reports=shadow.get('reports',{})
                if isinstance(reports,dict):
                    row['v13_shadow']['reports']={k:fields(v,'n win_rate mean pf days coins blocks stress_mean edge_vs_standard baseline_n hour_mean positive_blocks') for k,v in reports.items() if k in V13_PROFILES and isinstance(v,dict)}
            summary['groups'].append(row)
        summary['events']=[fields(e,'ts group action reason') for e in adaptive.get('events',[])[-10:]]
        account['adaptive_summary']=summary
    account['positions']={c:fields(p,'coin opened entry qty notional fee_in funding_usdt mark mark_ts mode score reason strategy strategy_version peak_net side entry_spread_pct spread_limit_pct worst_net adaptive_group adaptive_profile') for c,p in a['positions'].items()}
    for c,p in a['positions'].items():
        if p.get('exit_policy'):account['positions'][c]['exit_policy']=fields(p['exit_policy'],'stop base_hold max_hold trend_follow profit_guard_v96 profit_guard_v15 profit_giveback')
        if p.get('hold_state'):account['positions'][c]['hold_state']=fields(p['hold_state'],'state reason buy_usdt60 prev_buy_usdt60 sell_usdt60 buy_share60 buy_ratio60 window_ts weak_seconds profit_floor profit_hard_floor profit_giveback protect_seconds prev_sell_usdt60 sell_share60 sell_ratio60')
    account['candidates']=[]
    for c in a.get('candidates',[])[:12]:
        row=fields(c,'coin score reason strategy side')
        row['features']=fields(c.get('features',{}),'buy_share cvd_usdt rvol oi5 spread r1 r3 r5 r15 r60 buy_usdt60 prev_buy_usdt60 sell_usdt60 prev_sell_usdt60 atr_pct support_distance change24 dip_pct bounce_pct pump_rise_pct pump_drawdown_pct pump_age_min pump_break_level')
        row['calibration']=fields(c.get('calibration',{}),'n hits rate lower mean')
        account['candidates'].append(row)
    account['decisions']=[fields(r,'coin status reason score research_score research_strategy wide_entry strategy side change24 turnover r3 r5 alert observed_ts spread spread_limit_pct pump_rise_pct pump_drawdown_pct') for r in a.get('decisions',[])[:48]]
    # Errors can contain system-specific paths and must not be uploaded.
    f=a.get('feed',{})
    account['feed']=fields(f,'ws universe focus_coins complete_features last_backup backup_folder_configured rest_age collector_revision flow_ready fresh_candles full_features ws_reconnects market_regime down_breadth engine_revision diagnostics_revision sampling_revision focus_limit pending_limit pending_active capacity_reason quality_ready quality_cooling quality_rotations v13_ready')
    if isinstance(f.get('v13_guard'),dict):
        guard=f['v13_guard'];g=fields(guard,'state ts age universe snapshots previous_gap_seconds')
        for name in ('coverage','reference_age_s'):
            coverage=guard.get(name)
            if isinstance(coverage,dict):g[name]=fields(coverage,'1 3 5 15 60')
        for k in ('up','down'):
            if isinstance(guard.get(k),list):g[k]=[fields(r,'coin change_pct') for r in guard[k][:5] if isinstance(r,dict)]
        account['feed']['v13_guard']=g
    if isinstance(f.get('daily_research'),dict):
        account['feed']['daily_research']=fields(f['daily_research'],'state total done failed end archive_dates')
    if isinstance(f.get('decision_counts'),dict):
        account['feed']['decision_counts']={k:v for k,v in list(f['decision_counts'].items())[:24] if isinstance(k,str) and number(v) and v>=0}
    counts_fields='signals completed missed missing pending measured positive negative flat paired mean_net_pct pf'
    for key in ('research_24h','engine_24h','wide_24h'):
        if isinstance(f.get(key),dict):account['feed'][key]=fields(f[key],counts_fields)
    for key in ('v14_windows','v15_windows'):
        if isinstance(f.get(key),dict):
            account['feed'][key]={h:fields(m,counts_fields) for h,m in f[key].items() if h in ('1','4','24') and isinstance(m,dict)}
    for key in ('entry_miss_24h','engine_miss_24h','flow_rejects'):
        allowed=MISS_LABELS.keys() if key!='flow_rejects' else {'metadata','schema','fields','self_trade','flag','future','before_sub','stale'}
        if isinstance(f.get(key),dict):account['feed'][key]={k:v for k,v in f[key].items() if k in allowed and number(v) and v>=0}
    if isinstance(f.get('engine_strategy_24h'),dict):
        from paper_adaptive import STRATEGIES
        account['feed']['engine_strategy_24h']={k:fields(v,counts_fields) for k,v in f['engine_strategy_24h'].items() if k in STRATEGIES and isinstance(v,dict)}
    study=f.get('flow_study')
    if isinstance(study,dict):
        view=fields(study,'revision total skipped_capacity')
        view['baseline']=fields(study.get('baseline',{}),'measured positive quote_positive mean_net_pct mean_quote_pct mean_hold_s')
        view['variants']={str(sec):fields(study.get('variants',{}).get(str(sec),{}),'paired pending censored baseline_mean_pct variant_mean_pct delta_mean_pct baseline_positive variant_positive') for sec in ALTERNATIVES}
        view['post']={str(m):fields(study.get('post',{}).get(str(m),{}),'total measured pending missing favorable mean_pct') for m in MINUTES}
        account['feed']['flow_study']=view
    filters=f.get('filter_report')
    if isinstance(filters,dict):
        account['feed']['filter_report']={'observations':filters.get('observations',0),
            'reasons':{k:v for k,v in filters.get('reasons',{}).items() if k in FLOW_REASONS and number(v) and v>=0}}
    account['feed']['backup_failed']=bool(f.get('backup_error'))
    trades=[fields(p,'coin opened closed_at score entry exit notional net_usdt net_pct fee_in fee_out funding_usdt exit_reason strategy strategy_version peak_net side entry_spread_pct spread_limit_pct worst_net exit_spread_pct adaptive_group adaptive_profile') for p in data.get('trades',[])[:100]]
    for row,p in zip(trades,data.get('trades',[])):
        if p.get('exit_policy'):row['exit_policy']=fields(p['exit_policy'],'stop base_hold max_hold trend_follow profit_guard_v96 profit_guard_v15 profit_giveback')
        post=p.get('post_exit')
        if post:
            row['post_exit']=fields(post,'samples high_pct low_pct max_gap last_ts')
            row['post_exit']['points']={str(m):fields(post['points'][str(m)],'ts exit_pct entry_pct') for m in (15,30,60,120) if str(m) in post.get('points',{})}
    forecasts=[]
    for f in data.get('forecasts',[])[:100]:
        row=fields(f,'coin signal_ts score status return_pct paper_opened strategy strategy_version entry_decision entry_miss_code miss_spread_pct miss_price_move_pct collector_engine side adaptive_group adaptive_profile adaptive_profiles imported_research sampling_revision wide_entry')
        row['calibration']=fields(f.get('calibration',{}),'n')
        forecasts.append(row)
    # Preserve chronological range but bound publication. Always include final point.
    curve=data.get('curve',[])
    stride=max(1,math.ceil(len(curve)/180))
    points=curve[::stride]
    if curve and points[-1]!=curve[-1]:points.append(curve[-1])
    points=[{'ts':p['ts'],'equity':round(p['equity'],6),'cash':round(p['cash'],6),'complete':p['complete']} for p in points]
    return {'model':MODEL,'schema':1,'ts':data['ts'],'synced_at':int(time.time() if now is None else now),'account':account,'trades':trades,'forecasts':forecasts,'forecast_counts':data.get('forecast_counts',{}),'strategy_stats':sorted(data.get('strategy_stats',[]),key=lambda r:r.get('strategy_version',1),reverse=True)[:20],'curve':points,'side_stats':{side:fields(row,'closed wins net_usdt') for side,row in data.get('side_stats',{}).items() if side in ('LONG','SHORT')},'trade_report':[fields(row,'strategy_version side strategy reason closed wins net_usdt gross_wins gross_losses fees funding peak_sum_pct peak_samples giveback_sum_pct') for row in data.get('trade_report',[])[:30]],'public_view':True}

def validate(d):
    if not isinstance(d,dict) or d.get('schema')!=1 or d.get('model')!=MODEL or not d.get('public_view'):raise ValueError('Invalid snapshot schema')
    a=d.get('account')
    if not isinstance(a,dict) or not ID_RE.fullmatch(str(a.get('account_id',''))):raise ValueError('Missing account identity')
    if not all(number(d.get(k)) and d[k]>0 for k in ('ts','synced_at')) or d['ts']>d['synced_at']+60 or d['synced_at']>time.time()+300:raise ValueError('Invalid snapshot timestamps')
    if a.get('initial')!=100 or not all(number(a.get(k)) for k in ('cash','equity','peak','realized','fees','funding','closed','wins')):raise ValueError('Invalid account totals')
    if not isinstance(a.get('positions'),dict) or len(a['positions'])>2:raise ValueError('Invalid positions')
    for p in a['positions'].values():
        if p.get('side','LONG') not in ('LONG','SHORT'):raise ValueError('Invalid side')
        if not all(number(p.get(k)) for k in ('opened','entry','qty','notional','fee_in','funding_usdt','mark','mark_ts','score')):raise ValueError('Invalid position')
        ep=p.get('exit_policy')
        if ep is not None and (not isinstance(ep,dict) or not all(number(ep.get(k)) for k in ('stop','base_hold','max_hold')) or not .012<=ep['stop']<=.020 or not 0<ep['base_hold']<=ep['max_hold']<=7200):raise ValueError('Invalid exit policy')
        state=p.get('hold_state')
        if state is not None:
            if not isinstance(state,dict) or state.get('state') not in ('strong','weak','neutral','missing') or not isinstance(state.get('reason'),str):raise ValueError('Invalid holding state')
            if any(v is not None and not number(v) for k,v in state.items() if k not in ('state','reason')):raise ValueError('Invalid holding metrics')
    for k in ('trades','forecasts','curve'):
        if not isinstance(d.get(k),list) or len(d[k])>200:raise ValueError('Invalid history')
    for p in d['trades']:
        if not isinstance(p.get('coin'),str) or not isinstance(p.get('exit_reason'),str) or not all(number(p.get(k)) for k in ('opened','closed_at','score','entry','exit','notional','net_usdt','net_pct','fee_in','fee_out','funding_usdt')):raise ValueError('Invalid trade')
        post=p.get('post_exit')
        if post is not None:
            if not isinstance(post,dict) or not all(number(post.get(k)) for k in ('samples','high_pct','low_pct','max_gap','last_ts')):raise ValueError('Invalid post-exit observations')
            pts=post.get('points')
            if not isinstance(pts,dict) or any(k not in ('15','30','60','120') or not isinstance(v,dict) or not all(number(v.get(j)) for j in ('ts','exit_pct','entry_pct')) for k,v in pts.items()):raise ValueError('Invalid post-exit checkpoint')
    for f in d['forecasts']:
        if not isinstance(f.get('coin'),str) or not isinstance(f.get('status'),str) or not all(number(f.get(k)) for k in ('signal_ts','score')):raise ValueError('Invalid forecast')
    for p in d['curve']:
        if not all(number(p.get(k)) for k in ('ts','equity','cash')):raise ValueError('Invalid curve')
    if not isinstance(a.get('decisions',[]),list) or len(a.get('decisions',[]))>48:raise ValueError('Invalid decision list')
    adaptive=a.get('adaptive_summary')
    if adaptive is not None:
        if not isinstance(adaptive,dict) or adaptive.get('revision')!=1 or not isinstance(adaptive.get('groups'),list) or len(adaptive['groups'])>24:raise ValueError('Invalid adaptive summary')
        policy=adaptive.get('policy')
        if policy is not None and (not isinstance(policy,dict) or not all(number(policy.get(k)) and 0<policy[k]<=1 for k in ('target_win','min_lower')) or policy['min_lower']>policy['target_win']):raise ValueError('Invalid adaptive policy')
        if not isinstance(adaptive.get('events',[]),list) or len(adaptive.get('events',[]))>10:raise ValueError('Invalid adaptive event list')
        for g in adaptive['groups']:
            if not isinstance(g,dict) or g.get('stage') not in ('collect','validate','active') or not isinstance(g.get('group'),str) or not isinstance(g.get('reason'),str):raise ValueError('Invalid adaptive group')
    sides=d.get('side_stats',{})
    if not isinstance(sides,dict) or any(k not in ('LONG','SHORT') or not isinstance(v,dict) or not all(number(v.get(f)) for f in ('closed','wins','net_usdt')) or not 0<=v['wins']<=v['closed'] for k,v in sides.items()):raise ValueError('Invalid side stats')
    report=d.get('trade_report',[])
    if not isinstance(report,list) or len(report)>30:raise ValueError('Invalid trade report')
    for row in report:
        if not isinstance(row,dict) or row.get('side') not in ('LONG','SHORT') or not all(isinstance(row.get(k),str) for k in ('strategy','reason')) or not all(number(row.get(k)) for k in ('strategy_version','closed','wins','net_usdt','fees','funding','peak_samples','giveback_sum_pct','peak_sum_pct')):raise ValueError('Invalid trade report row')
    if not isinstance(d.get('strategy_stats',[]),list) or len(d.get('strategy_stats',[]))>20:raise ValueError('Invalid strategy summary')
    if not isinstance(a.get('candidates'),list) or not isinstance(a.get('feed'),dict) or not isinstance(d.get('forecast_counts'),dict):raise ValueError('Missing telemetry')
    study=a['feed'].get('flow_study')
    if study is not None:
        def counts(row,names):
            return isinstance(row,dict) and all(number(row.get(k)) and row[k]>=0 and row[k]==int(row[k]) for k in names.split())
        def means(row,names):
            return all(k in row and (row[k] is None or number(row[k])) for k in names.split())
        if not counts(study,'revision total skipped_capacity') or study['revision']!=1:raise ValueError('Invalid study')
        baseline=study.get('baseline')
        if not counts(baseline,'measured positive quote_positive') or not means(baseline,'mean_net_pct mean_quote_pct mean_hold_s') or max(baseline['positive'],baseline['quote_positive'])>baseline['measured'] or baseline['measured']>study['total']:raise ValueError('Invalid study baseline')
        variants=study.get('variants')
        if not isinstance(variants,dict) or set(variants)!={str(sec) for sec in ALTERNATIVES}:raise ValueError('Invalid study variants')
        for row in variants.values():
            if not counts(row,'paired pending censored baseline_positive variant_positive') or not means(row,'baseline_mean_pct variant_mean_pct delta_mean_pct') or row['paired']+row['pending']+row['censored']!=study['total'] or max(row['baseline_positive'],row['variant_positive'])>row['paired']:raise ValueError('Invalid study pair')
        post=study.get('post')
        if not isinstance(post,dict) or set(post)!={str(m) for m in MINUTES}:raise ValueError('Invalid study checkpoints')
        for row in post.values():
            if not counts(row,'total measured pending missing favorable') or not means(row,'mean_pct') or row['measured']+row['pending']+row['missing']!=row['total'] or row['favorable']>row['measured'] or row['total']>baseline['measured']:raise ValueError('Invalid study checkpoint')
    filters=a['feed'].get('filter_report')
    if filters is not None:
        if not isinstance(filters,dict) or not number(filters.get('observations')) or not 0<=filters['observations']<=10000 or not isinstance(filters.get('reasons'),dict) or any(k not in FLOW_REASONS or not number(v) or not 0<=v<=filters['observations'] for k,v in filters['reasons'].items()):raise ValueError('Invalid filter report')
    return d

def encode(data):
    # Trim older rows gradually if activity is heavy; account totals always cumulative.
    for i in range(5):
        body=PREFIX+json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False)
        if len(body.encode('utf-8'))<=MAX_BODY:return body
        data={**data,'trades':data['trades'][:max(10,len(data['trades'])//2)],'forecasts':data['forecasts'][:max(10,len(data['forecasts'])//2)],'curve':data['curve'][::2],'trade_report':data.get('trade_report',[])[:max(5,len(data.get('trade_report',[]))//2)]}
    # V12 has 8 overlapping profiles per group. If history trimming alone is
    # insufficient, map the public view to a compact summary; the local ledger
    # and full reports are not modified. Preserve chosen/validation/monitor metrics.
    a=data.get('account',{});adaptive=a.get('adaptive_summary')
    if isinstance(adaptive,dict):
        groups=[]
        for g in adaptive.get('groups',[]):
            profiles=g.get('training_profiles',{});best=max(profiles,key=lambda k:profiles[k].get('n',0),default=None) if isinstance(profiles,dict) else None
            keep={k:v for k,v in profiles.items() if k in (best,g.get('profile'))} if isinstance(profiles,dict) else {}
            row={**g,'training_profiles':keep}
            if isinstance(row.get('v13_shadow'),dict):
                sh=row['v13_shadow']
                row['v13_shadow']={k:v for k,v in sh.items() if k!='reports'}
            groups.append(row)
        data={**data,'account':{**a,'adaptive_summary':{**adaptive,'groups':groups,'compact_profiles':True}}}
        body=PREFIX+json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False)
        if len(body.encode('utf-8'))<=MAX_BODY:return body
    raise ValueError('Snapshot exceeds publication cap')

def decode(release):
    if release.get('tag_name')!=TAG or release.get('draft') or not release.get('prerelease'):raise ValueError('Unexpected release type')
    body=release.get('body') or ''
    if not body.startswith(PREFIX) or len(body.encode('utf-8'))>MAX_BODY:raise ValueError('Not a valid Survival100 snapshot')
    return validate(json.loads(body[len(PREFIX):]))

def headers(token=None):
    h={'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'Prepump-Survival100-v7'}
    if token:h['Authorization']='Bearer '+token
    return h

class SyncError(RuntimeError):
    def __init__(self,message,retry=INTERVAL):
        super().__init__(message);self.retry=retry

def _status(r):
    if r.is_success:return
    status=r.status_code
    if status in (403,429):
        try:retry=int(r.headers.get('retry-after','0'))
        except ValueError:retry=0
        try:
            if r.headers.get('x-ratelimit-remaining')=='0':retry=max(retry,int(r.headers.get('x-ratelimit-reset','0'))-int(time.time()))
        except ValueError:pass
        raise SyncError('GitHub từ chối quyền hoặc giới hạn API (HTTP '+str(status)+')',max(300,retry))
    raise SyncError('GitHub HTTP '+str(status),300 if status in (401,404,422) else INTERVAL)

def campaign_rollover(prior, local):
    """A single, explicitly authorized V13 reset may supersede its own old summary.
    Never replace an unrelated account, a newer predecessor or a V13 campaign.
    """
    if not isinstance(local,dict):return False
    old=prior.get('account',{});new=local.get('account',{})
    return bool(new.get('campaign')=='v13-independent-1' and not old.get('campaign')
        and ID_RE.fullmatch(str(new.get('account_id','')))
        and ID_RE.fullmatch(str(old.get('account_id','')))
        and new['account_id']!=old['account_id']
        and new.get('previous_account_id')==old['account_id']
        and all(number(new.get(k)) for k in ('campaign_started_at','previous_heartbeat','previous_closed'))
        and number(prior.get('ts')) and number(local.get('ts')) and number(old.get('closed'))
        and 0<prior['ts']<=new['previous_heartbeat']<=new['campaign_started_at']<=local['ts']
        and 0<=old['closed']<=new['previous_closed'])

def publish(token,data,*,client=None,now=None):
    if not token:raise SyncError('Chưa cấu hình token đồng bộ')
    data=validate(public_snapshot(data,now))
    body=encode(data)
    owned=client is None
    client=client or httpx.Client(headers=headers(token),timeout=15,follow_redirects=False)
    try:
        r=client.get(BY_TAG)
        if r.status_code==404:
            # A dedicated prerelease is created once, never replaces application code.
            r=client.post(API,json={'tag_name':TAG,'target_commitish':'main','name':'Survival100 · Public simulation snapshot','body':body,'draft':False,'prerelease':True,'make_latest':'false','generate_release_notes':False})
        else:
            _status(r);old=r.json()
            try:prior=decode(old)
            except Exception:raise SyncError('Release đã tồn tại nhưng không đúng định dạng; không ghi đè',3600) from None
            rollover=campaign_rollover(prior,data)
            if not rollover and prior['account']['account_id']!=data['account']['account_id']:raise SyncError('Khác tài khoản đã đồng bộ. Hãy dừng worker và khôi phục đúng bản sao lưu.',3600)
            if prior['ts']>=data['ts']:raise SyncError('Snapshot cũ hoặc trùng; không ghi đè dữ liệu mới hơn.',INTERVAL)
            if not rollover and prior['account']['closed']>data['account']['closed']:raise SyncError('Số giao dịch đã đóng thấp hơn bản online; cần khôi phục bản mới nhất hoặc xác minh thủ công.',3600)
            r=client.patch(f"{API}/{int(old['id'])}",json={'body':body,'make_latest':'false'})
        _status(r)
        # Validate returned release, including identity and exact snapshot heartbeat.
        confirmed=decode(r.json())
        if confirmed['ts']!=data['ts'] or confirmed['account']['account_id']!=data['account']['account_id']:raise SyncError('GitHub chưa xác nhận đúng snapshot')
        return int(confirmed['synced_at'])
    except httpx.HTTPError:raise SyncError('Không kết nối được GitHub; worker vẫn hoạt động cục bộ') from None
    finally:
        if owned:client.close()

def check_resume(token,local,client=None):
    """Fail closed on a known conflicting remote ledger; outage permits local work."""
    owned=client is None
    client=client or httpx.Client(headers=headers(token),timeout=5,follow_redirects=False)
    try:
        r=client.get(BY_TAG)
        if r.status_code==404:return None
        if not r.is_success:return 'Chưa xác minh được bản online; giữ dữ liệu cục bộ.'
        try:prior=decode(r.json())
        except Exception:raise SyncError('Bản online tồn tại nhưng không hợp lệ; không khởi động worker để tránh ghi đè.') from None
        if campaign_rollover(prior,local):return None
        if not local or local['account'].get('account_id')!=prior['account']['account_id']:
            raise SyncError('Bản online thuộc tài khoản khác hoặc thiếu DB. Khôi phục đúng backup trước khi chạy worker.')
        if local['account']['closed']<prior['account']['closed']:
            raise SyncError('Bản backup cũ hơn số giao dịch online. Cần bản backup mới nhất trước khi chạy tiếp.')
        if local['ts']<prior['ts']:
            p=prior['account'];l=local['account']
            signature=lambda a:{c:(v['opened'],v['entry'],v['qty'],v.get('side','LONG')) for c,v in a['positions'].items()}
            if abs(p['cash']-l['cash'])>1e-7 or signature(p)!=signature(l):
                raise SyncError('Tiền mặt/vị thế của backup khác bản online. Cần kiểm tra và khôi phục bản mới nhất.')
        return None
    except httpx.HTTPError:return 'Không xác minh được bản online; giữ dữ liệu cục bộ.'
    finally:
        if owned:client.close()

def publish_latest(token):
    snap=read_snapshot()
    if not snap:raise SyncError('Chưa có dữ liệu tài khoản')
    return publish(token,snap)

def get_token():
    token=os.environ.get('PAPER_SYNC_TOKEN','').strip()
    if token:return token
    if os.name!='nt':return None
    try:
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring().get_password(SERVICE,REPO)
    except Exception:return None

def configure():
    if os.name!='nt':raise SystemExit('Trên Linux/server, cấu hình biến môi trường bí mật PAPER_SYNC_TOKEN.')
    from keyring.backends.Windows import WinVaultKeyring
    print('CHI MO PHONG: So du va giao dich gia lap se hien cong khai tren website va GitHub. Khong gui file backup, hostname hay token.')
    print('Tao fine-grained token tai:',TOKEN_URL)
    print('Chon ONLY SELECT REPOSITORIES: coin, Contents: Read and write. Khong cap quyen khac.')
    print('Khong gui token qua chat; chi nhap tai cua so nay.')
    token=getpass.getpass('GitHub token (an khi nhap): ').strip()
    if not token or not token.startswith('github_pat_'):raise SystemExit('Can fine-grained token github_pat_...')
    try:
        with httpx.Client(headers=headers(token),timeout=10,follow_redirects=False) as client:
            r=client.get(f'https://api.github.com/repos/{REPO}');_status(r)
            if r.json().get('full_name','').lower()!=REPO.lower() or r.json().get('private'):raise SyncError('Repo khong phai coin cong khai')
            # Never claim a read check proves write permission.
            WinVaultKeyring().set_password(SERVICE,REPO,token)
    except Exception:raise SystemExit('Khong kiem tra/luu duoc token. Kiem tra quyen, mang va Windows Credential Manager.') from None
    print('Da luu token trong Windows Credential Manager. Khoi dong lai worker; kiem tra trang thai dong bo. Quyen ghi se duoc xac nhan khi publish.')

class PublicReader:
    """Shared reader cache: preserve last good data on network errors, never synthesize balance."""
    def __init__(self):
        self.lock=threading.Lock();self.next=0;self.data=None;self.error=None
    def read(self,client=None,now=None):
        clock=time.monotonic() if now is None else now
        with self.lock:
            if clock<self.next:return self.data,self.error
            self.next=clock+READ_INTERVAL
            owned=client is None
            client=client or httpx.Client(headers=headers(),timeout=5,follow_redirects=False)
            try:
                r=client.get(BY_TAG)
                if r.status_code==404:
                    self.error='Chưa có bản đồng bộ từ worker Windows.'
                else:
                    _status(r);d=decode(r.json())
                    if self.data and (d['ts']<self.data['ts'] or d['account']['account_id']!=self.data['account']['account_id']):
                        self.error='Bản đồng bộ không nhất quán; giữ bản gần nhất đã xác minh.'
                    else:self.data=d;self.error=None
            except SyncError as e:self.error=str(e);self.next=max(self.next,clock+e.retry)
            except Exception:self.error='Không đọc được dữ liệu đồng bộ; giữ lại bản gần nhất nếu có.'
            finally:
                if owned:client.close()
            return self.data,self.error

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['configure','status','disable'])
    a=p.parse_args()
    if a.action=='configure':configure()
    elif a.action=='status':print('Da cau hinh token' if get_token() else 'Chua cau hinh token')
    else:
        if os.name!='nt':raise SystemExit('Remove PAPER_SYNC_TOKEN from your server environment.')
        from keyring.backends.Windows import WinVaultKeyring
        try:WinVaultKeyring().delete_password(SERVICE,REPO)
        except Exception:pass
        print('Da yeu cau xoa token cuc bo. Khoi dong lai worker; ban cong khai cu khong tu bi xoa.')

