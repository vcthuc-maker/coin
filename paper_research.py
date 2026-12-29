"""Separate V11 OHLCV-only research. Never reads/writes the paper ledger.
Not a replay of V10 order-flow, OI, spreads or executable fills.
"""
from __future__ import annotations
import argparse, csv, json, math, os, re, time
from pathlib import Path
from collections import defaultdict

STEP = 300
LOOKBACK = 24
HORIZON = 12
COST_PCT = .50  # scenario, not observed costs
TARGET_PCT = 2.2
STOP_PCT = 1.5
ROOT = Path(__file__).resolve().parent
REPORT = ROOT / 'data' / 'paper_research' / 'latest.json'
DEFAULT_COINS = 'BTC,ETH,SOL,XRP,DOGE,ADA,LINK,AVAX'
PROFILES = ('baseline', 'momentum', 'breakout', 'compression_breakout')
DISCLAIMER = ('OHLCV-only proxy, 5m bars; not V10. No historical CVD/OI/bid-ask/funding; '
              'fixed 0.50% total cost assumption; next-open model, stop-first on ambiguous bars. '
              'Current contract availability creates survivorship bias. Never counts toward live gate.')

def valid_bar(t,o,h,l,c,v):
    try:
        t=int(t);o,h,l,c,v=map(float,(o,h,l,c,v))
    except (TypeError,ValueError,OverflowError):
        return None
    if t%STEP or not all(map(math.isfinite,(o,h,l,c,v))) or min(o,h,l,c)<=0 or v<0 or l>min(o,c) or h<max(o,c):
        return None
    return t,(o,h,l,c,v)

def parse(raw, end):
    rows={}
    for values in zip(*(raw[k] for k in ('time','open','high','low','close','amount'))):
        val=valid_bar(*values)
        if val and val[0]+STEP<=end:
            rows[val[0]]=val[1]
    return rows

def fetch(client, symbol, start, end):
    bars={}
    # Small chunks with the existing shared REST pacing and backoff.
    for lo in range(start,end,900*STEP):
        hi=min(end,lo+900*STEP)
        data=client.get('/api/v1/contract/kline/'+symbol,{'interval':'Min5','start':lo,'end':hi})
        bars.update({t:b for t,b in parse(data,end).items() if lo<=t<hi})
    return bars

def profiles(past, side):
    """Only completed observations preceding the entry timestamp."""
    close=past[-1][3];old=past[-4][3];sign=1 if side=='LONG' else -1
    ret=sign*(close/old-1)*100
    prev=past[:-3];base=sum(b[4] for b in prev)/len(prev)
    activity=sum(b[4] for b in past[-3:])/3/base if base>0 else 0
    high=max(b[1] for b in prev);low=min(b[2] for b in prev)
    broke=close>high if side=='LONG' else close<low
    result=['baseline']
    if ret>=.6 and activity>=1.3:result.append('momentum')
    if broke and ret>=.3 and activity>=1.3:result.append('breakout')
    if broke and (high/low-1)*100<=4 and ret>=.3 and activity>=1.5:
        result.append('compression_breakout')
    return result

def outcome(future,side,cost=COST_PCT):
    sign=1 if side=='LONG' else -1
    entry=future[0][0];target=entry*(1+sign*TARGET_PCT/100);stop=entry*(1-sign*STOP_PCT/100)
    exit_price=future[-1][3];reason='timeout'
    mfe=0.;mae=0.
    for o,h,l,c,_ in future:
        adverse=l if side=='LONG' else h
        favorable=h if side=='LONG' else l
        # Gap through a stop exits at adverse opening price, not the stop.
        stop_hit=sign*(adverse-stop)<=0
        target_hit=sign*(favorable-target)>=0
        if stop_hit:
            exit_price=min(o,stop) if side=='LONG' else max(o,stop)
            reason='stop';mae=max(mae,-sign*(exit_price/entry-1)*100);break
        if target_hit:
            exit_price=target;reason='target'
            mfe=max(mfe,TARGET_PCT);break
        mfe=max(mfe,sign*(favorable/entry-1)*100)
        mae=max(mae,-sign*(adverse/entry-1)*100)
    net=sign*(exit_price/entry-1)*100-cost
    return net,reason,mfe,mae

def summary(rows):
    n=len(rows);wins=sum(r[0]>0 for r in rows);losses=sum(r[0]<0 for r in rows)
    profit=sum(max(0,r[0]) for r in rows);loss=sum(max(0,-r[0]) for r in rows)
    return {'samples':n,'wins':wins,'losses':losses,'flat':n-wins-losses,
            'win_pct':round(100*wins/n,2) if n else None,
            'mean_net_pct':round((profit-loss)/n,4) if n else None,
            'profit_factor':round(profit/loss,4) if loss else None,
            'target':sum(r[1]=='target' for r in rows),'stop':sum(r[1]=='stop' for r in rows),
            'timeout':sum(r[1]=='timeout' for r in rows),
            'mean_observed_mfe_pct':round(sum(r[2] for r in rows)/n,4) if n else None,
            'mean_observed_mae_pct':round(sum(r[3] for r in rows)/n,4) if n else None}

def evaluate(histories,start,end,cost=COST_PCT):
    """Fixed, non-overlapping hourly entry windows per coin; 70/30 time split."""
    split=start+int((end-start)*.7//3600)*3600
    scores=defaultdict(list);coverage={}
    for coin,bars in sorted(histories.items()):
        complete=missing=0
        for t in range(start+LOOKBACK*STEP,end-HORIZON*STEP+1,HORIZON*STEP):
            if t<split<t+HORIZON*STEP:continue
            try:
                past=[bars[x] for x in range(t-LOOKBACK*STEP,t,STEP)]
                future=[bars[x] for x in range(t,t+HORIZON*STEP,STEP)]
            except KeyError:
                missing+=1;continue
            complete+=1
            group='train' if t+HORIZON*STEP<=split else 'holdout'
            for side in ('LONG','SHORT'):
                result=outcome(future,side,cost)
                for profile in profiles(past,side):
                    scores[group,side,profile].append(result)
        coverage[coin]={'complete_windows':complete,'missing_windows':missing,'bars':len(bars)}
    rows=[{'period':period,'side':side,'profile':profile,**summary(scores[period,side,profile])}
          for period in ('train','holdout') for side in ('LONG','SHORT') for profile in PROFILES]
    return {'schema':1,'kind':'ohlcv_proxy_only','start':start,'end':end,'split':split,'cost_pct':cost,
            'target_pct':TARGET_PCT,'stop_pct':STOP_PCT,'horizon_min':HORIZON*5,
            'coverage':coverage,'results':rows,'disclaimer':DISCLAIMER}

def read_csv(path,start,end):
    histories=defaultdict(dict)
    with Path(path).open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            val=valid_bar(*(r[k] for k in ('time','open','high','low','close','amount')))
            coin=r['coin'].upper().strip()
            if not re.fullmatch('[A-Z0-9]{1,30}',coin):raise ValueError('Invalid coin symbol')
            if val and start<=val[0]<end:histories[coin][val[0]]=val[1]
    return histories

def main():
    p=argparse.ArgumentParser(description=DISCLAIMER)
    p.add_argument('--days',type=int,choices=(30,60,90),default=30)
    p.add_argument('--coins',default=DEFAULT_COINS);p.add_argument('--csv',type=Path,help='coin,time (UTC unix seconds),open,high,low,close,amount; closed 5m')
    p.add_argument('--end',type=int,help='End UTC unix seconds (exclusive, default now)')
    p.add_argument('--cost',type=float,default=COST_PCT);p.add_argument('--output',type=Path,default=REPORT)
    args=p.parse_args()
    if not math.isfinite(args.cost) or not 0<=args.cost<=5:p.error('cost must be 0–5 percentage points')
    end=min(int(time.time()),args.end if args.end is not None else int(time.time()))//STEP*STEP
    start=end-args.days*86400
    errors={}
    if args.csv:histories=read_csv(args.csv,start,end)
    else:
        from paper_market import PublicMarket
        coins=list(dict.fromkeys(c.strip().upper() for c in args.coins.split(',') if c.strip()))
        if not coins or len(coins)>30 or any(not re.fullmatch('[A-Z0-9]{1,30}',c) for c in coins):p.error('1–30 valid coin symbols required')
        histories={};client=PublicMarket()
        try:
            client.refresh_meta(int(time.time()))
            for coin in coins:
                print('Historical candles:',coin,flush=True)
                try:
                    if coin not in client.meta:raise ValueError('Not in verified current contract universe')
                    histories[coin]=fetch(client,client.meta[coin]['symbol'],start,end)
                except Exception as e:
                    errors[coin]=type(e).__name__+': '+str(e)[:140]
                    # On exchange rate limit, stop this separate research job.
                    if '429' in str(e) or 'backoff' in str(e):break
        finally:client.close()
    report=evaluate(histories,start,end,args.cost)
    if not any(v['complete_windows'] for v in report['coverage'].values()):
        raise SystemExit('No complete historical windows; previous report unchanged. '+str(errors))
    report.update(generated_at=int(time.time()),errors=errors,source='CSV' if args.csv else 'MEXC public Min5')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    temp=args.output.with_name(args.output.name+'.'+str(os.getpid())+'.tmp')
    temp.write_text(json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')
    temp.replace(args.output)
    print('Research only:',args.output,'— never updates paper account or adaptive gate.')
    for row in report['results']:
        if row['period']=='holdout':print(row['side'],row['profile'],row['samples'],row['win_pct'],row['mean_net_pct'])

if __name__=='__main__':main()
