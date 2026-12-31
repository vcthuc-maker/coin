"""Public MEXC Futures market data, REST + bounded JSON WebSocket subscriptions.
Sources: official MEXC Futures REST ticker/contract/kline and WS deal/ticker docs.
There are NO private endpoints, keys, or exchange order methods in this module.
"""
from __future__ import annotations
import collections, gzip, json, logging, math, threading, time
import httpx
from paper_survival import n,pos,quote
from continuous_tracker import crypto_candidate

from paper_capacity import MAX_FOCUS
from paper_v13 import features as research_features

REST='https://api.mexc.com'; WS='wss://contract.mexc.com/edge'
LOG=logging.getLogger('survival100')
# Shared request pacing across all public REST clients; honor a global 429 backoff.
_REST_LOCK=threading.Lock();_NEXT_REQUEST=0.;_BLOCKED_UNTIL=0.
def reserve_request():
    global _NEXT_REQUEST
    with _REST_LOCK:
        now=time.monotonic()
        if now<_BLOCKED_UNTIL:raise RuntimeError('REST backoff after HTTP 429')
        target=max(now,_NEXT_REQUEST);_NEXT_REQUEST=target+.35
    time.sleep(max(0,target-time.monotonic()))
    with _REST_LOCK:
        if time.monotonic()<_BLOCKED_UNTIL:raise RuntimeError('REST backoff after HTTP 429')

class CandleUnavailable(RuntimeError):pass

class PublicMarket:
    def __init__(self):
        self.http=httpx.Client(base_url=REST,timeout=httpx.Timeout(8.,connect=8.),headers={'User-Agent':'Survival100-paper-public/1.1'})
        self.meta={};self.meta_ts=0;self.last_call=0.;self.blocked_until=0.;self.rest_quotes={};self.rest_markets={};self.rest_ts=0
    def get(self,path,params=None):
        if not path.startswith('/api/v1/contract/'):raise ValueError('public contract endpoints only')
        j=self._public_get(path,params)
        if not isinstance(j,dict) or j.get('success') is not True:raise RuntimeError('Public API response unsuccessful')
        return j['data']
    def get_spot(self,path,params=None):
        if path not in ('/api/v3/klines','/api/v3/ticker/24hr','/api/v3/exchangeInfo'):raise ValueError('public Spot market endpoints only')
        return self._public_get(path,params)
    def _public_get(self,path,params=None):
        global _BLOCKED_UNTIL
        for attempt in range(2):
            reserve_request()
            try:r=self.http.get(path,params=params);break
            except (httpx.ConnectTimeout,httpx.ConnectError,httpx.ReadTimeout):
                if attempt:raise
                time.sleep(.8)
        if r.status_code==429:
            try:delay=max(60,min(600,int(r.headers.get('Retry-After','60'))))
            except ValueError:delay=60
            with _REST_LOCK:_BLOCKED_UNTIL=max(_BLOCKED_UNTIL,time.monotonic()+delay)
            raise RuntimeError('HTTP 429 — shared REST backoff')
        r.raise_for_status();return r.json()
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
        raw=self.get('/api/v1/contract/kline/'+self.meta[coin]['symbol'],{'interval':'Min1','start':now-370*60,'end':now})
        return candle_features(raw,now,explain=True)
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


def candle_features(raw,now,*,explain=False):
    def invalid(reason):
        if explain:raise CandleUnavailable(reason)
        return None
    try: history=sorted({int(t):(int(t),float(o),float(h),float(l),float(c),float(a)) for t,o,h,l,c,a in zip(raw['time'],raw['open'],raw['high'],raw['low'],raw['close'],raw['amount']) if int(t)+60<=now}.values())
    except (KeyError,TypeError,ValueError,OverflowError):return invalid('Nến: phản hồi thiếu trường hoặc dữ liệu lỗi')
    rows=history[-65:]  # preserve exact V12 signal semantics
    if len(rows)<65:return invalid(f'Nến: chỉ {len(rows)}/65 nến đã đóng')
    if not 0<=now-rows[-1][0]-60<=180:return invalid(f'Nến cuối cũ {now-rows[-1][0]-60} giây')
    if any(b[0]-a[0]!=60 for a,b in zip(rows,rows[1:])):return invalid('Nến: có khoảng trống 1M trong 65 nến')
    if any(not all(math.isfinite(v) for v in r[1:]) or min(r[1:5])<=0 or r[5]<0 or r[2]<max(r[1],r[3],r[4]) or r[3]>min(r[1],r[4]) for r in rows):return invalid('Nến: giá/khối lượng không hợp lệ')
    c=rows[-1];base=rows[-35:-5];high=max(r[2] for r in base);low=min(r[3] for r in base);vol=sum(r[5] for r in rows[-5:]);baseline=sum(r[5] for r in rows[:-5])/12
    if baseline<=0:return invalid('Nến: GTGD nền bằng 0')
    d={str(k)+'m':(c[4]/rows[-1-k][4]-1)*100 for k in (1,3,5,15,30,60)}
    for k in (1,5,15):
        avg=sum(r[5] for r in rows[:-k])/len(rows[:-k])*k;d[f'rvol{k}m']=sum(r[5] for r in rows[-k:])/avg if avg>0 else None
    # True range on the last 14 CLOSED one-minute bars; no intrabar hindsight.
    atr=sum(max(row[2]-row[3],abs(row[2]-prev[4]),abs(row[3]-prev[4]))
            for prev,row in zip(rows[-15:-1],rows[-14:]))/14
    # EMA on completed bars only; 65 bars warm EMA5/10/30. EMA60 is
    # intentionally represented by the 60-minute return, not a short-history EMA.
    def ema(period):
        value=rows[0][4];alpha=2/(period+1)
        for row in rows[1:]:value+=alpha*(row[4]-value)
        return value
    # V9.7: identify an already observed recent closing-price peak, then
    # measure the rise from a preceding close, never from a later low.
    peak_i=max(range(len(rows)-21,len(rows)-2),key=lambda i:(rows[i][4],i))
    peak=rows[peak_i][4]
    trough=min(r[4] for r in rows[max(0,peak_i-60):peak_i])
    # Any breakdown in the last three CLOSED bars must remain below the
    # preceding five-bar support; reject recovered breaks.
    broken=None
    for i in range(max(peak_i+1,len(rows)-3),len(rows)):
        pivot=min(r[3] for r in rows[i-5:i])
        if rows[i][4]<pivot and c[4]<pivot:broken=pivot
    return {**d,**research_features(history,now),'ema5':ema(5),'ema10':ema(10),'ema30':ema(30),'atr_pct':atr/c[4]*100,'closed_ts':c[0]+60,'base_width':(high/low-1)*100,'distance':(c[4]/high-1)*100,'rvol':vol/baseline,'volume5m':vol,'held':sum(r[4]>=high for r in rows[-3:]),'wick':(c[2]-max(c[1],c[4]))/max(c[2]-c[3],c[4]*1e-9),'lower_wick':(min(c[1],c[4])-c[3])/max(c[2]-c[3],c[4]*1e-9),'close_price':c[4],'base_high':high,'base_low':low,'recent_high':max(r[2] for r in rows[-15:]),'recent_low':min(r[3] for r in rows[-5:]),'ema_expanding':False,'pump_peak':peak,'pump_peak_ts':rows[peak_i][0]+60,'pump_rise_pct':(peak/trough-1)*100,'pump_break_level':broken}


class FlowBuffer:
    def __init__(self):self.reset(0)
    def reset(self,now):
        self.since=now;self.last=0;self.buckets={};self.ids=collections.OrderedDict();self.received=0;self.rejected=0;self.idless=0;self.duplicates=0;self.rejects=collections.Counter()
    def reject(self,code):
        self.rejected+=1;self.rejects[code]+=1
    def add(self,row,size,now):
        self.received+=1
        if not size:self.reject('metadata');return
        if not isinstance(row,dict):self.reject('schema');return
        tid=row.get('i');p=pos(row.get('p'));v=pos(row.get('v'));raw_t=n(row.get('t'));side=str(row.get('T'))
        if not p or not v or not raw_t or side not in ('1','2'):self.reject('fields');return
        flag=str(row.get('M'))
        if flag=='1':self.reject('self_trade');return
        if flag!='2':self.reject('flag');return
        t=int(raw_t/1000 if raw_t>10**12 else raw_t)
        if t>now+2:self.reject('future');return
        if t<self.since:self.reject('before_sub');return
        if now-t>30:self.reject('stale');return
        # Older documented MEXC public deal messages do not have a trade ID.
        # Use an exact time/price/size/side/flags fingerprint only for id-less
        # messages; equal collisions are conservatively undercounted, never inflated.
        key=('id',str(tid)) if tid is not None and str(tid) else ('fp',raw_t,p,v,side,str(row.get('O')),str(row.get('M')))
        if key in self.ids:self.duplicates+=1;return
        if key[0]=='fp':self.idless+=1
        self.ids[key]=t
        while self.ids and (len(self.ids)>50000 or next(iter(self.ids.values()))<now-310):self.ids.popitem(last=False)
        bucket=self.buckets.setdefault(t//5*5,[0.,0.,0,0]);bucket[0 if side=='1' else 1]+=p*v*size;bucket[2]+=1;bucket[3]+=int(key[0]=='fp');self.last=max(self.last,t)
        for k in list(self.buckets):
            if k<now-310:del self.buckets[k]
    def status(self,now):
        age=max(0,now-self.since) if self.since else 0
        last_age=now-self.last if self.last else None
        if age<180:reason=f'Dòng lệnh: đang thu {age}/180 giây'
        elif last_age is None:reason=f'Dòng lệnh: chưa nhận deal hợp lệ ({self.received} bản tin, {self.rejected} loại)'
        elif not 0<=last_age<=20:reason=f'Dòng lệnh: deal cuối {last_age} giây trước'
        else:reason='Dòng lệnh: đang nhận'
        if self.rejects and (last_age is None or last_age>20):
            labels={'metadata':'thiếu quy mô hợp đồng','schema':'sai cấu trúc','fields':'thiếu trường giá/khối lượng/hướng/thời gian','self_trade':'tự khớp','flag':'cờ M thiếu/không hợp lệ','future':'thời gian tương lai','before_sub':'trước đăng ký','stale':'quá trễ'}
            reason+=' | '+', '.join(f'{labels[k]}: {v}' for k,v in self.rejects.most_common(3))
        return {'reason':reason,'age':age,'last_age':last_age,'received':self.received,'rejected':self.rejected,'accepted':self.received-self.rejected-self.duplicates,'idless':self.idless,'duplicates':self.duplicates,'rejects':dict(self.rejects)}
    def metrics(self,now):
        if not self.since or now-self.since<180 or not 0<=now-self.last<=20:return None
        # Bounded observed stream, not exchange-wide CVD.
        rows=[b for k,b in self.buckets.items() if now-180<=k<=now];buy=sum(x[0] for x in rows);sell=sum(x[1] for x in rows);total=buy+sell
        if total<=0:return None
        # Compare equal, non-overlapping completed 60-second windows in
        # received (not exchange-wide) aggressive buy/sell USDT. Leave one
        # 5s bucket of lag to avoid the currently forming bucket.
        end=now//5*5-5
        recent=[b for k,b in self.buckets.items() if end-60<=k<end]
        previous=[b for k,b in self.buckets.items() if end-120<=k<end-60]
        windows={'flow_window_ts':end,'buy_usdt60':sum(b[0] for b in recent),'sell_usdt60':sum(b[1] for b in recent),
                 'prev_buy_usdt60':sum(b[0] for b in previous),'prev_sell_usdt60':sum(b[1] for b in previous),'flow_trades60':sum(b[2] for b in recent),'prev_flow_trades60':sum(b[2] for b in previous)}
        return {**windows,'buy_share':buy/total,'cvd_ratio':(buy-sell)/total,'cvd_usdt':buy-sell,'flow_usdt':total,'flow_seconds':min(180,now-self.since),'flow_trades':sum(x[2] for x in rows),'flow_idless':sum(x[3] for x in rows)}


class StreamFeed:
    def __init__(self):
        self.mu=threading.RLock();self.stop=threading.Event();self.target=[];self.meta={};self.markets={};self.quotes={};self.flows={};self.last=0;self.connected=False;self.error=None;self.thread=None;self.reconnects=0;self.subscription_error=None
    def set_focus(self,coins,metadata):
        with self.mu:self.target=list(dict.fromkeys(c for c in coins if c in metadata))[:MAX_FOCUS];self.meta=dict(metadata)
    def snapshot(self,now):
        with self.mu:
            live=self.connected and 0<=now-self.last<=15
            markets={c:m for c,(ts,m) in self.markets.items() if 0<=now-ts<=15} if live else {}
            qs={c:q.copy() for c,q in self.quotes.items() if quote(q,now)} if live else {}
            flow={c:b.metrics(now) for c in self.target if (b:=self.flows.get(c)) is not None} if live else {}
            return markets,qs,{c:v for c,v in flow.items() if v}, {'ws':live,'ws_error':self.error,'ws_age':now-self.last if self.last else None,'focus':len(self.target),'ws_reconnects':self.reconnects,'ws_subscription_error':self.subscription_error,'flow_detail':{c:(b.status(now) if live and b else {'reason':'Dòng lệnh: WS chưa kết nối/đăng ký'}) for c in self.target for b in [self.flows.get(c)]}}
    def run(self):
        from websockets.sync.client import connect
        backoff=2
        while not self.stop.is_set():
            try:
                with connect(WS,open_timeout=12,close_timeout=3,max_size=8*1024*1024,ping_interval=None) as ws:
                    with self.mu:self.connected=True;self.flows={};self.quotes={};self.markets={};self.last=0;self.error=None;self.subscription_error=None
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
                            elif ch=='rs.error':
                                self.subscription_error=str(data)[:100];LOG.warning('WS subscription rejected: %s',self.subscription_error)
                            elif ch=='push.deal':
                                c=str(obj.get('symbol','')).removesuffix('_USDT');buf=self.flows.get(c)
                                if buf:
                                    for event in data if isinstance(data,list) else [data]:buf.add(event,meta.get(c,{}).get('size'),now)
            except Exception as exc:
                with self.mu:self.connected=False;self.error=f'{type(exc).__name__}: {str(exc)[:100]}';self.reconnects+=1;self.flows={};self.quotes={};self.markets={}
                LOG.warning('WS reconnect: %s',self.error)
                self.stop.wait(backoff);backoff=min(backoff*2,60)
        with self.mu:self.connected=False
    def start(self):self.thread=threading.Thread(target=self.run,daemon=True,name='mexc-public-feed');self.thread.start()
    def close(self):self.stop.set();self.thread.join(timeout=5) if self.thread else None

