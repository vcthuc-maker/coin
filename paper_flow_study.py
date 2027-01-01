"""V15.1 forward-only diagnostics. Never opens positions or supplies adaptive evidence.
All variants use the same observed entry; no extra market requests or focus pins.
"""
from __future__ import annotations
from collections import Counter
from copy import deepcopy
import json

REVISION=1
ALTERNATIVES=(30,45,60)
MINUTES=(1,3,5,15)
TOLERANCE=20
MAX_ACTIVE=64
MAX_LIFE=7200
RETENTION=7*86400
REASONS={
    'outside_focus':'Ngoài trọng tâm', 'turnover':'GTGD 24H thấp',
    'flow_data':'Thiếu/đang thu dòng lệnh', 'spread':'Spread', 'rvol':'RVOL',
    'flow_volume':'Số deal/GTGD dòng lệnh', 'flow_direction':'Lực mua/bán/CVD',
    'short_group':'SHORT: thanh khoản/dòng lệnh/OI', 'short_structure':'SHORT: cấu trúc/xu hướng',
    'long_structure':'LONG: cấu trúc', 'funding':'Funding', 'oi':'OI',
    'trend':'Xu hướng/động lượng', 'wick':'Râu nến', 'missing':'Thiếu dữ liệu khác',
    'score':'Điểm dưới 70', 'other':'Điều kiện khác',
}

def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS flow_studies (id TEXT PRIMARY KEY, started_at INTEGER NOT NULL, active INTEGER NOT NULL, payload TEXT NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS flow_study_active ON flow_studies(active,started_at)')

def _save(db,s):
    active=int(bool(s['baseline']['status']=='open' or any(v['status']=='open' for v in s['variants'].values()) or (s.get('post') and not s['post']['done'])))
    db.execute('INSERT OR REPLACE INTO flow_studies VALUES (?,?,?,?)',(s['id'],s['started_at'],active,json.dumps(s,ensure_ascii=False,allow_nan=False,separators=(',',':'))))

def _get(db,id):
    row=db.execute('SELECT payload FROM flow_studies WHERE id=?',(id,)).fetchone()
    return json.loads(row[0]) if row else None

def start(db,f,q):
    """Call only at a valid new V15 forecast fill, never for historic rows."""
    if db.execute('SELECT COUNT(*) FROM flow_studies WHERE active=1').fetchone()[0]>=MAX_ACTIVE:
        return False
    keys='coin side strategy entry entry_ts last_ts qty notional fee_in funding_usdt fund_rate exit_policy'.split()
    state={k:deepcopy(f[k]) for k in keys}
    state.update(status='open',peak_net=-1.)
    s={'id':f['id'],'started_at':f['entry_ts'],'coin':f['coin'],'side':f['side'],
       'entry_quote':q['ask'] if f['side']=='LONG' else q['bid'],
       'baseline':{'status':'open'},'variants':{str(sec):deepcopy(state) for sec in ALTERNATIVES},'post':None}
    _save(db,s)
    return True

def finish(db,f,q=None):
    """Actual baseline outcome; not a second simulated ledger or adaptive row."""
    s=_get(db,f['id'])
    if not s or s['baseline']['status']!='open':return
    if q is None or 'return_pct' not in f:
        s['baseline']={'status':'censored','reason':f['status']}
        for v in s['variants'].values():
            if v['status']=='open':v.update(status='censored',reason='baseline_missing')
    else:
        px=q['bid'] if s['side']=='LONG' else q['ask'];sign=1 if s['side']=='LONG' else -1
        s['baseline']={'status':'complete','exit_code':f['status'],'net_pct':f['return_pct'],
                       'quote_pct':sign*(px/s['entry_quote']-1)*100,'hold_s':q['ts']-s['started_at']}
        s['post']={'exit_ts':q['ts'],'exit_quote':px,'last_ts':q['ts'],'points':{},'done':False}
    _save(db,s)

def advance(db,quotes,candidates,now):
    # Deferred import keeps the execution engine independent from diagnostics at import.
    import paper_survival as p
    for (raw,) in db.execute('SELECT payload FROM flow_studies WHERE active=1').fetchall():
        s=json.loads(raw);q=p.quote(quotes.get(s['coin']),now);x=candidates.get(s['coin'])
        for sec,v in s['variants'].items():
            if v['status']!='open':continue
            if now-s['started_at']>MAX_LIFE:
                v.update(status='censored',reason='study_horizon');continue
            if not q or q['ts']<=v['last_ts']:
                if now-v['last_ts']>p.GAP_LIMIT:v.update(status='censored',reason='quote_gap')
                continue
            if q['ts']-v['last_ts']>p.GAP_LIMIT:
                v.update(status='censored',reason='quote_gap');continue
            # No inference about unavailable order flow. A variant with missing
            # inputs is censored instead of being counted as a successful hold.
            if p.flow_trend(x,now,v['side'],v['strategy'])[0]=='missing':
                v.update(status='censored',reason='flow_missing');continue
            p.charge_funding(v,q);v['last_ts']=q['ts'];value=p.net_return(v,q)
            v['peak_net']=max(value,v['peak_net'])
            code,_=p.exit_decision(v,value,q['ts']-v['entry_ts'],x,forecast=True,now=now,flow_confirm=int(sec))
            if code:v.update(status='complete',exit_code=code,net_pct=value*100,hold_s=q['ts']-v['entry_ts'])
        post=s.get('post')
        if post and not post['done']:
            if q and q['ts']>post['last_ts']:
                px=q['bid'] if s['side']=='LONG' else q['ask'];sign=1 if s['side']=='LONG' else -1
                elapsed=q['ts']-post['exit_ts']
                for m in MINUTES:
                    if str(m) not in post['points'] and m*60<=elapsed<=m*60+TOLERANCE:
                        post['points'][str(m)]=sign*(px/post['exit_quote']-1)*100
                post['last_ts']=q['ts']
            if now>post['exit_ts']+MINUTES[-1]*60+TOLERANCE or len(post['points'])==len(MINUTES):post['done']=True
        if s['baseline']['status']=='open' and now-s['started_at']>MAX_LIFE:
            # Research cap only: do not modify the original forecast.
            s['baseline']={'status':'censored','reason':'study_horizon'}
        _save(db,s)
    db.execute('DELETE FROM flow_studies WHERE active=0 AND started_at<?',(now-RETENTION,))

def _mean(values):return sum(values)/len(values) if values else None

def report(db,now):
    rows=[json.loads(r[0]) for r in db.execute('SELECT payload FROM flow_studies WHERE started_at>=? AND started_at<=?',(now-86400,now))]
    baseline=[r['baseline'] for r in rows if r['baseline']['status']=='complete']
    result={'revision':REVISION,'total':len(rows),'baseline':{'measured':len(baseline),'positive':sum(v['net_pct']>0 for v in baseline),'quote_positive':sum(v['quote_pct']>0 for v in baseline),'mean_net_pct':_mean([v['net_pct'] for v in baseline]),'mean_quote_pct':_mean([v['quote_pct'] for v in baseline]),'mean_hold_s':_mean([v['hold_s'] for v in baseline])},'variants':{},'post':{}}
    for sec in ALTERNATIVES:
        states=[(r['baseline'],r['variants'][str(sec)]) for r in rows]
        pairs=[(b,v) for b,v in states if b['status']==v['status']=='complete']
        pending=sum(b['status']!='censored' and v['status']!='censored' and (b['status']=='open' or v['status']=='open') for b,v in states)
        result['variants'][str(sec)]={'paired':len(pairs),'pending':pending,'censored':len(states)-len(pairs)-pending,
            'baseline_mean_pct':_mean([b['net_pct'] for b,v in pairs]),'variant_mean_pct':_mean([v['net_pct'] for b,v in pairs]),
            'delta_mean_pct':_mean([v['net_pct']-b['net_pct'] for b,v in pairs]),'baseline_positive':sum(b['net_pct']>0 for b,v in pairs),'variant_positive':sum(v['net_pct']>0 for b,v in pairs)}
    for m in MINUTES:
        posts=[r['post'] for r in rows if r.get('post') and r['baseline'].get('exit_code')=='flow_exit']
        vals=[v['points'][str(m)] for v in posts if str(m) in v['points']]
        pending=sum(str(m) not in v['points'] and now<=v['exit_ts']+m*60+TOLERANCE for v in posts)
        result['post'][str(m)]={'total':len(posts),'measured':len(vals),'pending':pending,'missing':len(posts)-len(vals)-pending,'favorable':sum(v>0 for v in vals),'mean_pct':_mean(vals)}
    return result

def decision_codes(r):
    reason=str(r.get('reason',''));status=r.get('status');codes=set()
    if status=='Ngoài trọng tâm':return {'turnover' if 'GTGD 24h' in reason else 'outside_focus'}
    if 'Dòng lệnh:' in reason or 'dòng lệnh 3M' in reason or 'cửa sổ dòng lệnh' in reason or 'cửa sổ bán' in reason:codes.add('flow_data')
    if 'Spread' in reason:codes.add('spread')
    if 'RVOL' in reason and 'SHORT sau pump: chưa đủ' not in reason:codes.add('rvol')
    if '20 giao dịch' in reason or '1.500 USDT' in reason:codes.add('flow_volume')
    if 'Mua chủ động' in reason or 'CVD ratio' in reason or 'lực bán/CVD' in reason:codes.add('flow_direction')
    if 'SHORT chưa đủ thanh khoản' in reason or 'SHORT sau pump: chưa đủ' in reason:codes.add('short_group')
    if 'SHORT chưa xác nhận' in reason or 'SHORT chưa đạt' in reason or 'SHORT sau pump: chưa xác nhận' in reason or 'SHORT sau pump: chưa gãy' in reason or 'SHORT sau pump: thiếu đỉnh' in reason:codes.add('short_structure')
    if 'Không đạt cấu trúc 4 nhóm' in reason:codes.add('long_structure')
    if 'Funding' in reason:codes.add('funding')
    if 'OI 5M' in reason:codes.add('oi')
    if any(t in reason for t in ('BTC 5M','1M đang','60M giảm','PANIC SELL')):codes.add('trend')
    if 'Râu nến' in reason:codes.add('wick')
    if 'GTGD 24h' in reason:codes.add('turnover')
    if any(t in reason for t in ('Thiếu:', 'Thiếu dữ liệu','nến','bid/ask')) and not codes:codes.add('missing')
    if isinstance(r.get('score'),(int,float)) and r['score']<70:codes.add('score')
    return codes or {'other'}

def filter_report(db,now):
    statuses=Counter();reasons=Counter()
    for raw, in db.execute('SELECT payload FROM decision_log WHERE ts>=? AND ts<=?',(now-3600,now)):
        r=json.loads(raw);status=r.get('status','Chờ');statuses[status]+=1
        if status in ('Ngoài trọng tâm','Không đạt','Chờ xác nhận','PANIC SELL — KHÔNG VÀO','Khóa dữ liệu','Chờ dòng bán xác nhận','Chờ dòng mua xác nhận'):
            reasons.update(decision_codes(r))
    return {'observations':sum(statuses.values()),'reasons':dict(reasons),'statuses':dict(statuses)}
