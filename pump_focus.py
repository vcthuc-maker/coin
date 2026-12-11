"""Two-stage Futures discovery. Rolling 24h turnover delta is a proxy, not traded volume."""
import math
from pump_display import crypto_symbol

LIMIT=80
HOLD=900

def choose(markets, snapshots, now, previous=None, limit=LIMIT):
    previous=previous or {}
    eligible={c:r for c,r in markets.items() if crypto_symbol(r.get("pair",c))}
    # Use the closest observation to 5 minutes, with bounded tolerance.
    recent=[s for s in snapshots if 180<=now-int(s.get("ts",0))<=420]
    ref=min(recent,key=lambda s:abs(now-s["ts"]-300)) if recent else {}
    older=ref.get("markets",{}).get("FUTURES",{})
    elapsed=now-ref.get("ts",now)
    ranked=[]
    for c,r in eligible.items():
        old=older.get(c,{})
        turnover=float(r.get("turnover24_usdt",0))
        price=float(r.get("price",0))
        if not math.isfinite(turnover) or turnover<=0 or price<=0:
            continue
        activity=None; ret=None
        if elapsed>0 and old.get("turnover24_usdt",0)>0:
            # Rolling-window delta subtracts expiring volume: lower-bound proxy only.
            activity=max(0.,(turnover-old["turnover24_usdt"])/max(old["turnover24_usdt"],1)*86400/elapsed)
        if old.get("price",0)>0:
            ret=100*(price/old["price"]-1)
        active=activity is not None and activity>=1.5
        score=(min(activity or 0,30)*2+min(max(ret or 0,0),5)*2+
               min(math.log10(max(turnover,1)),8)*.1)
        ranked.append((c,score,active,activity,ret,turnover))
    ranked.sort(key=lambda x:(-x[1],x[0]))
    by={x[0]:x for x in ranked}
    # Keep confirmed candidates for two or more closed bars; never pin the entire pool.
    held=[c for c,t in previous.items() if c in by and 0<=now-t<=HOLD]
    held.sort(key=lambda c:-by[c][1])
    chosen=held[:limit//4]
    # Reserve 15% for exploration, preventing cold start and selection blind spots.
    core=limit-int(limit*.15)
    # Reserve part of the core for liquid contracts even on cold start.
    liquid=sorted((x for x in ranked if x[5]>=5_000_000),key=lambda x:(-x[5],x[0]))
    for c,*_ in liquid[:limit//8]:
        if c not in chosen and len(chosen)<core:
            chosen.append(c)
    for c,*_ in ranked:
        if len(chosen)>=core: break
        if c not in chosen: chosen.append(c)
    pool=sorted(c for c in by if c not in chosen)
    if pool:
        start=(now//300*max(1,limit-core))%len(pool)
        chosen.extend(pool[(start+i)%len(pool)] for i in range(min(limit-len(chosen),len(pool))))
    evidence={c:{"activity_proxy":by[c][3],"return5_observed":by[c][4],
                 "discovery":"volume proxy" if by[c][2] else "retained / momentum / exploration"} for c in chosen}
    return chosen,evidence

def ema(values,n):
    a=2/(n+1); v=values[0]
    for x in values[1:]: v=a*x+(1-a)*v
    return v

def pattern(closes, highs, lows, volumes):
    """Closed 1m bars, chronological. EMA periods refer to 1m, not 15m."""
    if len(closes)<65: return {}
    e=[ema(closes,n) for n in (5,10,30,60)]
    prev=[ema(closes[:-5],n) for n in (5,10,30,60)]
    spread=(max(e)/min(e)-1)*100
    prior=(max(prev)/min(prev)-1)*100
    base=sum(volumes[-65:-5])/12
    rv=sum(volumes[-5:])/base if base>0 else 0
    ret=100*(closes[-1]/closes[-6]-1)
    # Separate research observations from confirmed technical state.
    compression=prior<=1.0 and e[0]>=e[1]>=e[2] and spread>=prior
    volume_break=rv>=1.8 and ret>=-.15 and ret<=1.5
    return {"ema_spread_pct":round(spread,3),"ema_prior_spread_pct":round(prior,3),
            "ema_expanding":compression,"volume_early":volume_break}
