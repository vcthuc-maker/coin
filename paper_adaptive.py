"""Bounded forward-only model selector for the paper account.

The same forward quote/exit stream evaluates nested entry filters, not
independent bets. A selected filter must pass a *future* cohort before the
paper ledger may allocate funds. Never changes stops, leverage or risk size.
"""
from __future__ import annotations
import json, math
import paper_v13 as v13_model
V13_PROFILE_NAMES=v13_model.PROFILE_NAMES
WIDE_REVISION=1
WIDE_BASE='v152_base'
WIDE_PROFILE_NAMES={'v152_momentum':'Mở rộng · động lượng','v152_flow':'Mở rộng · dòng lệnh','v152_liquid':'Mở rộng · thanh khoản'}
FORWARD_PROFILE_NAMES={**V13_PROFILE_NAMES,**WIDE_PROFILE_NAMES}
WIDE_MIN_SCORE=50

def wide_profiles(score,x,side):
    """Predeclared, nested V15.2 hypotheses; no missing data imputation."""
    if not numeric(score) or score<WIDE_MIN_SCORE or side not in ('LONG','SHORT'):return []
    keys=('buy_usdt60','sell_usdt60','prev_buy_usdt60','prev_sell_usdt60','flow_trades60','prev_flow_trades60','rvol','r3','r5','r15','spread','turnover')
    if not all(numeric(x.get(k)) for k in keys):return []
    b,s,pb,ps,ct,pc,rv,r3,r5,r15,spread,turnover=(x[k] for k in keys)
    if min(b,s,pb,ps)<0 or min(ct,pc)<3 or min(b+s,pb+ps)<=0:return []
    share=min(b/(b+s),pb/(pb+ps)) if side=='LONG' else min(s/(b+s),ps/(pb+ps))
    if share<.50:return []
    sign=1 if side=='LONG' else -1
    result=[WIDE_BASE]
    if sign*r3>=.20 and sign*r5>=.40 and sign*r15>=.50:result.append('v152_momentum')
    if share>=.55:
        dominant=min(b,pb) if side=='LONG' else min(s,ps)
        if dominant>=100:result.append('v152_flow')
    if spread<=.10 and turnover>=1_000_000 and rv>=1:result.append('v152_liquid')
    return result


VERSION=10
REVISION=1
TARGET_WIN=.70
MIN_SAMPLE=40
MIN_DAYS=5
MIN_COINS=8
MIN_LOWER=.54  # 28/40 wins has 95% Wilson lower bound 54.57%
MIN_MEAN=.10  # percentage points of net return per signal
MIN_PF=1.3
MAX_CENSOR=.10
WINDOW=90*86400
REVIEW=300  # fast safety monitoring
V14_REVIEW=3600
V14_RETRY=3600
WIDE_REVIEW=900
V14_MIN_BLOCKS=4
V14_SCORE=70
RETRY=7*86400
VALIDITY=30*86400
MAX_ROWS=12000
PROFILE_NAMES={'standard':'Chọn lọc 85+','selective':'Chặt 90+','strict':'Rất chặt 95+'}
V12_PROFILE_NAMES={'v12_early':'Nền trước pump','v12_volume':'Dòng tiền tăng','v12_low_cost':'Spread thấp','v12_postpump':'Sau pump xác nhận','v12_context':'Bối cảnh top gainer đã kiểm chứng'}
REGIMES={'BULL','BEAR','MIXED'}
STRATEGIES={'prepump','pump','continuation','recovery','postpump','predump','breakdown','downtrend'}
LOW_RISK='Tập thử rủi ro thấp'
COMPLETED={'target','stop','timeout','trail','flow_exit','protect','data_exit'}

def numeric(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)

def group(strategy,regime):
    return strategy+'|'+regime if strategy in STRATEGIES and regime in REGIMES else None

def valid_group(value):
    if not isinstance(value,str):return False
    parts=value.split('|')
    return len(parts)==2 and group(*parts)==value

def profiles(score,x,side,*,minimum=85):
    """Fixed, predeclared filters; eligibility rechecked at the next quote."""
    if not numeric(score) or side not in ('LONG','SHORT'):return []
    keys=('spread','rvol','buy_usdt60','sell_usdt60','prev_buy_usdt60','prev_sell_usdt60')
    if not all(numeric(x.get(k)) and x[k]>=0 for k in keys):return []
    b,s,pb,ps=(x[k] for k in keys[2:])
    if b+s<=0 or pb+ps<=0:return []
    dominance=min(b/(b+s),pb/(pb+ps)) if side=='LONG' else min(s/(b+s),ps/(pb+ps))
    result=[]
    for name,min_score,max_spread,min_share,min_rvol in (
        ('standard',minimum,.50,.55,1.3),
        ('selective',90,.15,.60,1.5),
        ('strict',95,.10,.65,1.8),
    ):
        if score>=min_score and x['spread']<=max_spread and dominance>=min_share and x['rvol']>=min_rvol:result.append(name)
    return result

def research_profiles(score,x,side,*,minimum=85):
    # New, predeclared branches. Only V12 forward forecasts can acquire these labels.
    base=profiles(score,x,side,minimum=minimum)
    if not base:return []
    result=list(base)
    b,s,pb,ps=(x[k] for k in ('buy_usdt60','sell_usdt60','prev_buy_usdt60','prev_sell_usdt60'))
    share=min(b/(b+s),pb/(pb+ps)) if side=='LONG' else min(s/(b+s),ps/(pb+ps))
    change=x.get('change24');rvol=x['rvol'];spread=x['spread']
    if side=='LONG' and numeric(change) and -3<=change<=15 and spread<=.25 and rvol>=1.5:result.append('v12_early')
    if rvol>=2 and share>=.60 and spread<=.25:result.append('v12_volume')
    if spread<=.10 and share>=.55:result.append('v12_low_cost')
    if side=='SHORT' and numeric(change) and change>=15 and share>=.62 and spread<=.20:result.append('v12_postpump')
    if side=='LONG' and x.get('gainer_context') is True and spread<=.25:result.append('v12_context')
    return result

def v13_profiles(score,x,side):
    base=research_profiles(score,x,side)
    return base+v13_model.profiles(x,side) if base else []

def v14_profiles(score,x,side):
    base=research_profiles(score,x,side,minimum=V14_SCORE)
    return base+v13_model.profiles(x,side) if base else []

def v13_report(rows,profile,start,now,*,v14=False,v15=False):
    # Every challenger and comparator comes from the same post-upgrade era.
    eligible=[r for r in rows if r.get('collector_engine')==(17 if v15 else 16 if v14 else 15)]
    wide=profile in WIDE_PROFILE_NAMES
    if wide:
        eligible=[r for r in eligible if v15 and r.get('wide_entry') and r.get('sampling_revision')==WIDE_REVISION and WIDE_BASE in r.get('adaptive_profiles',[])]
    else:
        eligible=[r for r in eligible if not r.get('wide_entry')]
    if v14:
        # First observable event per coin/hour; deduplicate across every profile
        # before selecting the subset, including censored outcomes.
        unique={}
        for row in sorted((r for r in eligible if r['entry_ts']>start and r['completed_at']<now),key=lambda r:(r['entry_ts'],r.get('id',''))):
            unique.setdefault((row['coin'],row['entry_ts']//3600),row)
        eligible=list(unique.values())
    chosen=cohort(eligible,profile,start,now)
    baseline=cohort(eligible,WIDE_BASE if wide else 'standard',start,now)
    valid=lambda rs:[r for r in rs if r.get('status') in COMPLETED and numeric(r.get('return_pct'))]
    result={**metrics(chosen),**v13_model.robustness(valid(chosen),valid(baseline)),
            'baseline_censor':metrics(baseline)['censor']}
    if v14:
        buckets={}
        for r in valid(chosen):buckets.setdefault(r['entry_ts']//3600,[]).append(r['return_pct'])
        means=[sum(v)/len(v) for v in buckets.values()]
        result.update(blocks=len(means),hour_mean=sum(means)/len(means) if means else None,
                      positive_blocks=sum(v>v13_model.EXTRA_COST_PCT for v in means))
    return result

def v13_qualified(m):
    return (qualified(m) and v13_model.robust_qualified(m)
            and numeric(m.get('baseline_censor')) and m['baseline_censor']<=MAX_CENSOR)

def v14_qualified(m):
    # No calendar-day floor. Keep the original PnL, Wilson, PF and stress
    # constraints; require diverse coins and hourly observation clusters.
    return (m['n']>=v13_model.MIN_NEW_SAMPLES and m['coins']>=v13_model.MIN_NEW_COINS
            and m.get('blocks',0)>=V14_MIN_BLOCKS and m.get('baseline_n',0)>=v13_model.MIN_NEW_SAMPLES
            and m['censor']<=MAX_CENSOR and m['win_rate']>=TARGET_WIN and m['lower']>=MIN_LOWER
            and m['mean']>=MIN_MEAN and (m['pf']>=MIN_PF if m['pf'] is not None else m['profit']>0)
            and numeric(m.get('baseline_censor')) and m['baseline_censor']<=MAX_CENSOR
            and numeric(m.get('stress_mean')) and m['stress_mean']>0
            and numeric(m.get('hour_mean')) and m['hour_mean']>v13_model.EXTRA_COST_PCT
            and m.get('positive_blocks',0)>=math.ceil(.6*m['blocks'])
            and numeric(m.get('edge_vs_standard')) and m['edge_vs_standard']>=v13_model.MIN_EDGE_PCT)

def profile_qualified(profile,m,*,v14=False):
    return (v14_qualified(m) if v14 else v13_qualified(m)) if profile in FORWARD_PROFILE_NAMES else qualified(m)

def shadow_reset(now,reason,retry=0):
    return {'stage':'collect','profile':None,'started_at':now,'selected_at':None,
            'retry_at':now+retry,'reason':reason,'training':None,'validation':None,'reports':{}}

def shadow_review(state,key,g,rows,now,frozen):
    """Maintain a separate challenger even while the legacy champion is active.
    A failed challenger doesn't disable a proven incumbent or reuse its holdout.
    """
    v14=bool(state.get('v14'))
    retry=V14_RETRY if v14 else RETRY
    v15=bool(state.get('v15'))
    version='V15' if v15 else 'V14' if v14 else 'V13'
    names=FORWARD_PROFILE_NAMES if v15 and state.get('wide_revision')==WIDE_REVISION else V13_PROFILE_NAMES
    report_for=lambda p,start:v13_report(rows,p,start,now,v14=v14,v15=v15)
    qualify=v14_qualified if v14 else v13_qualified
    def sufficient(m):
        return (m['n']>=v13_model.MIN_NEW_SAMPLES and m['coins']>=v13_model.MIN_NEW_COINS
                and m['blocks']>=(V14_MIN_BLOCKS if v14 else v13_model.MIN_NEW_BLOCKS)
                and (v14 or m['days']>=v13_model.MIN_NEW_DAYS))
    shadow=g.setdefault('v13_shadow',shadow_reset(now,'Thu mẫu mới '+version))
    if shadow['stage']=='collect':
        reports={p:report_for(p,shadow['started_at']) for p in names}
        shadow['reports']=reports
        if frozen or now<shadow['retry_at']:return
        good=[p for p,m in reports.items() if qualify(m) and p!=g.get('profile')
              and (g.get('stage')!='active' or (p in WIDE_PROFILE_NAMES)==(g.get('profile') in WIDE_PROFILE_NAMES))]
        if not good:return
        p=max(good,key=lambda p:(reports[p]['stress_mean'],reports[p]['edge_vs_standard'],reports[p]['lower'],p))
        shadow.update(stage='validate',profile=p,selected_at=now,training=reports[p],validation=None,
                      reason='Challenger '+version+' đã chọn — chờ cohort tương lai')
        event(state,key,now,'v13_select',p)
        return
    p=shadow['profile'];start=shadow['selected_at']
    if p not in names:
        g['v13_shadow']=shadow_reset(now,'Hồ sơ mở rộng đang tắt — quay lại thu mẫu');return
    report=report_for(p,start);shadow['validation']=report
    if frozen:return
    enough=sufficient(report)
    if now-start>=VALIDITY or (report['total']>=v13_model.MIN_NEW_SAMPLES and report['censor']>MAX_CENSOR) or (enough and not qualify(report)):
        g['v13_shadow']=shadow_reset(now,'Challenger không đạt hoặc hết hạn — thu mẫu mới',retry)
        event(state,key,now,'v13_reject',p);return
    if not enough:return
    if g.get('stage')=='active':
        incumbent=report_for(g['profile'],start)
        if not sufficient(incumbent) or incumbent['censor']>MAX_CENSOR:
            shadow['reason']='Chờ đủ mẫu đối chứng của bộ lọc đang hoạt động';return
        if p==g['profile'] or report['mean']<incumbent['mean']+v13_model.MIN_EDGE_PCT:
            g['v13_shadow']=shadow_reset(now,'Không vượt bộ lọc đang hoạt động — giữ nguyên',retry)
            event(state,key,now,'v13_reject',p);return
    # Same paper gate, same risk and exit policy; all validation statistics retained.
    g.update(stage='active',profile=p,training=shadow['training'],validation=report,
             activated_at=now,last_verified_at=now,selected_at=start,monitor=None,actual=None,
             reason=version+' đạt kiểm chứng tương lai + đối chứng + stress chi phí')
    event(state,key,now,'v13_promote',p)
    g['v13_shadow']=shadow_reset(now,'Tiếp tục tìm challenger mới sau khi kích hoạt',retry)

def init_group(now):
    return {'stage':'collect','profile':None,'training_from':now,'selected_at':None,'activated_at':None,
            'retry_at':0,'reason':'Thu thập dữ liệu mới, chưa sử dụng số dư','training':None,'validation':None,'monitor':None}

def policy():
    return {'target_win':TARGET_WIN,'min_lower':MIN_LOWER}

def fresh_state(now):
    return {'revision':REVISION,'policy':policy(),'started_at':now,'reviewed_at':0,'frozen':False,'groups':{},'events':[]}

def metrics(rows):
    """PnL > 0 is a winning signal; zero is nonwinning. Missing is explicit.
    Wilson interval is descriptive; correlated coin returns violate independence.
    """
    valid=[r for r in rows if r.get('status') in COMPLETED and numeric(r.get('return_pct'))]
    values=[r['return_pct'] for r in valid];n=len(values);wins=sum(v>0 for v in values)
    pos=sum(max(v,0) for v in values);neg=sum(max(-v,0) for v in values)
    ratio=wins/n if n else None
    z=1.96
    lower=((ratio+z*z/(2*n)-z*math.sqrt(ratio*(1-ratio)/n+z*z/(4*n*n)))/(1+z*z/n)) if n else None
    return {'n':n,'total':len(rows),'wins':wins,'win_rate':ratio,'lower':lower,
            'mean':sum(values)/n if n else None,'pf':pos/neg if neg else None,
            'profit':pos,'loss':neg,'censor':(len(rows)-n)/len(rows) if rows else None,
            'days':len({int(r['entry_ts'])//86400 for r in valid}),
            'coins':len({r['coin'] for r in valid})}

def qualified(m):
    return (m['n']>=MIN_SAMPLE and m['days']>=MIN_DAYS and m['coins']>=MIN_COINS
            and m['censor']<=MAX_CENSOR and m['win_rate']>=TARGET_WIN and m['lower']>=MIN_LOWER
            and m['mean']>=MIN_MEAN and (m['pf']>=MIN_PF if m['pf'] is not None else m['profit']>0))

def cohort(rows,profile,start,now):
    return [r for r in rows if profile in r.get('adaptive_profiles',[]) and r['entry_ts']>start and r['completed_at']<now]

def event(state,key,now,action,reason):
    state['events']=(state.get('events',[])+[{'ts':now,'group':key,'action':action,'reason':reason}])[-20:]

def retreat(state,key,g,now,reason):
    # A failed model must collect a new training cohort, then a new validation.
    # Never repeatedly reuse the failed holdout or fall back to an unproven model.
    retry=V14_RETRY if state.get('v14') else RETRY
    old=g.get('profile');g['last_retired']={'profile':old,'training':g.get('training'),'validation':g.get('validation'),'monitor':g.get('monitor'),'actual':g.get('actual')}
    g.update(stage='collect',profile=None,training_from=now,selected_at=None,activated_at=None,retry_at=now+retry,reason=reason,training=None,training_profiles={},validation=None,monitor=None,actual=None)
    if state.get('v13_only'):
        g['v13_shadow']=shadow_reset(now,'Khóa nhóm — thu cohort mới',retry)
    g['last_disabled_profile']=old
    event(state,key,now,'disable',reason)

def forecast_rows(db,now):
    rows=[]
    sql="""SELECT payload FROM forecasts WHERE ts>=? AND status NOT IN ('queued','open','missed_entry')
           AND json_extract(payload,'$.strategy_version')=? AND json_extract(payload,'$.adaptive_revision')=?
           ORDER BY ts DESC LIMIT ?"""
    for (raw,) in db.execute(sql,(now-WINDOW,VERSION,REVISION,MAX_ROWS)):
        f=json.loads(raw)
        if not valid_group(f.get('adaptive_group')) or not numeric(f.get('entry_ts')) or not numeric(f.get('completed_at')):continue
        if not f['entry_ts']<=f['completed_at']<now or not isinstance(f.get('coin'),str):continue
        if not isinstance(f.get('adaptive_profiles'),list):continue
        rows.append(f)
    return rows

def review(db,state,now,frozen=False,force=False,auto=False,v13=False,v13_only=False,v14=False,v15=False,wide=False):
    """Mutates only caller-owned state, which is persisted atomically with ledger."""
    if not isinstance(state,dict) or state.get('revision')!=REVISION:state=fresh_state(now)
    if v15 and not state.get('v15'):
        old=state
        state=fresh_state(now)
        state.update(v15=True,v14=True,v14_history=old,profile_reviewed_at=0)
        force=True
        event(state,'ALL',now,'v15_upgrade','Chính sách thoát V15 mới; giữ sổ, kiểm chứng từ cohort 17 riêng')
    if state.get('v15') and not v15:return state
    if v15:v14=True
    if v14 and not state.get('v14'):
        # Do not use the old 85+ cohort as evidence for the 70+ population.
        # Archive its state without changing the ledger, raw forecasts or positions.
        old=state
        state=fresh_state(now)
        state.update(v14=True,v13_history=old,profile_reviewed_at=0)
        force=True
        event(state,'ALL',now,'v14_upgrade','Giữ sổ V13; mở cohort 70+ riêng, không hồi tố')
    if state.get('v14') and not v14:
        return state
    wide_active=bool(v15 and wide)
    if bool(state.get('wide_revision'))!=wide_active:
        state['wide_revision']=WIDE_REVISION if wide_active else 0
        force=True
    state['frozen']=bool(frozen)
    if v13_only or v14:
        v13_only=True
        state['v13_only']=True
        v13=True
    # Re-evaluate the existing cohorts once under the new policy, without resetting
    # old history, changing dates, or reviving previously retired groups.
    if state.get('policy')!=policy():
        state['policy']=policy();force=True
        event(state,'ALL',now,'policy','Chuẩn V12.1: tỷ lệ lời ≥70%, cận dưới Wilson ≥54%; giữ nguyên mẫu cũ')
    period=WIDE_REVIEW if wide_active else V14_REVIEW
    profile_due=not v14 or not state.get('profile_reviewed_at') or now//period>state['profile_reviewed_at']//period
    if not force and state['reviewed_at'] and now-state['reviewed_at']<REVIEW and not (v14 and profile_due):return state
    state['reviewed_at']=now
    if profile_due:state['profile_reviewed_at']=now
    buckets={}
    for f in forecast_rows(db,now):
        if not v13_only or f.get('collector_engine')==(17 if v15 else 16 if v14 else 15):buckets.setdefault(f['adaptive_group'],[]).append(f)
    groups=state['groups']
    names=FORWARD_PROFILE_NAMES if wide_active else V13_PROFILE_NAMES
    for k in buckets:
        if k not in groups:groups[k]=init_group(state['started_at'])
    # Monitor actual ledger allocations, not just hypothetical forecasts.
    actual={}
    for (raw,) in db.execute("""SELECT payload FROM trades WHERE ts>=? AND json_extract(payload,'$.strategy_version')=? AND json_extract(payload,'$.adaptive_revision')=? ORDER BY ts DESC LIMIT ?""",(now-WINDOW,VERSION,REVISION,MAX_ROWS)):
        r=json.loads(raw);key=r.get('adaptive_group')
        if v15 and r.get('collector_engine')!=17:continue
        if (not v13_only or r.get('adaptive_profile') in names) and valid_group(key) and numeric(r.get('net_pct')) and numeric(r.get('net_usdt')) and numeric(r.get('closed_at')) and r['closed_at']<=now:
            actual.setdefault(key,[]).append(r)
    for key,g in groups.items():
        rows=buckets.get(key,[])
        if g.get('profile') in WIDE_PROFILE_NAMES and not wide_active:
            retreat(state,key,g,now,'Hồ sơ mở rộng đã tắt — giữ lịch sử và thu mẫu mới')
        if v13_only and g.get('profile') is not None and g.get('profile') not in names:
            g.update(init_group(now))
        if g.get('profile') in FORWARD_PROFILE_NAMES and not v13:
            continue  # old worker cannot authorize new research labels
        if v13 and profile_due:shadow_review(state,key,g,rows,now,frozen)
        if v13_only and g['stage']!='active':
            continue  # only the V13 challenger can activate this campaign
        if g['stage']=='collect':
            reports={p:metrics(cohort(rows,p,g['training_from'],now)) for p in (list(PROFILE_NAMES)+list(V12_PROFILE_NAMES) if auto else PROFILE_NAMES)}
            g['training_profiles']=reports
            if frozen or now<g['retry_at']:continue
            good=[p for p,m in reports.items() if qualified(m)]
            if not good:continue
            # Select on training only. Future entry times define the holdout.
            chosen=max(good,key=lambda p:(reports[p]['lower'],reports[p]['mean'],reports[p]['n']))
            g.update(stage='validate',profile=chosen,selected_at=now,activated_at=None,
                     training=reports[chosen],validation=metrics([]),monitor=None,
                     reason='Đã chọn từ mẫu học; chờ kiểm chứng tương lai độc lập')
            event(state,key,now,'select',chosen)
        elif g['stage']=='validate':
            m=metrics(cohort(rows,g['profile'],g['selected_at'],now));g['validation']=m
            if frozen:continue
            if m['total']>=MIN_SAMPLE and m['censor']>MAX_CENSOR:
                retreat(state,key,g,now,'Mẫu kiểm chứng thiếu chuỗi quá 10%')
            elif m['n']>=MIN_SAMPLE and m['days']>=MIN_DAYS and m['coins']>=MIN_COINS:
                if qualified(m):
                    g.update(stage='active',activated_at=now,last_verified_at=now,reason='Đạt ngưỡng mẫu tương lai; cho phép thử vốn thấp')
                    event(state,key,now,'activate',g['profile'])
                else:retreat(state,key,g,now,f'Mẫu tương lai không đạt {TARGET_WIN:.0%} / hiệu quả ròng / độ tin cậy')
        elif g['stage']=='active':
            samples=cohort(rows,g['profile'],g['activated_at'],now)
            samples=sorted(samples,key=lambda r:(r['completed_at'],r['entry_ts']))[-30:]
            m=metrics(samples);g['monitor']=m
            trades=[r for r in actual.get(key,[]) if r.get('adaptive_profile')==g['profile'] and r.get('adaptive_activated_at')==g['activated_at']]
            # SQL order is newest first; keep newest 10 for the live-paper guard.
            trades=sorted(trades,key=lambda r:r['closed_at'],reverse=True)[:10]
            g['actual']={'n':len(trades),'wins':sum(r['net_pct']>0 for r in trades),'net_pct_sum':sum(r['net_pct'] for r in trades),'net_usdt':sum(r['net_usdt'] for r in trades)}
            if len(trades)>=10 and (g['actual']['wins']/len(trades)<TARGET_WIN or g['actual']['net_usdt']<=0):
                retreat(state,key,g,now,'Sổ giả lập suy giảm — khóa nhóm, quay lại kiểm chứng')
            elif m['total']>=20 and m['censor']>MAX_CENSOR:
                retreat(state,key,g,now,'Dữ liệu theo dõi thiếu chuỗi — khóa nhóm')
            elif m['n']>=20 and (m['win_rate']<TARGET_WIN or m['mean']<=(v13_model.EXTRA_COST_PCT if g.get('profile') in FORWARD_PROFILE_NAMES else 0) or (m['pf'] is not None and m['pf']<1)):
                retreat(state,key,g,now,'Mẫu theo dõi suy giảm — khóa nhóm, quay lại kiểm chứng')
            elif now-g.get('last_verified_at',g['activated_at'])>=VALIDITY:
                recent=cohort(rows,g['profile'],g.get('last_verified_at',g['activated_at']),now)
                renewal=metrics(sorted(recent,key=lambda r:(r['completed_at'],r['entry_ts']))[-60:])
                if g.get('profile') in FORWARD_PROFILE_NAMES:
                    renewal=v13_report(rows,g['profile'],g.get('last_verified_at',g['activated_at']),now,v14=v14,v15=v15)
                if profile_qualified(g['profile'],renewal,v14=v14):
                    g['last_verified_at']=now;event(state,key,now,'renew',f'Mẫu mới đạt lại chuẩn {TARGET_WIN:.0%}')
                else:retreat(state,key,g,now,'Hết 30 ngày, chưa tái xác nhận trên đủ mẫu mới')
    return state

def permit(state,key,eligible,now):
    if not valid_group(key) or not isinstance(state,dict) or state.get('revision')!=REVISION:return None
    if state.get('policy')!=policy():return None
    g=state.get('groups',{}).get(key,{})
    # Periodic review is mandatory. Missing/stale state can never open a trade.
    reviewed=state.get('reviewed_at')
    if not numeric(reviewed) or not 0<=now-reviewed<=2*REVIEW:return None
    if g.get('stage')!='active' or g.get('profile') not in eligible:return None
    if state.get('v13_only') and g.get('profile') not in FORWARD_PROFILE_NAMES:return None
    if g.get('profile') in WIDE_PROFILE_NAMES and state.get('wide_revision')!=WIDE_REVISION:return None
    if not numeric(g.get('activated_at')) or g['activated_at']>now:return None
    verified=g.get('last_verified_at',g['activated_at'])
    if not numeric(verified) or not 0<=now-verified<VALIDITY:return None
    if not isinstance(g.get('validation'),dict) or not profile_qualified(g['profile'],g['validation'],v14=bool(state.get('v14'))):return None
    return {'adaptive_profile':g['profile'],'adaptive_activated_at':g['activated_at']}

def public_view(state):
    """Bounded summary, deliberately no raw signals or trade history."""
    if not isinstance(state,dict) or state.get('revision')!=REVISION:return None
    rows=[]
    for key,g in sorted(state.get('groups',{}).items()):
        rows.append({'group':key,'stage':g['stage'],'profile':g.get('profile'),'reason':g['reason'],
                     'training':g.get('training'),'validation':g.get('validation'),'monitor':g.get('monitor'),
                     'training_profiles':g.get('training_profiles',{}),'actual':g.get('actual'),'v13_shadow':g.get('v13_shadow')})
    return {'revision':REVISION,'policy':state.get('policy',{'target_win':.75,'min_lower':.60}),'started_at':state['started_at'],'reviewed_at':state['reviewed_at'],
            'frozen':state.get('frozen',False),'v14':bool(state.get('v14')),'v15':bool(state.get('v15')),'profile_reviewed_at':state.get('profile_reviewed_at'),'wide_revision':state.get('wide_revision',0),'groups':rows,'events':state.get('events',[])[-10:]}
