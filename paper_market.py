"""Public MEXC Futures market data, REST + bounded JSON WebSocket subscriptions.
Sources: official MEXC Futures REST ticker/contract/kline and WS deal/ticker docs.
There are NO private endpoints, keys, or exchange order methods in this module.
"""
from __future__ import annotations
import collections, gzip, json, math, threading, time
import httpx
from paper_survival import n,pos,quote
from continuous_tracker import crypto_candidate

REST='https://api.mexc.com'; WS='wss://contract.mexc.com/edge'; MAX_FOCUS=18

class PublicMarket:
    def __init__(self):
        self.http=httpx.Client(base_url=REST,timeout=8,headers={'User-Agent':'Survival100-paper-public/1.0'})
        self.meta={};self.meta_ts=0;self.last_call=0.;self.blocked_until=0.;self.rest_quotes={};self.rest_markets={};self.rest_ts=0
    def get(self,path,params=None):
        if not path.startswith('/api/v1/contract/'):raise ValueError('public contract endpoints only')
        if time.monotonic()<self.blocked_until:raise RuntimeError('REST backoff')
        time.sleep(max(0,.25-(time.monotonic()-self.last_call)));self.last_call=time.monotonic()
        r=self.http.get(path,params=params)
        if r.status_code==429:self.blocked_until=time.monotonic()+60;raise RuntimeError('HTTP 429 — backoff 60s')
        r.raise_for_status();j=r.json()
        if not isinstance(j,dict) or j.get('success') is not True:raise RuntimeError('Public API response unsuccessful')
        return j['data']
    def refresh_meta(self,now):
        if self.meta and now-self.meta_ts<3600:return
        try:raw=self.get('/api/v1/contract/detail/country')
        except Exception:raw=self.get('/api/v1/contract/detail')
        records=raw if isinstance(raw,list) else [raw];out={}
        for r in records:
            if not isinstance(r,dict):continue
            sym=str(r.get('symbol',''));coin=sym.removesuffix('_USDT')
            if not sym.endswith('_USDT') or not crypto_candidate(coin) or str(r.get('quoteCoin'))!='USDT' or str(r.get('state'))!='0' or str(r.get('futureType',1))!='1':continue
            tags=' '.join(map(str,r.get('conceptPlate') or [])).lower()
            if any(t in tags for t in ('tradfi','stock','forex','commodity','etf','precious-metal')) or str(r.get('typeLabel',0)) in ('1','2') or r.get('preMarket') is True:continue
            out[coin]={'symbol':sym,'size':pos(r.get('contractSize')),'step':pos(r.get('volUnit')),'minimum':pos(r.get('minVol'))}
        if not out:raise RuntimeError('No eligible metadata; refuse unknown contracts')
        self.meta=out;self.meta_ts=now
    def refresh(self,now):
        self.refresh_meta(now);raw=self.get('/api/v1/contract/ticker');now=int(time.time());markets={};quotes={}
        for r in raw if isinstance(raw,list) else [raw]:
            parsed=parse_ticker(r,self.meta,now)
            if parsed:
                coin,m,q=parsed;markets[coin]=m
                if q:quotes[coin]=q
        if not markets:raise RuntimeError('Empty valid market snapshot')
        self.rest_markets=markets;self.rest_quotes=quotes;self.rest_ts=now;return now,markets,quotes
    def candle(self,coin,now):
        raw=self.get('/api/v1/contract/kline/'+self.meta[coin]['symbol'],{'interval':'Min1','start':now-70*60,'end':now})
        return candle_features(raw,now)
    def close(self):self.http.close()


def parse_ticker(r,meta,now):
    if not isinstance(r,dict):return None
    coin=str(r.get('symbol','')).removesuffix('_USDT');m=meta.get(coin);p=pos(r.get('lastPrice'));turn=n(r.get('amount24'));ch=n(r.get('riseFallRate'))
    if not m or not p or turn is None or ch is None:return None
    exchange=n(r.get('timestamp'));exchange_s=exchange/1000 if exchange and exchange>10**12 else exchange
    # Timestamp can be absent on all-market WS; don't use this lack for executable quotes.
    if exchange_s is not None and not -3<=now-exchange_s<=30:return None
    market={'pair':m['symbol'],'coin':coin,'price':p,'turnover24_usdt':max(0,turn),'change24_pct':ch*100,'high24':n(r.get('high24Price')),'low24':n(r.get('lower24Price')),'oi_contracts':n(r.get('holdVol')),'funding_pct':n(r.get('fundingRate'))*100 if n(r.get('fundingRate')) is not None else None}
    bid,ask=pos(r.get('bid1')),pos(r.get('ask1'));q=None
    if exchange_s is not None and bid and ask and ask>=bid:
        q={'bid':bid,'ask':ask,'ts':int(min(now,exchange_s)),'funding':n(r.get('fundingRate')),'size':m['size'],'step':m['step'],'minimum':m['minimum']}
    return coin,market,q


def candle_features(raw,now):
    try: rows=sorted({int(t):(int(t),float(o),float(h),float(l),float(c),float(a)) for t,o,h,l,c,a in zip(raw['time'],raw['open'],raw['high'],raw['low'],raw['close'],raw['amount']) if int(t)+60<=now}.values())[-65:]
    except (KeyError,TypeError,ValueError,OverflowError):return None
    if len(rows)<65 or not 0<=now-rows[-1][0]-60<=180 or any(b[0]-a[0]!=60 for a,b in zip(rows,rows[1:])):return None
    if any(not all(math.isfinite(v) for v in r[1:]) or min(r[1:5])<=0 or r[5]<0 or r[2]<max(r[1],r[3],r[4]) or r[3]>min(r[1],r[4]) for r in rows):return None
    c=rows[-1];base=rows[-35:-5];high=max(r[2] for r in base);low=min(r[3] for r in base);vol=sum(r[5] for r in rows[-5:]);baseline=sum(r[5] for r in rows[:-5])/12
    if baseline<=0:return None
    d={str(k)+'m':(c[4]/rows[-1-k][4]-1)*100 for k in (1,3,5,15,30,60)}
    for k in (1,5,15):
        avg=sum(r[5] for r in rows[:-k])/len(rows[:-k])*k;d[f'rvol{k}m']=sum(r[5] for r in rows[-k:])/avg if avg>0 else None
    return {**d,'closed_ts':c[0]+60,'base_width':(high/low-1)*100,'distance':(c[4]/high-1)*100,'rvol':vol/baseline,'volume5m':vol,'held':sum(r[4]>=high for r in rows[-3:]),'wick':(c[2]-max(c[1],c[4]))/max(c[2]-c[3],c[4]*1e-9),'close_price':c[4],'base_high':high,'base_low':low,'recent_high':max(r[2] for r in rows[-15:]),'recent_low':min(r[3] for r in rows[-5:]),'ema_expanding':False}


class FlowBuffer:
    def __init__(self):self.reset(0)
    def reset(self,now):self.since=now;self.last=0;self.buckets={};self.ids=collections.OrderedDict()
    def add(self,row,size,now):
        if not size or not isinstance(row,dict):return
        tid=row.get('i');p=pos(row.get('p'));v=pos(row.get('v'));t=n(row.get('t'));side=str(row.get('T'))
        if tid is None or not p or not v or not t or side not in ('1','2') or str(row.get('M'))=='1':return
        t=int(t/1000 if t>10**12 else t)
        if not self.since<=t<=now+2 or now-t>30:return
        tid=str(tid)
        if tid in self.ids:return
        self.ids[tid]=t
        while len(self.ids)>50000:self.ids.popitem(last=False)
        bucket=self.buckets.setdefault(t//5*5,[0.,0.,0]);bucket[0 if side=='1' else 1]+=p*v*size;bucket[2]+=1;self.last=max(self.last,t)
        for k in list(self.buckets):
            if k<now-310:del self.buckets[k]
    def metrics(self,now):
        if not self.since or now-self.since<180 or not 0<=now-self.last<=20:return None
        # Explicitly bounded observed stream, not guaranteed exchange-wide CVD.
        rows=[b for k,b in self.buckets.items() if now-180<=k<=now];buy=sum(x[0] for x in rows);sell=sum(x[1] for x in rows);total=buy+sell
        if total<=0:return None
        return {'buy_share':buy/total,'cvd_ratio':(buy-sell)/total,'cvd_usdt':buy-sell,'flow_usdt':total,'flow_seconds':min(180,now-self.since),'flow_trades':sum(x[2] for x in rows)}


class StreamFeed:
    def __init__(self):
        self.mu=threading.RLock();self.stop=threading.Event();self.target=[];self.meta={};self.markets={};self.quotes={};self.flows={};self.last=0;self.connected=False;self.error=None;self.thread=None
    def set_focus(self,coins,metadata):
        with self.mu:self.target=list(dict.fromkeys(c for c in coins if c in metadata))[:MAX_FOCUS];self.meta=dict(metadata)
    def snapshot(self,now):
        with self.mu:
            live=self.connected and 0<=now-self.last<=15
            markets={c:m for c,(ts,m) in self.markets.items() if 0<=now-ts<=15} if live else {}
            qs={c:q.copy() for c,q in self.quotes.items() if quote(q,now)} if live else {}
            flow={c:b.metrics(now) for c,b in self.flows.items()} if live else {}
            return markets,qs,{c:v for c,v in flow.items() if v}, {'ws':live,'ws_error':self.error,'ws_age':now-self.last if self.last else None,'focus':len(self.target)}
    def run(self):
        from websockets.sync.client import connect
        backoff=2
        while not self.stop.is_set():
            try:
                with connect(WS,open_timeout=12,close_timeout=3,max_size=8*1024*1024,ping_interval=None) as ws:
                    with self.mu:self.connected=True;self.flows={};self.quotes={};self.markets={};self.last=0;self.error=None
                    ws.send(json.dumps({'method':'sub.tickers','param':{},'gzip':False}));active=set();ping=0.;connected_at=time.monotonic();backoff=2
                    while not self.stop.is_set():
                        with self.mu:desired=set(self.target);meta=dict(self.meta)
                        for c in active-desired:
                            for channel in ('ticker','deal'):ws.send(json.dumps({'method':'unsub.'+channel,'param':{'symbol':c+'_USDT'}}))
                            with self.mu:self.flows.pop(c,None)
                        for c in desired-active:
                            symbol=meta[c]['symbol'];ws.send(json.dumps({'method':'sub.ticker','param':{'symbol':symbol},'gzip':False}));ws.send(json.dumps({'method':'sub.deal','param':{'symbol':symbol,'compress':False,'reduce':False},'gzip':False}))
                            with self.mu:self.flows[c]=FlowBuffer();self.flows[c].reset(int(time.time()))
                        active=desired
                        if time.monotonic()-ping>=15:ws.send('{"method":"ping"}');ping=time.monotonic()
                        try:raw=ws.recv(timeout=1)
                        except TimeoutError:
                            with self.mu:last=self.last
                            if (last and time.time()-last>35) or (not last and time.monotonic()-connected_at>35):raise RuntimeError('No WS market/pong message for 35s')
                            continue
                        if isinstance(raw,bytes):raw=gzip.decompress(raw).decode() if raw[:2]==b'\x1f\x8b' else raw.decode()
                        obj=json.loads(raw);now=int(time.time());ch=obj.get('channel');data=obj.get('data')
                        with self.mu:
                            if ch in ('pong','push.tickers','push.ticker','push.deal'):self.last=now
                            if ch in ('push.tickers','push.ticker'):
                                for r in data if isinstance(data,list) else [data]:
                                    parsed=parse_ticker(r,meta,now)
                                    if parsed:
                                        c,m,q=parsed;self.markets[c]=(now,m)
                                        if q:self.quotes[c]=q
                            elif ch=='push.deal':
                                c=str(obj.get('symbol','')).removesuffix('_USDT');buf=self.flows.get(c)
                                if buf:
                                    for event in data if isinstance(data,list) else [data]:buf.add(event,meta.get(c,{}).get('size'),now)
            except Exception as exc:
                with self.mu:self.connected=False;self.error=f'{type(exc).__name__}: {str(exc)[:100]}';self.flows={};self.quotes={};self.markets={}
                self.stop.wait(backoff);backoff=min(backoff*2,60)
        with self.mu:self.connected=False
    def start(self):self.thread=threading.Thread(target=self.run,daemon=True,name='mexc-public-feed');self.thread.start()
    def close(self):self.stop.set();self.thread.join(timeout=5) if self.thread else None
