"""Research model: probability of observed future snapshot reaching target.
No trading. Missing future observations are censored. Separate time splits.
"""
import json
import math
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent / "data" / "mexc_velocity"
STORE = ROOT / "probability_history.json"
LATEST = ROOT / "probability_latest.json"
TARGETS = ((15, 3), (30, 5), (60, 10))
STEP = 300
MAX_AGE = 7 * 86400
FEATURES = ("r5", "r15", "r30", "r60", "volatility30",
            "range60", "distance_high60", "log_turnover", "turnover_change15",
            "change24", "relative15")

def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    tmp.replace(path)

def read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def features(history, t):
    # Require complete past observations; never fill missing timestamps.
    past = [history.get(t-i*STEP, {}) for i in range(13)]
    if not all(past):
        return {}
    common = set(past[0]).intersection(*(set(x) for x in past[1:]))
    out = {}
    for s in sorted(common):
        try:
            p = np.array([x[s][0] for x in past], dtype=float)
            turnover = float(past[0][s][1])
            old = float(past[3][s][1])
            ch24 = float(past[0][s][2])
            if not np.all(np.isfinite(p)) or min(p)<=0 or min(turnover,old)<=0:
                continue
            ret = lambda i: 100*(p[0]/p[i]-1)
            v = [ret(1),ret(3),ret(6),ret(12),
                 100*np.std(np.diff(np.log(p[:7]))),
                 100*(max(p)/min(p)-1),100*(p[0]/max(p)-1),
                 math.log1p(turnover),100*(turnover/old-1),ch24]
            if all(math.isfinite(z) for z in v):
                out[s] = v
        except (ValueError, TypeError, IndexError, KeyError):
            continue
    if out:
        market = float(np.median([v[1] for v in out.values()]))
        for v in out.values():
            v.append(v[1]-market)
    return out

def labels(history, t, symbol, minutes, target):
    # Label observed maximum of future 5-minute ticker snapshots, not candle highs.
    try:
        base = float(history[t][symbol][0])
        prices = [float(history[t+i*STEP][symbol][0]) for i in range(1, minutes//5+1)]
        if min([base]+prices)<=0 or not all(math.isfinite(x) for x in [base]+prices):
            return None
        return int(max(prices)/base-1 >= target/100-1e-12)
    except (KeyError, TypeError, ValueError, IndexError):
        return None

def sigmoid(x):
    return 1/(1+np.exp(-np.clip(x,-35,35)))

def fit_logistic(x, y):
    # Regularized logistic regression with natural class prevalence.
    mean = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0),1e-6)
    z = np.clip((x-mean)/scale,-8,8)
    w = np.zeros(z.shape[1])
    b = float(np.log(y.mean()/(1-y.mean())))
    for _ in range(180):
        e = sigmoid(z@w+b)-y
        w -= .08*((z.T@e)/len(y)+.01*w)
        b -= .08*e.mean()
    return mean,scale,w,b

def raw(model,x):
    mean,scale,w,b=model
    return sigmoid(np.clip((x-mean)/scale,-8,8)@w+b)

def calibrate(p,y):
    x=np.log(np.clip(p,1e-6,1-1e-6)/np.clip(1-p,1e-6,1)).reshape(-1,1)
    return fit_logistic(x,y)

def calibrated(model,cal,x):
    p=raw(model,x)
    logit=np.log(np.clip(p,1e-6,1-1e-6)/np.clip(1-p,1e-6,1))
    return raw(cal,logit.reshape(-1,1))

def train_predict(history, now):
    current=features(history,now)
    report={"ts":now,"coverage":len(current),"targets":{},"rows":[]}
    if not current:
        return report
    # Sample every hour, keep horizons nonoverlapping; all symbols at a timestamp
    # stay in the same split. Purge one hour at boundaries.
    times=[t for t in sorted(history) if t%3600==0 and t<=now-3600]
    if len(times)<72:
        return report
    a,b=times[int(len(times)*.6)],times[int(len(times)*.8)]
    data=[(t,s,v) for t in times for s,v in features(history,t).items()]
    symbols=list(current)
    current_x=np.asarray([current[s] for s in symbols])
    rows={s:{"coin":s} for s in symbols}
    for minutes,target in TARGETS:
        key=f"{minutes}m_{target}pct"
        splits=[[],[],[]]
        for t,s,v in data:
            y=labels(history,t,s,minutes,target)
            if y is None:
                continue
            idx=0 if t<a-3600 else 1 if a<=t<b-3600 else 2 if t>=b else -1
            if idx>=0:
                splits[idx].append((v,y))
        counts=[len(z) for z in splits]
        positives=[sum(y for _,y in z) for z in splits]
        stats={"counts":counts,"positives":positives,"status":"insufficient_data"}
        report["targets"][key]=stats
        if any(n<500 or k<30 or n-k<30 for n,k in zip(counts,positives)):
            continue
        (xt,yt),(xc,yc),(xe,ye)=[(np.asarray([v for v,y in z]),np.asarray([y for v,y in z])) for z in splits]
        model=fit_logistic(xt,yt)
        cal=calibrate(raw(model,xc),yc)
        p=calibrated(model,cal,xe)
        loss=float(np.mean((p-ye)**2))
        baseline=float(np.mean((yt.mean()-ye)**2))
        stats.update(brier=loss,baseline_brier=baseline,test_rate=float(ye.mean()),
                     calibration_bins=[{"n":int(mask.sum()),"predicted":float(p[mask].mean()),"actual":float(ye[mask].mean())}
                         for i in range(10) if (mask:=(p>=i/10)&(p<(i+1)/10 if i<9 else p<=1)).any()])
        # Do not publish unvalidated percentages when no improvement over base rate.
        if not math.isfinite(loss) or loss>=baseline:
            stats["status"]="failed_validation"
            continue
        stats["status"]="validated"
        for s,pred in zip(symbols,calibrated(model,cal,current_x)):
            rows[s][key]=round(float(pred)*100,2)
    report["rows"]=[v for v in rows.values() if len(v)>1]
    return report

def update(markets, now):
    # Only actually observed timestamp buckets; no synthetic filling.
    now=int(now)//STEP*STEP
    stored=read(STORE)
    hist={int(t):v for t,v in stored.items() if now-MAX_AGE<=int(t)<now}
    hist[now]=markets
    # Keep compact rolling data; GitHub limits individual file size.
    atomic(STORE,{str(t):v for t,v in hist.items()})
    # Fit once per UTC hour; other runs keep previous report visibly timestamped.
    old=read(LATEST)
    if old.get("ts",0)//3600 != now//3600:
        atomic(LATEST,train_predict(hist,now))
