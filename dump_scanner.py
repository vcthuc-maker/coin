"""Independent closed-1H OHLCV downside screen (not a probability or order)."""
import math
import pandas as pd

def assess_dump(candles, now_ms=None):
    columns=['t','open','high','low','close','turnover']
    if len(candles)<75 or not set(columns)<=set(candles):return None
    d=candles[columns].tail(75).apply(pd.to_numeric,errors='coerce')
    if d.isna().any().any() or not all(math.isfinite(v) for v in d.to_numpy().flat):return None
    if (d[['open','high','low','close']]<=0).any().any() or (d.turnover<0).any():return None
    if (d.high<d[['open','low','close']].max(axis=1)).any() or (d.low>d[['open','high','close']].min(axis=1)).any():return None
    if not d.t.diff().iloc[1:].eq(3600000).all():return None
    if now_ms is not None and not 0<=now_ms-(d.t.iloc[-1]+3600000)<7200000:return None
    p=d.close; c=float(p.iloc[-1]); o=float(d.open.iloc[-1]); high=d.high; low=d.low
    r1=(c/p.iloc[-2]-1)*100; r4=(c/p.iloc[-5]-1)*100; r24=(c/p.iloc[-25]-1)*100
    baseline=d.turnover.iloc[-49:-1].mean()
    if baseline<=0:return None
    rvol=float(d.turnover.iloc[-1]/baseline)
    support=float(low.iloc[-25:-1].min()); gap=(c/support-1)*100
    ema20=p.ewm(span=20,adjust=False).mean();ema50=p.ewm(span=50,adjust=False).mean()
    bearish=c<ema20.iloc[-1]<ema50.iloc[-1] and ema20.iloc[-1]<ema20.iloc[-5]
    weak=c<ema20.iloc[-1] and ema20.iloc[-1]<ema20.iloc[-5]
    # Volume on declining candles is a proxy, not actual sell-side trade flow.
    red_share=float(d.turnover.iloc[-4:][d.close.iloc[-4:]<d.open.iloc[-4:]].sum()/max(d.turnover.iloc[-4:].sum(),1e-9))
    breakdown=gap<=-.2 and c<o and r4<0
    distribution=0<=gap<=2 and weak and r4<0 and red_share>=.60
    panic=r1<=-5 or r4<=-10 or (r24<=-20 and r4<=-4)
    points=sum(w for hit,w in [(red_share>=.60 and rvol>=1.3,25),(breakdown or distribution,25),(bearish,20),(r4<=-.5 and r24<0,15),(c<o and rvol>=1.8,15)] if hit)
    label='PANIC SELL' if panic else 'BREAKDOWN' if breakdown and points>=50 else 'PRE-DUMP' if distribution and points>=50 else 'CHƯA XÁC NHẬN'
    return {'Dump Score /100':points,'Dump trạng thái':label,'Dump 1H %':round(r1,3),'Dump 4H %':round(r4,3),'Dump 24H %':round(r24,3),'Dump hỗ trợ':support,'Dump cách hỗ trợ %':round(gap,3),'Dump RVOL':round(rvol,2),'Dump nến giảm GTGD %':round(red_share*100,1)}

def select_universe(rows, top):
    """Keep previous liquid sample; append a bounded extra bearish sample.
    Input rows: (coin, symbol, price, turnover, change24_pct)."""
    liquid=sorted(rows,key=lambda r:r[3],reverse=True)[:top]
    used={r[1] for r in liquid}
    losers=sorted((r for r in rows if r[1] not in used and math.isfinite(r[4]) and r[4]<0),key=lambda r:(r[4],-r[3]))
    return liquid+losers[:max(1,top//2)]

def aggregate_dump(frame):
    if frame.empty or 'Dump trạng thái' not in frame:return pd.DataFrame()
    rows=[]
    for coin,g in frame.groupby('coin',sort=False):
        valid=g.dropna(subset=['Dump Score /100'])
        if valid.empty:continue
        kinds=set(valid['Dump trạng thái'])
        alerts=valid[valid['Dump trạng thái']!='CHƯA XÁC NHẬN']
        if alerts.empty:continue
        danger='PANIC SELL' in kinds
        agreeing=alerts['sàn'].nunique()
        observed=g['sàn'].nunique()
        label='PANIC SELL' if danger else 'BREAKDOWN' if 'BREAKDOWN' in kinds else 'PRE-DUMP'
        consensus='Một sàn / chưa xác nhận' if agreeing==1 else 'Có bất đồng / thiếu dữ liệu' if agreeing!=observed or len(kinds)>1 else 'Cùng nhóm trên nhiều sàn'
        rows.append({'Coin':coin,'Trạng thái':label,'Dump Score /100':int(alerts['Dump Score /100'].max()),'Sàn cảnh báo':agreeing,'Sàn đã quét':observed,'Đồng thuận':consensus,'4H trung vị %':round(float(valid['Dump 4H %'].median()),3),'24H trung vị %':round(float(valid['Dump 24H %'].median()),3),'Chi tiết':' | '.join(f"{r['sàn']}: {r['Dump trạng thái']}" for _,r in g.iterrows())})
    if not rows:return pd.DataFrame()
    return pd.DataFrame(rows).sort_values(['Dump Score /100','Sàn cảnh báo'],ascending=False).reset_index(drop=True)
