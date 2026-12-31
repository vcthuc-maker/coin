"""V13 bounded, closed-bar Price Action research and local ticker continuity.
No network calls, orders, position sizing, or mutable strategy parameters here.
All proposed profiles must still pass the existing base signal and forward gate.
"""
from __future__ import annotations
from collections import deque
import math

PROFILE_NAMES = {
    'v13_momentum': 'Đồng thuận xu hướng 1H/15M',
    'v13_breakout': 'Phá vùng 5M + volume',
    'v13_failed_break': 'Phá vỡ ngược hướng thất bại',
    'v13_weak_pullback': 'Hồi yếu + tiếp diễn',
}
EXTRA_COST_PCT = .15  # additional round-trip stress, percentage points, not an observed fee
MIN_NEW_SAMPLES = 60
MIN_NEW_DAYS = 10
MIN_NEW_COINS = 12
MIN_NEW_BLOCKS = 20
MIN_EDGE_PCT = .10

def finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

def aggregate(rows, minutes, now):
    """UTC aligned complete bars only; don't bridge missing minutes."""
    period = minutes * 60
    groups = {}
    for r in rows:
        if len(r) != 6 or not all(finite(v) for v in r) or r[0] % 60 or r[0]+60 > now:
            continue
        t,o,h,l,c,v = r
        if min(o,h,l,c) <= 0 or v < 0 or h < max(o,c,l) or l > min(o,c):
            continue
        groups.setdefault(int(t)//period*period, {})[int(t)] = r
    out = []
    for start, g in sorted(groups.items()):
        if start+period > now or set(g) != set(range(start,start+period,60)):
            continue
        b = [g[t] for t in sorted(g)]
        out.append((start,b[0][1],max(r[2] for r in b),min(r[3] for r in b),b[-1][4],sum(r[5] for r in b)))
    return out

def tail(bars,n,period,now):
    b=bars[-n:]
    if len(b)!=n or not 0<=now-(b[-1][0]+period)<period:
        return []
    return b if all(y[0]-x[0]==period for x,y in zip(b,b[1:])) else []

def features(rows,now):
    """Predeclared hypotheses; no future bars, no claims about actual trader psychology."""
    h=tail(aggregate(rows,60,now),4,3600,now)
    q=tail(aggregate(rows,15,now),8,900,now)
    b=tail(aggregate(rows,5,now),14,300,now)
    if not h or not q or not b:
        return {}
    def direction(a):
        last=a[-1]; previous=a[-2]; older=a[-3]
        if last[4]>older[4] and last[2]>previous[2] and last[3]>previous[3]:
            return 1
        if last[4]<older[4] and last[2]<previous[2] and last[3]<previous[3]:
            return -1
        return 0
    hdir=direction(h); qdir=direction(q)
    trend=hdir if hdir==qdir else 0
    cur=b[-1]; prior=b[-13:-1]; hi=max(r[2] for r in prior); lo=min(r[3] for r in prior)
    mean_vol=sum(r[5] for r in prior)/len(prior)
    rvol=cur[5]/mean_vol if mean_vol>0 else 0
    mid=(cur[2]+cur[3])/2
    def sign(long,short):
        return 1 if long else -1 if short else 0
    breakout=sign(cur[4]>hi and rvol>=1.5,cur[4]<lo and rvol>=1.5)
    # Wick breaches previous support/resistance, but closed candle reclaims it.
    failed=sign(cur[3]<lo<cur[4] and cur[4]>mid,cur[2]>hi>cur[4] and cur[4]<mid)
    impulse=b[-8:-4]; pull=b[-4:-1]; pull_vol=sum(r[5] for r in pull)/len(pull)
    impulse_vol=sum(r[5] for r in impulse)/len(impulse)
    weak=sign(impulse[-1][4]>impulse[0][1] and pull[-1][4]<impulse[-1][4] and cur[4]>pull[-1][2] and 0<pull_vol<impulse_vol,
              impulse[-1][4]<impulse[0][1] and pull[-1][4]>impulse[-1][4] and cur[4]<pull[-1][3] and 0<pull_vol<impulse_vol)
    return {'v13_asof':cur[0]+300,'v13_trend':trend,'v13_breakout':breakout,
            'v13_failed_break':failed,'v13_pullback':weak,'v13_rvol5':rvol}

def profiles(x,side):
    """Only labels, provided base eligibility was already met."""
    s=1 if side=='LONG' else -1 if side=='SHORT' else 0
    if (not s or not finite(x.get('v13_asof')) or not finite(x.get('v13_observed_at'))
            or not 0<=x['v13_observed_at']-x['v13_asof']<=480 or x.get('v13_trend')!=s):
        return []
    out=['v13_momentum']
    for key,name in [('v13_breakout','v13_breakout'),('v13_failed_break','v13_failed_break'),('v13_pullback','v13_weak_pullback')]:
        if x.get(key)==s:
            out.append(name)
    return out

def robustness(rows,baseline):
    """Compared on same strategy/regime, collector and observation era.
    Day means give date clusters equal weight; blocks are diagnostic, not iid.
    """
    valid=[r for r in rows if finite(r.get('return_pct'))]
    base=[r for r in baseline if finite(r.get('return_pct'))]
    if not valid or not base:
        return {'stress_mean':None,'positive_days':0,'blocks':0,'edge_vs_standard':None,'baseline_n':len(base),'day_mean':None}
    daily={}
    for r in valid:
        daily.setdefault(r['entry_ts']//86400,[]).append(r['return_pct'])
    means=[sum(v)/len(v) for v in daily.values()]
    base_mean=sum(r['return_pct'] for r in base)/len(base)
    mean=sum(r['return_pct'] for r in valid)/len(valid)
    return {'stress_mean':mean-EXTRA_COST_PCT,
            'positive_days':sum(v>EXTRA_COST_PCT for v in means),
            'blocks':len({r['entry_ts']//3600 for r in valid}),
            'edge_vs_standard':mean-base_mean,'baseline_n':len(base),
            'day_mean':sum(means)/len(means)}

def robust_qualified(m):
    return (m['n']>=MIN_NEW_SAMPLES and m['days']>=MIN_NEW_DAYS and m['coins']>=MIN_NEW_COINS
            and m.get('blocks',0)>=MIN_NEW_BLOCKS and m.get('baseline_n',0)>=MIN_NEW_SAMPLES
            and finite(m.get('stress_mean')) and m['stress_mean']>0
            and finite(m.get('day_mean')) and m['day_mean']>EXTRA_COST_PCT
            and m.get('positive_days',0)>=math.ceil(.6*m['days'])
            and finite(m.get('edge_vs_standard')) and m['edge_vs_standard']>=MIN_EDGE_PCT)

class LocalGuard:
    """Rolling fresh public REST tickers, no additional requests or disk writes."""
    WINDOWS=((1,30),(3,50),(5,75),(15,150),(60,300))
    def __init__(self):
        self.samples=deque(maxlen=300)
        self.report={}
    def observe(self,ts,markets):
        if not ts or not markets or (self.samples and ts<=self.samples[-1][0]):
            return
        prices={c:r['price'] for c,r in markets.items() if finite(r.get('price')) and r['price']>0}
        if not prices:return
        gap=ts-self.samples[-1][0] if self.samples else None
        while self.samples and ts-self.samples[0][0]>4200:
            self.samples.popleft()
        self.samples.append((ts,prices))
        coverage={};ages={};moves={}
        for mins,tol in self.WINDOWS:
            eligible=[(abs(ts-t-mins*60),t,prior) for t,prior in self.samples if t<ts and abs(ts-t-mins*60)<=tol]
            choice=min(eligible,key=lambda x:x[0]) if eligible else None
            ref=choice[2] if choice else {}
            ages[str(mins)]=ts-choice[1] if choice else None
            changes={c:(p/ref[c]-1)*100 for c,p in prices.items() if c in ref}
            coverage[str(mins)]=len(changes)
            if mins==5 and changes:
                ranked=sorted(changes,key=changes.get,reverse=True)
                moves={'up':[{'coin':c,'change_pct':round(changes[c],3)} for c in ranked[:5] if changes[c]>0],
                       'down':[{'coin':c,'change_pct':round(changes[c],3)} for c in reversed(ranked[-5:]) if changes[c]<0]}
        self.report={'ts':ts,'universe':len(prices),'snapshots':len(self.samples),'previous_gap_seconds':gap,
                     'coverage':coverage,'reference_age_s':ages,**moves}
    def summary(self,now):
        if not self.report:return {'state':'warming'}
        out={**self.report,'age':max(0,now-self.report['ts'])}
        if not 0<=now-self.report['ts']<=30:
            return {**out,'state':'stale','up':[],'down':[]}
        return {**out,'state':'ready' if out['coverage'].get('5',0) else 'warming'}
