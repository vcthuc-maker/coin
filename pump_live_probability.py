"""Live inference only. Never train on Streamlit or reuse old prices."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import numpy as np
from pump_candle_model import STEP, VERSION, fetch_history, vector
from pump_probability import calibrated

LIMIT=80
MODEL_MAX_AGE=24*3600

def live_predict(report,end,fetch=fetch_history,clock=time.time,candidates=None):
    result={"ts":end,"rows":[],"coverage":0,"requested":0,"errors":[]}
    age=end-int(report.get("ts",0))
    if report.get("model")!=VERSION or not 0<=age<=MODEL_MAX_AGE:
        result["status"]="model_unavailable"
        return result
    models={}
    for key,params in report.get("models",{}).items():
        if report.get("targets",{}).get(key,{}).get("status")!="validated":
            continue
        try:
            m,c=([np.asarray(x,dtype=float) for x in params[name]] for name in ("model","calibration"))
            if [x.shape for x in m]!=[(18,),(18,),(18,),()] or [x.shape for x in c]!=[(1,),(1,),(1,),()]:
                continue
            if not all(np.isfinite(x).all() for x in m+c) or min(m[1])<=0 or min(c[1])<=0:
                continue
            models[key]=(m,c)
        except (KeyError,TypeError,ValueError):
            continue
    if not models:
        result["status"]="no_validated_targets"
        return result
    # Rotate within the validated training cohort; no old prices used as input.
    from pump_display import crypto_symbol
    symbols=sorted({r["coin"] for r in report.get("rows",[]) if r.get("coin") and crypto_symbol(r["coin"])})
    if not symbols and candidates is None:
        result["status"]="no_symbols"
        return result
    # Explicit focus candidates may be outside training cohort. Keep the old
    # validated cohort as default for callers without a focus list.
    if candidates is not None:
        symbols=list(dict.fromkeys(s for s in candidates if crypto_symbol(s)))[:LIMIT]
    else:
        start=(end//STEP*LIMIT)%len(symbols)
        symbols=[symbols[(start+i)%len(symbols)] for i in range(min(LIMIT,len(symbols)))]
    result["requested"]=len(symbols)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs={pool.submit(fetch,s,end,2):s for s in symbols}
        for job in as_completed(jobs):
            s=jobs[job]
            try:
                bars=job.result()
                x=vector(bars,end-STEP)
                if x is None:
                    raise ValueError("missing complete latest candle window")
                row={"coin":s,"price":bars[end-STEP][3],"candle_closed_utc":end,"rvol5":round(bars[end-STEP][4]/(sum(bars[end-i*STEP][4] for i in range(13,73))/60),2)}
                for key,(m,c) in models.items():
                    p=float(calibrated(m,c,np.asarray([x]))[0])
                    if np.isfinite(p) and 0<=p<=1:
                        row[key]=round(p*100,2)
                if any(k in row for k in models):
                    result["rows"].append(row)
            except Exception as exc:
                result["errors"].append(s+": "+str(exc)[:120])
    result["coverage"]=len(result["rows"])
    if not 0<=clock()-end<STEP:
        result["rows"]=[]
        result["status"]="stale"
    else:
        result["status"]="ready" if result["rows"] else "no_live_data"
    return result
