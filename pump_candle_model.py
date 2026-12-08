"""MEXC Futures closed 5m candle model. No synthetic candles or trading.
Targets: future observed candle HIGH relative to last closed candle CLOSE.
Historical universe is the currently eligible sample (survivorship limitation).
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import math
import time
import numpy as np
from pump_probability import TARGETS, LATEST, atomic, fit_logistic, raw, calibrate, calibrated

STEP = 300
DAYS = 14
LIMIT = 64
LOOKBACK = 288
VERSION = "candle-v3"
FEATURE_NAMES = ("ret5", "ret15", "ret30", "ret60", "ret240", "ret1440",
                 "volatility60", "range60", "distance_high60", "range240",
                 "rvol15", "rvol60", "log_turnover60", "volume_acceleration",
                 "close_location", "upper_wick", "green_fraction", "volume_trend")

def parse_bars(raw, end):
    out = {}
    for t,o,h,l,c,v in zip(*(raw[k] for k in ("time","open","high","low","close","amount"))):
        t=int(t); o,h,l,c,v=map(float,(o,h,l,c,v))
        if (t%STEP or t+STEP>end or not all(math.isfinite(x) for x in (o,h,l,c,v))
                or min(o,h,l,c)<=0 or l>min(o,c) or h<max(o,c) or v<0):
            continue
        out[t]=(o,h,l,c,v)
    return out

def fetch_history(symbol,end,days=DAYS):
    from mexc_fast import get_json
    result={}
    start=end-days*86400
    # Bounded chunks, below the exchange's historical kline response ceiling.
    for lo in range(start,end,1200*STEP):
        hi=min(end,lo+1200*STEP)
        raw=get_json("/api/v1/contract/kline/"+symbol,
                     {"interval":"Min5","start":lo,"end":hi})
        result.update({t:v for t,v in parse_bars(raw,end).items() if lo<=t<hi})
    return result

def vector(bars,t):
    try:
        a=np.asarray([bars[t-i*STEP] for i in range(LOOKBACK+1)],dtype=float)
    except KeyError:
        return None
    o,h,l,c,v=a.T
    if not np.isfinite(a).all() or min(c)<=0 or min(l)<=0 or min(v)<0:
        return None
    ret=lambda k: 100*(c[0]/c[k]-1)
    base=v[12:72].mean()
    if base<=0 or v[:12].sum()<=0:
        return None
    span=max(h[0]-l[0],c[0]*1e-9)
    result=[ret(1),ret(3),ret(6),ret(12),ret(48),ret(288),
            100*np.std(np.diff(np.log(c[:13]))),
            100*(max(h[:12])/min(l[:12])-1),
            100*(c[0]/max(h[:12])-1),
            100*(max(h[:48])/min(l[:48])-1),
            v[:3].mean()/base,v[:12].mean()/base,math.log1p(v[:12].sum()),
            v[:3].mean()/max(v[3:12].mean(),1e-9),
            (c[0]-l[0])/span,(h[0]-max(o[0],c[0]))/span,
            float(np.mean(c[:12]>o[:12])),v[:12].mean()/max(v[12:24].mean(),1e-9)]
    return result if all(math.isfinite(x) for x in result) else None

def outcome(bars,t,minutes,target):
    try:
        base=bars[t][3]
        future=[bars[t+i*STEP][1] for i in range(1,minutes//5+1)]
        return int(max(future)/base-1>=target/100-1e-12)
    except KeyError:
        return None

def select(markets,end,limit=LIMIT):
    # Deterministic rotation by day/hour; no selection by future outcomes.
    from pump_display import crypto_symbol
    symbols=sorted(s for s in markets if crypto_symbol(s))
    if not symbols:
        return []
    start=(end//3600*limit)%len(symbols)
    return [symbols[(start+i)%len(symbols)] for i in range(min(limit,len(symbols)))]

def build_report(histories,end,universe_size,requested,errors):
    t=end-STEP
    report={"ts":end,"model":VERSION,"label":"future_5m_high_vs_last_close",
            "coverage":0,"universe_size":universe_size,"requested":requested,
            "history_days":DAYS,"errors":errors[:30],"error_count":len(errors),
            "targets":{},"rows":[],"models":{}}
    current={}
    records=[]
    # Sample once/hour; use fixed calendar boundaries across all contracts.
    start=end-DAYS*86400
    a=start+int(DAYS*86400*.6)//3600*3600
    b=start+int(DAYS*86400*.8)//3600*3600
    for symbol,bars in histories.items():
        x=vector(bars,t)
        if x is not None:
            current[symbol]=x
        for k in range((start//3600+1)*3600-STEP,t-3600+1,3600):
            split=0 if k+STEP+3600<=a else 1 if a<=k+STEP and k+STEP+3600<=b else 2 if k+STEP>=b else -1
            if split<0:
                continue
            x=vector(bars,k)
            if x is not None:
                records.append((split,symbol,k,x))
    report["coverage"]=len(current)
    report["historical_feature_rows"]=len(records)
    report["history_contracts"]=len(histories)
    rows={s:{"coin":s,"price":histories[s][t][3],"candle_closed_utc":end} for s in current}
    for minutes,target in TARGETS:
        key=f"{minutes}m_{target}pct"
        groups=[[],[],[]]
        for split,s,k,x in records:
            y=outcome(histories[s],k,minutes,target)
            if y is not None:
                groups[split].append((x,y))
        counts=[len(g) for g in groups]
        pos=[sum(y for x,y in g) for g in groups]
        stats={"counts":counts,"positives":pos,"status":"insufficient_data"}
        report["targets"][key]=stats
        if any(n<500 or p<30 or n-p<30 for n,p in zip(counts,pos)):
            continue
        (xt,yt),(xc,yc),(xe,ye)=[(np.asarray([x for x,y in g]),np.asarray([y for x,y in g])) for g in groups]
        model=fit_logistic(xt,yt)
        cal=calibrate(raw(model,xc),yc)
        p=calibrated(model,cal,xe)
        loss=float(np.mean((p-ye)**2)); baseline=float(np.mean((yt.mean()-ye)**2))
        # Fixed top-decile threshold chosen on calibration data, not test.
        threshold=float(np.quantile(calibrated(model,cal,xc),.9))
        alarm=p>=threshold
        tp=int(np.sum(alarm & (ye==1)))
        stats.update(recall_at_calibration_top_decile=tp/max(1,int(ye.sum())),
                     precision_at_calibration_top_decile=tp/max(1,int(alarm.sum())),
                     alert_threshold=threshold,alert_count=int(alarm.sum()))
        stats.update(brier=loss,baseline_brier=baseline,test_rate=float(ye.mean()),
                     calibration_bins=[{"n":int(mask.sum()),"predicted":float(p[mask].mean()),"actual":float(ye[mask].mean())}
                         for i in range(10) if (mask:=(p>=i/10)&(p<(i+1)/10 if i<9 else p<=1)).any()])
        if not math.isfinite(loss) or loss>=baseline:
            stats["status"]="failed_validation"
            continue
        stats["status"]="validated"
        report["models"][key]={"model":[np.asarray(v).tolist() for v in model],
                               "calibration":[np.asarray(v).tolist() for v in cal]}
        if current:
            for s,pred in zip(current,calibrated(model,cal,np.asarray(list(current.values())))):
                rows[s][key]=round(float(pred)*100,2)
    report["rows"]=[r for r in rows.values() if any(k.endswith("pct") for k in r)]
    return report

def update(markets,now=None):
    end=int(time.time() if now is None else now)//STEP*STEP
    selected=select(markets,end)
    histories={}; errors=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(fetch_history,s,end):s for s in selected}
        for future in as_completed(jobs):
            s=jobs[future]
            try:
                bars=future.result()
                if bars:
                    histories[s]=bars
                else:
                    errors.append(s+": empty history")
            except Exception as exc:
                errors.append(s+": "+str(exc)[:120])
    report=build_report(histories,end,len(markets),len(selected),errors)
    atomic(LATEST,report)
    print(f"candle probability: coverage={report['coverage']} history_rows={report['historical_feature_rows']} errors={len(errors)}")
    return report

if __name__=="__main__":
    from mexc_fast import get_json
    from mexc_velocity import parse_tickers
    markets=parse_tickers(get_json("/api/v1/contract/detail"),get_json("/api/v1/contract/ticker"))
    if not markets:
        raise RuntimeError("No eligible Futures markets")
    update(markets)
