"""V12 MEXC-only daily gainers research. No orders, keys, ledger writes or fabricated history.

A current-liquidity panel provides a denominator; archive winners are a separate
case study, never added to the prediction denominator. Daily bars are closed UTC
bars, not rolling 24h ticker rankings. Historical results cannot open positions.
"""
from __future__ import annotations
import json, math, shutil, time
from pathlib import Path
from collections import defaultdict, Counter
from datetime import datetime, timezone
from continuous_tracker import crypto_candidate

DAY=86400
DAYS=30
PANEL=60
CASES=40
MIN_FREE=2*1024**3
REPORT=Path(__file__).resolve().parent/'data'/'paper_survival'/'gainers_v12.json'
SEED=Path(__file__).resolve().parent/'mexc_gainer_seed.json'
MARKETS=('SPOT','FUTURES')
# Fixed hypotheses, not optimized against the testing portion.
COST_PCT=.50  # hypothetical round-trip friction, not observed spread/funding
RULES=('prior_momentum','volume_expansion','quiet_volume','prior_breakout')
def pct(a,b):return (a/b-1)*100
def number(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (ValueError,TypeError,OverflowError):return None

def read(path):
    try:return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}

def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf-8')
    tmp.replace(path)

def bars(raw,market,end):
    """Only valid, completed, aligned bars; gaps are never forward-filled."""
    if market=='SPOT':
        rows=((r[0]/1000,r[1],r[2],r[3],r[4],r[5]) for r in raw if isinstance(r,list) and len(r)>=8 and isinstance(r[0],(int,float)))
    else:
        rows=zip(*(raw[k] for k in ('time','open','high','low','close','vol')))
    out={}
    for row in rows:
        vals=list(map(number,row))
        if any(v is None for v in vals):continue
        t,o,h,l,c,v=vals
        if t%DAY or not end-(DAYS+8)*DAY<=t<end or min(o,h,l,c)<=0 or v<0 or l>min(o,c) or h<max(o,c):continue
        out[int(t)]=(o,h,l,c,v)
    return out

def fetch(client,market,symbol,end):
    start=end-(DAYS+8)*DAY
    if market=='SPOT':
        raw=client.get_spot('/api/v3/klines',{'symbol':symbol,'interval':'1d','startTime':start*1000,'endTime':end*1000-1,'limit':DAYS+8})
    else:
        raw=client.get('/api/v1/contract/kline/'+symbol,{'interval':'Day1','start':start,'end':end-1})
    return bars(raw,market,end)

def features(history,t):
    """Features are calculated before the outcome day starts, on 7 prior days."""
    prior=[history.get(t-i*DAY) for i in range(7,0,-1)]
    if any(x is None for x in prior):return None
    prev=prior[-1];mean=sum(b[4] for b in prior[:-1])/6
    if mean<=0:return None
    r=pct(prev[3],prior[-2][3]);vr=prev[4]/mean
    width=pct(max(b[1] for b in prior[-3:]),min(b[2] for b in prior[-3:]))
    return {'prior_return_pct':r,'volume_ratio':vr,'range3_pct':width,
            'rules':[name for name,ok in zip(RULES,(2<=r<=15,vr>=2 and -3<=r<=15,vr>=1.5 and width<=8,prev[3]>max(b[1] for b in prior[:-1]) and r<=15)) if ok]}

def stats(rows,rule=None):
    chosen=[r for r in rows if rule is None or rule in r['rules']]
    hits=sum(r['hit'] for r in chosen)
    base=sum(r['hit'] for r in rows)
    return {'n':len(chosen),'hits':hits,'precision_pct':round(100*hits/len(chosen),2) if chosen else None,
            'recall_pct':round(100*hits/base,2) if base else None,
            'days':len({r['day'] for r in chosen}),'coins':len({r['coin'] for r in chosen}),
            'mean_target_day_return_pct':round(sum(r['return_pct'] for r in chosen)/len(chosen),3) if chosen else None}

def next_day_proxy(bar):
    if not bar:return None
    r=pct(bar[3],bar[0])
    return {'long_net_pct':round(r-COST_PCT,3),'short_net_pct':round(-r-COST_PCT,3)}

def evaluate(histories,panel,end):
    """Top five with >=10% close-to-close, only panel members with prior features.
    Rank all panel observations with two contiguous closes; missing features
    exclude a row from prediction metrics, not from the outcome ranking.
    Holdout is last 30% of days; a rule is selected solely on training.
    """
    start=end-DAYS*DAY;split=start+int(DAYS*.7)*DAY
    report={}
    for market in MARKETS:
        rows=[];winners=[];coverage=[]
        for t in range(start,end,DAY):
            day=[]
            for symbol in panel.get(market,[]):
                h=histories.get(market,{}).get(symbol,{})
                if t not in h or t-DAY not in h:continue
                day.append((pct(h[t][3],h[t-DAY][3]),symbol,h))
            # Require coverage of at least 80% of the fixed panel and at least 10.
            coverage.append(len(day))
            if len(day)<max(10,math.ceil(.8*len(panel.get(market,[])))):continue
            day.sort(key=lambda x:(-x[0],x[1]))
            for rank,(r,s,h) in enumerate(day,1):
                hit=rank<=5 and r>=10
                f=features(h,t)
                if hit:
                    nxt=h.get(t+DAY)
                    winners.append({'day':datetime.fromtimestamp(t,timezone.utc).date().isoformat(),'coin':s,'rank':rank,'return_pct':round(r,3),'prior':f,'next_day_pct':round(pct(nxt[3],h[t][3]),3) if nxt else None,'next_day_proxy':next_day_proxy(nxt)})
                if f:rows.append({'day':t,'coin':s,'return_pct':r,'hit':hit,**f})
        train=[r for r in rows if r['day']<split];test=[r for r in rows if r['day']>=split]
        training={r:stats(train,r) for r in RULES}
        base_train=stats(train);base_test=stats(test)
        choices=[r for r,m in training.items() if m['n']>=40 and m['days']>=5 and m['coins']>=8 and m['hits']>=5 and m['precision_pct']>(base_train['precision_pct'] or 0)]
        selected=max(choices,key=lambda r:(training[r]['precision_pct'],training[r]['hits'],r)) if choices else None
        holdout=stats(test,selected) if selected else None
        passed=bool(holdout and holdout['n']>=40 and holdout['days']>=5 and holdout['coins']>=8 and holdout['hits']>=5 and holdout['precision_pct']>(base_test['precision_pct'] or 0))
        report[market]={'panel':len(panel.get(market,[])),'coverage_min':min(coverage,default=0),'coverage_max':max(coverage,default=0),'valid_days':len({r['day'] for r in rows}),'train_baseline':base_train,'test_baseline':base_test,'training':training,'selected':selected,'holdout':holdout,'research_pass':passed,'winners':winners[-100:]}
    return report

def spot_universe(client):
    meta=client.get_spot('/api/v3/exchangeInfo')
    allowed={r['symbol'] for r in meta.get('symbols',[]) if r.get('quoteAsset')=='USDT' and str(r.get('status'))=='1' and r.get('isSpotTradingAllowed',True) and crypto_candidate(r.get('baseAsset',''))}
    ticks=client.get_spot('/api/v3/ticker/24hr')
    out={}
    for r in ticks:
        s=r.get('symbol','');v=number(r.get('quoteVolume'));ch=number(r.get('priceChangePercent'))
        if s in allowed and v is not None and v>=100000 and ch is not None:out[s]=(v,ch*100)
    return out

def universe(ft_markets,client):
    ft={m['pair']:(m['turnover24_usdt'],m['change24_pct']) for c,m in ft_markets.items() if crypto_candidate(c) and (m.get('turnover24_usdt') or 0)>=100000 and number(m.get('change24_pct')) is not None}
    return {'SPOT':spot_universe(client),'FUTURES':ft}

def select(universes,seed):
    panel={};cases={}
    for m in MARKETS:
        u=universes[m];panel[m]=sorted(u,key=lambda s:(-u[s][0],s))[:PANEL]
        counts=Counter(row['coin'] for snap in seed.get('snapshots',[]) for row in snap.get('spot' if m=='SPOT' else 'futures',[]) if row.get('change24_pct',0)>=10)
        history=[c+('USDT' if m=='SPOT' else '_USDT') for c,_ in counts.most_common()]
        current=sorted(u,key=lambda s:(-u[s][1],s))[:20]
        cases[m]=[s for s in dict.fromkeys(history+current) if s in u and s not in panel[m]][:CASES]
    return panel,cases

def case_report(histories,cases,end):
    # Descriptive event observations, not estimates of predictive success.
    out={}
    for m in MARKETS:
        events=[]
        for s in cases[m]:
            h=histories[m].get(s,{})
            for t,b in sorted(h.items()):
                if t<end-DAYS*DAY or t-DAY not in h:continue
                r=pct(b[3],h[t-DAY][3])
                if r<10:continue
                n=h.get(t+DAY)
                events.append({'day':datetime.fromtimestamp(t,timezone.utc).date().isoformat(),'coin':s,'return_pct':round(r,3),'prior':features(h,t),'next_day_pct':round(pct(n[3],b[3]),3) if n else None,'next_day_proxy':next_day_proxy(n)})
        out[m]={'symbols':len(cases[m]),'strong_days':len(events),'events':sorted(events,key=lambda r:(r['day'],r['return_pct']))[-100:]}
    return out

class Research:
    """A bounded background task, one candle request per tick with shared pacing.
    Never uses the same client as critical quote collection. Full report is local.
    Resumes the completed daily report after reboot; a partial sweep restarts.
    """
    def __init__(self,path=REPORT):
        self.path=Path(path);self.seed=read(SEED);self.end=0;self.queue=[];self.panel={};self.cases={};self.histories={m:{} for m in MARKETS};self.failed=0;self.retries={}
        self.report=read(self.path);self.state='waiting';self.current_top={}
    def tick(self,client,ft_markets,now):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(self.path.parent).free<MIN_FREE:
            self.state='disk_low';return self.status()
        end=now//DAY*DAY
        if self.report.get('end')==end:
            self.state='complete';return self.status()
        if end!=self.end:
            u=universe(ft_markets,client)
            if min(map(len,u.values()))<10:raise RuntimeError('Insufficient MEXC universe')
            self.panel,self.cases=select(u,self.seed);self.end=end;self.failed=0;self.retries={}
            self.current_top={m:[{'coin':sym,'return_pct':round(u[m][sym][1],3)} for sym in sorted(u[m],key=lambda sym:(-u[m][sym][1],sym))[:10]] for m in MARKETS}
            self.current_top['ts']=now
            self.histories={m:{} for m in MARKETS}
            from itertools import zip_longest
            self.queue=[(m,s) for pair in zip_longest(*[[(m,s) for s in self.panel[m]+self.cases[m]] for m in MARKETS]) for entry in pair if entry for m,s in [entry]]
        self.state='collecting'
        if self.queue:
            m,s=self.queue[0]
            try:
                h=fetch(client,m,s,end)
                if not h:raise ValueError('No valid daily bar')
                self.histories[m][s]=h
            except Exception as exc:
                # Backoff on shared rate limit; retain the symbol for the retry.
                if '429' in str(exc):raise
                k=(m,s);self.retries[k]=self.retries.get(k,0)+1
                if self.retries[k]<2:
                    self.queue.append(self.queue.pop(0));return self.status()
                self.failed+=1
            self.queue.pop(0)
        if not self.queue:
            evaluation=evaluate(self.histories,self.panel,end)
            priority=[]
            for m in MARKETS:
                rule=evaluation[m]['selected']
                if not evaluation[m]['research_pass']:continue
                for sym in self.panel[m]:
                    feat=features(self.histories[m].get(sym,{}),end)
                    if feat and rule in feat['rules']:priority.append(sym.removesuffix('_USDT' if m=='FUTURES' else 'USDT'))
            archive=(self.report.get('daily_ticker',[])+[self.current_top])[-90:]
            self.report={'version':12,'end':end,'generated_at':now,'failed':self.failed,'processed':sum(len(self.panel[m])+len(self.cases[m]) for m in MARKETS),'panel':evaluation,'cases':case_report(self.histories,self.cases,end),'archive_dates':len(self.seed.get('snapshots',[])),'daily_ticker':archive,'priority':list(dict.fromkeys(priority))[:20]}
            write(self.path,self.report);self.state='complete'
        return self.status()
    def priorities(self,now):
        return self.report.get('priority',[]) if self.report.get('end')==now//DAY*DAY else []
    def status(self):
        total=sum(len(self.panel.get(m,[]))+len(self.cases.get(m,[])) for m in MARKETS)
        if self.state=='complete' and not total:total=self.report.get('processed',0)
        return {'state':self.state,'total':total,'done':total-len(self.queue),'failed':self.report.get('failed',0) if self.state=='complete' else self.failed,'end':self.report.get('end',0),'archive_dates':len(self.seed.get('snapshots',[]))}
