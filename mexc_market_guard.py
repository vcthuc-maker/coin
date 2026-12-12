"""Ticker-only all-eligible Futures guard. No forecast or inferred traded volume."""
from datetime import datetime, timezone
from pathlib import Path
import time
import math
import argparse
import json

ROOT=Path(__file__).resolve().parent/"data"/"mexc_guard"
LATEST=ROOT/"latest.json"
HISTORY=ROOT/"history.json"
WINDOWS=((1,30,.5),(3,60,1),(5,90,2),(15,180,4),(60,420,8))
HISTORY_SECONDS=4200
EVENT_SECONDS=86400

def compact(markets):
    return {c:{k:r.get(k) for k in ("price","change24_pct","turnover24_usdt","high24","low24")}
            for c,r in markets.items()}

def reference(samples,coin,now,minutes,tolerance):
    choices=[]
    for s in samples:
        age=now-int(s["ts"])
        r=s.get("markets",{}).get("FUTURES",{}).get(coin)
        if age>0 and abs(age-minutes*60)<=tolerance and r and r.get("price",0)>0:
            choices.append((abs(age-minutes*60),age,r))
    return min(choices,key=lambda x:x[0])[1:] if choices else (None,None)

def positive(value):
    return isinstance(value,(int,float)) and math.isfinite(value) and value>0

def downside(row, market, observed, hits, falls):
    """Independent downside flags; 24h high has unknown timestamp."""
    price=row["price"]
    peak=max([price]+observed)
    high=market.get("high24")
    high=high if positive(high) and high>=price else None
    dd_recent=100*(1-price/peak) if len(observed) else None
    dd24=100*(1-price/high) if high else None
    # Positive 24h change or observed intraday rally identifies a post-pump context.
    pump=row["change24_pct"]>=5 or any(m>=5 for m,_ in hits)
    drawdowns=[v for v in (dd_recent,dd24) if v is not None]
    dd=max(drawdowns,default=0)
    short_falls=[(m,v) for m,v in falls if m<=5]
    short_up=[(m,v) for m,v in hits if m<=5]
    row.update(high24=high, peak_observed=peak if observed else None,
               drawdown24_pct=round(dd24,3) if dd24 is not None else None,
               drawdown_recent_pct=round(dd_recent,3) if dd_recent is not None else None,
               down_status=None, down_reason=None, down_severity=0,
               up_status=None, up_reason=None)
    if hits:
        row["up_status"]="TĂNG TỐC (TICKER)"
        row["up_reason"]="; ".join(f"{m}M: +{v:.2f}%" for m,v in hits)
    if pump and dd>=2-1e-9:
        severity=3 if dd>=5-1e-9 else 2 if dd>=3-1e-9 else 1
        row["down_status"]={1:"PUMP SUY YẾU",2:"ĐIỀU CHỈNH SAU PUMP",3:"GIẢM MẠNH TỪ ĐỈNH"}[severity]
        row["down_severity"]=severity
        row["down_reason"]="; ".join(x for x in (
            f"Cách đỉnh ticker 24H: -{dd24:.2f}% (không rõ giờ đỉnh)" if dd24 is not None else "",
            f"Cách đỉnh quan sát ~70 phút: -{dd_recent:.2f}%" if dd_recent is not None else "",
            "; ".join(f"{m}M: {v:.2f}%" for m,v in falls)) if x)
    elif falls:
        row["down_status"]="GIẢM GIÁ (TICKER)"
        row["down_severity"]=2
        row["down_reason"]="; ".join(f"{m}M: {v:.2f}%" for m,v in falls)
    elif row["change24_pct"]<=-10:
        row["down_status"]="GIẢM MẠNH 24H"
        row["down_severity"]=1
        row["down_reason"]="Ticker 24H; chưa xác nhận nhịp giảm hiện tại"
    if short_up and row["down_status"] and not short_falls:
        row["up_status"]="NHỊP HỒI — VẪN DƯỚI ĐỈNH" if pump and dd>=2 else "TĂNG NGẮN HẠN / TÍN HIỆU TRÁI CHIỀU"
    return short_falls

def detect(markets,samples,now):
    """No turnover floor, no candle or ML gate. All flags are observations."""
    rows=[]
    for c,r in markets.items():
        price=r["price"]; ch=r["change24_pct"]; turnover=r["turnover24_usdt"]
        if not all(math.isfinite(v) for v in (price,ch,turnover)) or price<=0 or turnover<0:
            continue
        row={"coin":c,"price":price,"change24_pct":round(ch,2),
             "turnover24_usdt":round(turnover,2),"ts":now}
        hits=[]; falls=[]; proxies=[]
        for minutes,tol,threshold in WINDOWS:
            age,old=reference(samples,c,now,minutes,tol)
            key=f"r{minutes}m"
            ret=100*(price/old["price"]-1) if old else None
            row[key]=round(ret,3) if ret is not None else None
            row[f"age{minutes}m"]=age
            if ret is not None:
                if ret>=threshold: hits.append((minutes,ret))
                if ret<=-threshold: falls.append((minutes,ret))
            if old and minutes in (1,3,5) and old.get("turnover24_usdt",0)>0:
                base=old["turnover24_usdt"]
                delta=turnover-base
                if delta>=500 and delta/base*100>=.5:
                    proxies.append((minutes,delta))
        row["turnover_delta_proxy"]=round(max((x[1] for x in proxies),default=0),2) if proxies else None
        observed=[p["price"] for s in samples if 0<now-int(s["ts"])<=HISTORY_SECONDS
                  for p in [s.get("markets",{}).get("FUTURES",{}).get(c,{})]
                  if positive(p.get("price"))]
        short_falls=downside(row,r,observed,hits,falls)
        # Downside is never masked by a longer-horizon gain.
        if row["down_status"] and (short_falls or row["down_severity"]>=2 or not hits):
            row["status"]=row["down_status"]
            row["priority"]=2
            row["reason"]=row["down_reason"]
        elif hits:
            row["status"]="TĂNG TỐC MỚI (TICKER)"
            row["priority"]=0
            row["reason"]="; ".join(f"{m}M: +{v:.2f}%" for m,v in hits)
        elif proxies and ch<25:
            row["status"]="GTGD TĂNG — CHỜ NẾN"
            row["priority"]=1
            row["reason"]="Chênh lệch GTGD 24H dương; chưa xác nhận volume nến"
        elif ch>=5:
            row["status"]="ĐÃ TĂNG MẠNH" if ch>=25 else "ĐANG TĂNG 24H"
            row["priority"]=3
            row["reason"]="Ticker 24H; thời điểm bắt đầu tăng chưa xác định"
        elif ch<=-10:
            row["status"]="GIẢM MẠNH 24H"
            row["priority"]=4
            row["reason"]="Ticker 24H"
        else:
            continue
        row["risk"]="Thanh khoản 24H thấp" if turnover<100000 else "Đã tăng nóng" if ch>=25 else ""
        rows.append(row)
    return sorted(rows,key=lambda r:(r["priority"],-max((abs(r.get(f"r{m}m") or 0) for m,_,_ in WINDOWS),default=0) if r["priority"] in (0,2) else -abs(r["change24_pct"]),r["coin"]))

def candle_priority(rows,limit=8):
    # Give early/proxy signals room, and always reserve a slot for large 24h gainers.
    selected=[]
    def add(items,n):
        for r in items:
            if r["coin"] not in selected and n>0 and len(selected)<limit:
                selected.append(r["coin"]);n-=1
    if limit<=0:
        return []
    downside_rows=sorted((r for r in rows if r.get("down_status")),
                         key=lambda r:(-r.get("down_severity",0),-max(r.get("drawdown24_pct") or 0,r.get("drawdown_recent_pct") or 0),r["coin"]))
    add(downside_rows,min(2,max(0,limit//3)))
    early=[r for r in rows if r["priority"]==0 and r["change24_pct"]<25]
    add(early,3)
    add([r for r in rows if r["priority"]==1],2)
    add(sorted((r for r in rows if r["change24_pct"]>=25),key=lambda r:-r["change24_pct"]),2)
    add([r for r in rows if r["priority"]==0],limit)
    add(rows,limit)
    return selected

def remember(previous,rows,now):
    """Keep first/last observed times for active alerts and a 24h history."""
    out={c:r for c,r in previous.items() if 0<=now-r["ts"]<=EVENT_SECONDS}
    for r in rows:
        c=r["coin"];old=out.get(c,{})
        if old.get("ts",0)>r["ts"]:
            continue
        first=old.get("first_ts",r["ts"]) if old.get("status")==r["status"] else r["ts"]
        out[c]={**r,"first_ts":first}
    return out

def snapshot(markets,now):
    return {"ts":now,"markets":{"FUTURES":compact(markets)}}

def prune(samples,now):
    unique={int(s["ts"]):s for s in samples if 0<=now-int(s["ts"])<=HISTORY_SECONDS}
    return sorted(unique.values(),key=lambda s:s["ts"])[-300:]

def load(path,default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError,ValueError):
        return default

def once():
    from mexc_top_gainers import _futures_markets,_write
    markets=_futures_markets(min_turnover=0)
    if not markets:
        raise RuntimeError("No eligible futures ticker")
    now=int(time.time())
    prior=load(HISTORY,{}).get("snapshots",[])
    legacy=load(ROOT.parent/"mexc_top_gainers"/"history.json",{}).get("snapshots",[])
    samples=prune(legacy+prior,now)
    rows=detect(markets,samples,now)
    events=remember(load(LATEST,{}).get("events",{}),rows,now)
    payload={"ts":now,"collected_at_utc":datetime.fromtimestamp(now,timezone.utc).isoformat(),
             "universe":len(markets),"rows":rows,"events":events,
             "snapshot":snapshot(markets,now),"previous_gap_seconds":now-samples[-1]["ts"] if samples else None}
    # Keep one compact historical ticker set plus persistent latest alerts.
    _write(HISTORY,{"snapshots":prune(samples+[payload["snapshot"]],now)})
    _write(LATEST,payload)
    print(f"Guard: {len(markets)} tickers, {len(rows)} flags")
    return payload

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--loop",action="store_true")
    parser.add_argument("--interval",type=int,default=20)
    args=parser.parse_args()
    if not args.loop:
        once();return
    if args.interval<20:
        parser.error("interval must be at least 20 seconds")
    while True:
        start=time.monotonic()
        try:
            once()
        except Exception as e:
            print("Guard error:",type(e).__name__,str(e)[:150],flush=True)
        time.sleep(max(0,args.interval-(time.monotonic()-start)))

if __name__=="__main__":
    main()
