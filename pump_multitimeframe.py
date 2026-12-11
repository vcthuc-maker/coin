"""V4 independent research forecasts. No orders; probabilities require historical validation."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import math
import time
import numpy as np
from pump_candle_model import STEP, vector, outcome, fetch_history, select
from pump_probability import atomic, fit_logistic, raw, calibrate, calibrated

VERSION = "candle-v4-mtf"
DAYS = 60
TRAIN_LIMIT = 48
LIVE_LIMIT = 24
TARGETS = ((60, 3), (240, 5), (720, 10), (1440, 20))
LABELS = {"60m_3pct": "+3% / 1H", "240m_5pct": "+5% / 4H",
          "720m_10pct": "+10% / 12H", "1440m_20pct": "+20% / 24H"}
LATEST = Path(__file__).resolve().parent / "data" / "mexc_velocity" / "probability_v4_latest.json"
N_FEATURES = 22
MAX_AGE = 24*3600

def features(bars, t):
    x = vector(bars, t)
    if x is None:
        return None
    closes = np.array([bars[t-i*STEP][3] for i in range(288,-1,-1)])
    def ema(n):
        e = closes[0]
        for p in closes[1:]:
            e += 2/(n+1)*(p-e)
        return e
    e5,e10,e30,e60 = [ema(n) for n in (5,10,30,60)]
    diff = np.diff(closes[-15:])
    gain, loss = np.maximum(diff,0).mean(), np.maximum(-diff,0).mean()
    rsi = 100*gain/(gain+loss) if gain+loss>0 else 50
    extra = [100*(e5/e10-1), 100*(e10/e30-1), 100*(e30/e60-1), float(rsi)]
    return x+extra if all(math.isfinite(v) for v in extra) else None

def split_for(asof, horizon, a, b, end):
    """All future label candles must lie within the same time split."""
    finish = asof+horizon
    if finish > end:
        return -1
    if asof < a and finish <= a:
        return 0
    if a <= asof < b and finish <= b:
        return 1
    if asof >= b:
        return 2
    return -1

def build_report(histories, end, universe_size, errors, days=DAYS):
    start = end-days*86400
    a = start+int(days*.6*86400)//3600*3600
    b = start+int(days*.8*86400)//3600*3600
    report = {"model": VERSION, "ts": end, "history_days": days,
              "history_contracts": len(histories), "universe_size": universe_size,
              "targets": {}, "models": {}, "errors": errors[:30], "error_count": len(errors),
              "label": "future_closed_5m_high_vs_last_close"}
    groups = {f"{m}m_{g}pct": [[],[],[]] for m,g in TARGETS}
    stamps = {key: [set(),set(),set()] for key in groups}
    # Per-target non-overlapping future windows; all symbols share calendar splits.
    for symbol, bars in histories.items():
        for asof in range((start//3600+1)*3600,end+1,3600):
            eligible = [(m,g,split_for(asof,m*60,a,b,end)) for m,g in TARGETS
                        if asof % max(3600,m*60) == 0]
            eligible = [(m,g,s) for m,g,s in eligible if s >= 0]
            if not eligible:
                continue
            x = features(bars,asof-STEP)
            if x is None:
                continue
            for m,g,s in eligible:
                y = outcome(bars,asof-STEP,m,g)
                if y is not None:
                    key = f"{m}m_{g}pct"
                    groups[key][s].append((x,y))
                    stamps[key][s].add(asof)
    for key, parts in groups.items():
        counts = [len(z) for z in parts]
        positives = [sum(y for _,y in z) for z in parts]
        periods = [len(z) for z in stamps[key]]
        stats = {"status":"insufficient_data", "counts":counts, "positives":positives,
                 "nonoverlapping_periods":periods}
        report["targets"][key] = stats
        if any(n<200 or p<30 or n-p<30 or k<8 for n,p,k in zip(counts,positives,periods)):
            continue
        (xt,yt),(xc,yc),(xe,ye) = [(np.asarray([x for x,y in z]),np.asarray([y for x,y in z])) for z in parts]
        model = fit_logistic(xt,yt)
        cal = calibrate(raw(model,xc),yc)
        p = calibrated(model,cal,xe)
        loss = float(np.mean((p-ye)**2))
        baseline = float(np.mean((yt.mean()-ye)**2))
        threshold = float(np.quantile(calibrated(model,cal,xc),.9))
        mask = p>=threshold
        alarms = int(mask.sum())
        tp = int(np.sum(mask & (ye==1)))
        precision = tp/max(1,alarms)
        rate = float(ye.mean())
        stats.update(brier=loss, baseline_brier=baseline, test_rate=rate,
                     precision=precision, recall=tp/max(1,int(ye.sum())), alert_count=alarms,
                     alert_threshold=threshold, false_alert_count=alarms-tp,
                     calibration_bins=[{"n":int(z.sum()),"predicted":float(p[z].mean()),"actual":float(ye[z].mean())}
                         for i in range(10) if (z:=(p>=i/10)&(p<(i+1)/10 if i<9 else p<=1)).any()])
        # Conservative internal holdout gate; not a guarantee of future accuracy.
        if not math.isfinite(loss) or loss>=baseline or alarms<30 or precision<=rate:
            stats["status"]="failed_validation"
            continue
        stats["status"]="validated"
        report["models"][key] = {"model":[np.asarray(v).tolist() for v in model],
                                 "calibration":[np.asarray(v).tolist() for v in cal]}
    return report

def technical(x):
    """Explainable provisional score, never a calibrated probability."""
    r5,r15,r30,r60,r240,r24,vol,range60,dist,range240,rv15,rv60,_,accel,loc,wick,green,trend,e5,e10,e30,rsi=x
    score=0
    reasons=[]
    if rv15>=2 or rv60>=2:
        score+=25; reasons.append("RVOL 15M/60M tăng")
    elif max(rv15,rv60)>=1.3:
        score+=12
    if range60<=3 and range240<=8:
        score+=20; reasons.append("Nền giá hẹp")
    elif range60<=5:
        score+=10
    if e5>0 and e10>0 and e30>=0:
        score+=15; reasons.append("EMA xếp tăng")
    elif e5>0 and e10>0:
        score+=8
    if 0<=r15<=3 and 0<=r60<=5:
        score+=15; reasons.append("Động lượng tăng vừa")
    elif 0<=r15<=5 and r60>0:
        score+=7
    if -1.5<=dist<=0 and loc>=.55:
        score+=15; reasons.append("Áp sát đỉnh 1H")
    if 48<=rsi<=68:
        score+=10; reasons.append("RSI chưa quá nóng")
    risks=[]
    if r24>=25 or r240>=10:
        risks.append("Đã tăng nóng"); score-=20
    if rsi>=80:
        risks.append("RSI cao"); score-=10
    if r5<-.8 or r15<-1.5:
        risks.append("Giá suy yếu"); score-=20
    if wick>=.55 and rv15>=2:
        risks.append("Râu trên lớn / rủi ro xả"); score-=15
    return max(0,min(100,score)), "; ".join(reasons) or "Chưa có đồng thuận kỹ thuật", "; ".join(risks) or "Chưa thấy theo bộ quy tắc"

def candidates(pairs,end,limit=LIVE_LIMIT):
    from pump_display import crypto_symbol
    pool=list(dict.fromkeys(s for s in pairs if crypto_symbol(s)))
    fixed=pool[:min(8,limit)]
    rest=pool[len(fixed):]
    n=min(max(0,limit-len(fixed)),len(rest))
    if n:
        start=(end//STEP*n)%len(rest)
        fixed.extend(rest[(start+i)%len(rest)] for i in range(n))
    return fixed

def live_scan(report,end,pairs,fetch=fetch_history,clock=time.time):
    result={"ts":end,"requested":len(pairs),"rows":[],"errors":[]}
    models={}
    if report.get("model")==VERSION and 0<=end-int(report.get("ts",0))<=MAX_AGE:
        for key,params in report.get("models",{}).items():
            if key not in LABELS or report.get("targets",{}).get(key,{}).get("status")!="validated":
                continue
            try:
                m,c=([np.asarray(v,dtype=float) for v in params[k]] for k in ("model","calibration"))
                if [v.shape for v in m]!=[(N_FEATURES,),(N_FEATURES,),(N_FEATURES,),()] or [v.shape for v in c]!=[(1,),(1,),(1,),()]:
                    continue
                if not all(np.isfinite(v).all() for v in m+c) or min(m[1])<=0 or min(c[1])<=0:
                    continue
                models[key]=(m,c)
            except (TypeError,ValueError,KeyError):
                continue
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs={pool.submit(fetch,s,end,2):s for s in pairs}
        for job in as_completed(jobs):
            s=jobs[job]
            try:
                bars=job.result()
                x=features(bars,end-STEP)
                if x is None:
                    raise ValueError("Thiếu nến 5M liên tục trong 24H")
                score,reason,risk=technical(x)
                row={"Coin":s.removesuffix("_USDT"),"Điểm kỹ thuật":score,"Nhận định":reason,"Rủi ro":risk,
                     "Giá đóng nến":bars[end-STEP][3],"RVOL 15M":round(x[10],2),"RVOL 60M":round(x[11],2),
                     "1H %":round(x[3],2),"4H %":round(x[4],2),"24H %":round(x[5],2),"RSI 5M":round(x[21],1),
                     "Nền 1H %":round(x[7],2),"EMA 5/10 %":round(x[18],3),"Đóng nến":end}
                for key,(m,c) in models.items():
                    p=float(calibrated(m,c,np.asarray([x]))[0])
                    if math.isfinite(p) and 0<=p<=1:
                        row[LABELS[key]]=round(100*p,2)
                result["rows"].append(row)
            except Exception as exc:
                result["errors"].append(s+": "+str(exc)[:120])
    if not 0<=clock()-end<STEP:
        result["rows"]=[]
        result["status"]="stale"
    else:
        result["status"]="ready" if result["rows"] else "no_live_data"
    return result

def train(now=None):
    from mexc_fast import get_json
    from mexc_velocity import parse_tickers
    end=int(time.time() if now is None else now)//STEP*STEP
    markets=parse_tickers(get_json("/api/v1/contract/detail"),get_json("/api/v1/contract/ticker"))
    if not markets:
        raise RuntimeError("No eligible futures markets")
    symbols=select(markets,end,limit=TRAIN_LIMIT)
    histories={}; errors=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(fetch_history,s,end,DAYS):s for s in symbols}
        for job in as_completed(jobs):
            s=jobs[job]
            try:
                bars=job.result()
                if bars:
                    histories[s]=bars
                else:
                    errors.append(s+": empty history")
            except Exception as exc:
                errors.append(s+": "+str(exc)[:120])
    report=build_report(histories,end,len(markets),errors)
    atomic(LATEST,report)
    print("V4 trained:",len(histories),"contracts", {k:v["status"] for k,v in report["targets"].items()})
    return report

if __name__=="__main__":
    train()
