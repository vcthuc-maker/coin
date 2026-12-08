"""Presentation helpers; no new trading thresholds or probability estimates."""
import math

def crypto_symbol(symbol):
    from mexc_fast import EXCLUDE
    base=str(symbol).upper().removesuffix("_USDT")
    return bool(base) and base not in EXCLUDE and not base.endswith(("STOCK","ETF","INDEX"))

def probability_rows(rows, targets, radar, now):
    # Exact Futures pair only; missing radar data is not a negative signal.
    by_pair={str(x["Coin"]).upper()+"_USDT":x for x in radar
             if x.get("Sàn")=="FUTURES"}
    out=[]
    for row in rows:
        symbol=row.get("coin","")
        if not crypto_symbol(symbol):
            continue
        stamp=row.get("candle_closed_utc",0)
        if not 0<=now-stamp<300:
            continue
        tech=by_pair.get(symbol,{})
        item={"Coin":symbol.removesuffix("_USDT"),"Giá đóng nến":row.get("price"),
              "RVOL 5M (AI)":row.get("rvol5"),"Radar kỹ thuật":tech.get("Trạng thái","Chưa quét chi tiết"),
              "RVOL 5M (Radar)":tech.get("RVOL"),"Đóng nến":stamp}
        for key,label in (("15m_3pct","+3% / 15p"),("30m_5pct","+5% / 30p"),("60m_10pct","+10% / 60p")):
            stats=targets.get(key,{})
            p=row.get(key)
            if stats.get("status")!="validated" or p is None or not math.isfinite(p) or not 0<=p<=100:
                continue
            item[label]=p
            rate=stats.get("test_rate")
            if isinstance(rate,(int,float)) and 0<rate<=1:
                item["So với nền "+label]=p/(100*rate)
        out.append(item)
    return sorted(out,key=lambda x:(-x.get("+3% / 15p",-1),-x.get("+5% / 30p",-1),-x.get("+10% / 60p",-1),x["Coin"]))
