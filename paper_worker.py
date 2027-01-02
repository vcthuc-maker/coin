"""Independent runner: public data -> V5 tracker -> Survival100 paper ledger.
Run on one active machine only; web dashboards are read-only for the paper account.
"""
from __future__ import annotations
import argparse, collections, concurrent.futures, contextlib, logging, os, signal, threading, time
from logging.handlers import RotatingFileHandler
from pathlib import Path
import continuous_tracker as tracker
import paper_survival as paper
from paper_market import PublicMarket,StreamFeed,MAX_FOCUS,CandleUnavailable
from paper_capacity import Capacity, FocusQuality, QUALITY_DWELL
from paper_gainers import Research
from paper_backup import configured,make_backup,restore,NAME
from paper_sync import get_token,publish_latest,check_resume,SyncError,INTERVAL
from paper_cloudfile import local_file,publish_latest_file,check_file_resume,INTERVAL as CLOUD_INTERVAL

LOG=logging.getLogger('survival100')
CANDLE_WORKERS=4
FOCUS_DWELL=420
COLLECTOR_REVISION=7
ENGINE_REVISION=17  # V15.1 diagnostics do not change V15 execution or adaptive cohort
DIAGNOSTICS_REVISION=1
SAMPLING_REVISION=1  # V15.2; opt-out file restores strict sampling
from paper_v13 import LocalGuard
from paper_campaign import prepare as prepare_v13

@contextlib.contextmanager
def single_worker(path):
    lock=Path(path).with_suffix('.lock');lock.parent.mkdir(parents=True,exist_ok=True)
    with open(lock,'a+b') as f:
        if f.tell()==0:f.write(b'0');f.flush()
        f.seek(0)
        try:
            if os.name=='nt':
                import msvcrt;msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl;fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise RuntimeError('Worker already running for this account')
        try:yield
        finally:
            f.seek(0)
            if os.name=='nt':msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(f.fileno(),fcntl.LOCK_UN)


def history_metric(history,coin,now,minutes,field='price'):
    tolerance={1:30,3:50,5:75,15:150}.get(minutes,90);target=now-minutes*60
    choices=[(abs(t-target),r[coin].get(field)) for t,r in history if t<now and abs(t-target)<=tolerance and coin in r and paper.pos(r[coin].get(field))]
    return min(choices,key=lambda x:x[0])[1] if choices else None


def movers(markets,hist,now):
    # Cheap observed ticker history for the entire eligible universe.
    return {c:(paper.ret(m['price'],history_metric(hist,c,now,3)),paper.ret(m['price'],history_metric(hist,c,now,5))) for c,m in markets.items()}

def radar_alert(r3,r5,change):
    # Independent ticker alerts, even when an entry is not eligible.
    if change is not None and change>=15 and ((r3 is not None and r3<=-.5) or (r5 is not None and r5<=-1)):
        return 'SAU PUMP — CHỜ SHORT'
    if (r3 is not None and r3>=1.) or (r5 is not None and r5>=2.):return 'TĂNG TỐC MỚI'
    if (r3 is not None and r3<=-1.) or (r5 is not None and r5<=-2.):return 'GIẢM TỐC MẠNH'
    if change is not None and change>=15:return 'TĂNG MẠNH 24H'
    if change is not None and change<=-10:return 'GIẢM MẠNH 24H'
    return None

def select_focus(markets,hist,now,pinned,old,*,since=None,priority=(),capacity=MAX_FOCUS,quality=None):
    capacity=max(1,min(MAX_FOCUS,int(capacity)))
    since=since or {}
    pool=[c for c,m in markets.items() if tracker.crypto_candidate(c) and (m.get('turnover24_usdt') or 0)>=paper.MIN_TURNOVER_USDT]
    base_pool=set(pool)
    if quality is not None:
        pool=[c for c in pool if quality.allowed(c)]
    velocity=movers({c:markets[c] for c in pool},hist,now)
    def score(c):
        r3,r5=velocity[c];return (max(0,r3 or 0)+max(0,r5 or 0),markets[c].get('turnover24_usdt') or 0,c)
    ranked=sorted(pool,key=lambda c:(quality.rank(c) if quality else 0,score(c)),reverse=True)
    gainers=sorted((c for c in pool if (markets[c].get('change24_pct') or 0)>=5),key=lambda c:(markets[c]['change24_pct'],score(c)),reverse=True)
    def negative_score(c):
        r3,r5=velocity[c];return (min(0,r3 or 0)+min(0,r5 or 0),-(markets[c].get('turnover24_usdt') or 0),c)
    losers=sorted((c for c in pool if (markets[c].get('change24_pct') or 0)<=-3),key=lambda c:(markets[c]['change24_pct'],negative_score(c)))
    decelerators=sorted((c for c in pool if negative_score(c)[0]<0),key=negative_score)
    early=[c for c in ranked if -8<=(markets[c].get('change24_pct') or 0)<=15]
    # Positions/active forecasts never rotate out. Retain others for 7 minutes
    # to allow several verified 3-minute flow windows, not merely warmup.
    keep=[c for c in old if c in markets and 0<=now-since.get(c,0)<FOCUS_DWELL
          and (quality is None or (c in base_pool and c not in quality.cooldown) or c in pinned)]
    core=[]
    if quality is not None:
        # Stable ready feeds hold at most 75% of total slots (incl. pins);
        # remaining space preserves discovery across movers and low-coverage coins.
        budget=max(0, int(capacity*.75)-len(set(pinned)))
        core=sorted((c for c in old if c in quality.ready and c in pool and c not in pinned),
                    key=lambda c:(markets[c].get('turnover24_usdt') or 0,c),reverse=True)[:budget]
    result=list(dict.fromkeys(list(pinned)+[c for c in core+keep if c in markets]))[:capacity]
    # Reallocate at most two warmed, non-pinned slots to new accelerators.
    # Do not rotate existing positions or forecasts, or reset recently warmed-up feeds.
    def reversal_watch(c):return radar_alert(*velocity[c],markets[c].get('change24_pct'))=='SAU PUMP — CHỜ SHORT'
    fast=sorted((c for c in pool if radar_alert(*velocity[c],None) or reversal_watch(c)),
                key=lambda c:(reversal_watch(c),max(abs(v or 0) for v in velocity[c]),markets[c].get('turnover24_usdt') or 0,c),reverse=True)
    fast_set=set(fast);new_fast=[c for c in fast if c not in result][:2]
    for c in new_fast:
        if len(result)>=capacity:
            spare=next((v for v in reversed(result) if v not in pinned and v not in fast_set and now-since.get(v,now)>=(QUALITY_DWELL if quality else 180) and (quality is None or v not in quality.ready)),None)
            if spare is None:continue
            result.remove(spare)
        result.append(c)
    def add(coins,count):
        for c in coins:
            if count<=0 or len(result)>=capacity:break
            if c in pool and c not in result:result.append(c);count-=1
    if quality is not None:
        # Seed a small liquid-data core even on cold start. This is a feed
        # selection rule, not a trading signal; other slots retain both tails.
        liquid=sorted(pool,key=lambda c:(quality.rank(c),markets[c].get('turnover24_usdt') or 0,c),reverse=True)
        target=max(1,capacity//4)
        add(liquid,max(0,target-sum(c in liquid[:target*2] for c in result)))
    # Dedicated high-gainer slots avoid the former +15% exclusion.
    # Alternate priority of new downward/upward symbols at each dwell period.
    reversals=[c for c in fast if reversal_watch(c)]
    scale=max(1,capacity/18)
    groups=[(gainers,round(4*scale)),(reversals,round(2*scale)),(losers,round((2 if reversals else 4)*scale)),(ranked[:max(12,capacity)],round(3*scale)),(decelerators[:max(12,capacity)],round(3*scale))]
    if (now//FOCUS_DWELL)%2:groups=[groups[1],groups[2],groups[0],groups[4],groups[3]]
    for group,quota in groups:
        if quality:group=sorted(group,key=quality.rank,reverse=True)
        add(group,max(0,quota-sum(c in group[:8] for c in result)))
    add(priority,max(0,min(2,capacity-len(result)-2)))
    add(early,max(0,min(3,capacity-len(result)-2)))
    remaining=sorted(c for c in pool if c not in result)
    if remaining:
        offset=(now//FOCUS_DWELL*2)%len(remaining)
        add(remaining[offset:]+remaining[:offset],min(max(2,capacity//8),capacity-len(result)))
    add(ranked,capacity-len(result))
    # Stagger rotation: do not simultaneously reset most of the 3M trade buffers.
    prior=[c for c in old if c in base_pool or c in pinned]
    if quality:prior.sort(key=lambda c:(c in pinned,c in quality.ready,quality.allowed(c)),reverse=True)
    prior_set=set(prior);pin_set=set(pinned)
    new_cap=max(3,capacity-len(prior)+3,sum(c not in prior_set for c in pinned))
    picked=[];new_count=0
    for c in result:
        if c not in prior_set:
            if new_count>=new_cap and c not in pin_set:continue
            new_count+=1
        picked.append(c)
    for c in prior:
        if c not in picked and len(picked)<capacity:picked.append(c)
    return picked[:capacity]


def build_candidates(focus,markets,quotes,flows,candles,hist,now):
    out={};btc=markets.get('BTC',{});btc5=paper.ret(btc.get('price'),history_metric(hist,'BTC',now,5))
    for c in focus:
        m=markets.get(c);q=paper.quote(quotes.get(c),now);bar=candles.get(c);flow=flows.get(c)
        if not m or not q or not bar or not flow or not 0<=now-bar['closed_ts']<=180:continue
        oi5=paper.ret(m.get('oi_contracts'),history_metric(hist,c,now,5,'oi_contracts'))
        funding=q.get('funding');p=m['price']
        out[c]={**flow,'r3':paper.ret(p,history_metric(hist,c,now,3)),'r5':paper.ret(p,history_metric(hist,c,now,5)),'r15':bar.get('15m'),'r1':bar.get('1m'),'r60':bar.get('60m'),'ema5':bar.get('ema5'),'ema10':bar.get('ema10'),'ema30':bar.get('ema30'),'bid':q['bid'],'ask':q['ask'],'base_low_distance':paper.ret(p,bar.get('base_low')),'resistance_distance':paper.ret(bar.get('recent_high'),p),'lower_wick':bar.get('lower_wick'),'atr_pct':bar.get('atr_pct'),'support_distance':paper.ret(p,bar.get('recent_low')),'dip_pct':paper.ret(p,bar.get('recent_high')),'bounce_pct':paper.ret(p,bar.get('recent_low')),'rvol':bar.get('rvol'),'volume5':bar.get('volume5m'),'base_width':bar.get('base_width'),'distance':paper.ret(p,bar.get('base_high')),'wick':bar.get('wick'),'oi5':oi5,'funding':funding*100 if funding is not None else None,'btc5':btc5,'change24':m.get('change24_pct'),'turnover':m.get('turnover24_usdt'),'spread':q['spread'],'candle_fresh':0<=now-bar['closed_ts']<=180,'flow_fresh':True,'quote_fresh':True,'pump_rise_pct':bar.get('pump_rise_pct'),'pump_peak':bar.get('pump_peak'),'pump_age_min':(now-bar['pump_peak_ts'])/60 if bar.get('pump_peak_ts') else None,'pump_break_level':bar.get('pump_break_level'),'close_price':bar.get('close_price')}
        out[c].update({k:v for k,v in bar.items() if k.startswith('v13_')})
        if 'v13_asof' in out[c]:out[c]['v13_observed_at']=now
        peak=paper.pos(bar.get('pump_peak'))
        out[c]['pump_drawdown_pct']=(1-q['ask']/peak)*100 if peak else None
    return out



def watch_decisions(focus,markets,quotes,flows,candles,hist,now,*,flow_detail=None,candle_errors=None):
    flow_detail=flow_detail or {};candle_errors=candle_errors or {}
    gainers=sorted(markets,key=lambda c:markets[c].get('change24_pct') or 0,reverse=True)[:12]
    vel=movers(markets,hist,now)
    accelerators=sorted(vel,key=lambda c:((vel[c][0] or 0)+(vel[c][1] or 0),c),reverse=True)[:8]
    losers=sorted(markets,key=lambda c:markets[c].get('change24_pct') or 0)[:8]
    decliners=sorted(vel,key=lambda c:((vel[c][0] or 0)+(vel[c][1] or 0),c))[:8]
    reversals=sorted((c for c in vel if radar_alert(*vel[c],markets[c].get('change24_pct'))=='SAU PUMP — CHỜ SHORT'),key=lambda c:((vel[c][0] or 0)+(vel[c][1] or 0),c))[:8]
    out=[]
    # Focus plus both directions; keep within the bounded decision export.
    for c in dict.fromkeys(list(focus)+reversals+gainers[:8]+losers+accelerators[:6]+decliners[:6]):
        if c not in markets:continue
        m=markets[c];missing=[];r3,r5=vel.get(c,(None,None));status='Chờ xác nhận'
        if c not in focus:
            status='Ngoài trọng tâm'
            missing.append('GTGD 24h < 100.000 USDT' if (m.get('turnover24_usdt') or 0)<paper.MIN_TURNOVER_USDT else 'Chưa có suất phân tích chuyên sâu trong vòng này')
        else:
            if not paper.quote(quotes.get(c),now):missing.append('bid/ask mới')
            if not candles.get(c) or not 0<=now-candles[c]['closed_ts']<=180:missing.append(candle_errors.get(c) or ('Nến cuối cũ '+str(now-candles[c]['closed_ts'])+' giây' if c in candles else '65 nến 1M: đang chờ tải'))
            if not flows.get(c):missing.append(flow_detail.get(c,{}).get('reason','dòng lệnh 3M'))
            if r3 is None or r5 is None:missing.append('lịch sử ticker 3/5M')
        q=paper.quote(quotes.get(c),now)
        out.append({'coin':c,'status':status,'reason':'; '.join(missing) or 'Đang tính điều kiện','change24':m.get('change24_pct'),'turnover':m.get('turnover24_usdt'),'r3':r3,'r5':r5,'alert':radar_alert(r3,r5,m.get('change24_pct')),'observed_ts':now,'spread':q['spread'] if q else None})
    return out


def journal_tick(markets,candles,now):
    # The observation journal can contend with a dashboard or a large database.
    # Keep it off the order-management loop, and keep a single writer.
    tracker.tick(markets,now,source='worker')
    tracker.ingest_candles(markets,{('FUTURES',markets[c]['pair']):bar for c,bar in candles.items() if c in markets},now,source='worker')
    return tracker.priority_coins(now,limit=3)

class CandleScheduler:
    """Bounded multi-lane scheduler. Slow/erroring symbols cannot stall all others."""
    def __init__(self,clients):
        self.clients=clients;self.tasks={};self.next_due={};self.candles={};self.errors={}
    def poll(self,focus,meta,now,pool):
        for lane,(coin,future) in list(self.tasks.items()):
            if not future.done():continue
            try:
                bar=future.result()
                if not bar:raise CandleUnavailable('Nến: chưa đủ dữ liệu hợp lệ')
                self.candles[coin]=bar;self.errors.pop(coin,None);self.next_due[coin]=now+55
            except Exception as exc:
                reason=str(exc)[:140] if isinstance(exc,CandleUnavailable) else 'Nến: '+type(exc).__name__+' — '+str(exc)[:90]
                if self.errors.get(coin)!=reason:LOG.warning('Candle %s: %s',coin,reason)
                self.errors[coin]=reason;self.next_due[coin]=now+(45 if isinstance(exc,CandleUnavailable) else 20)
            del self.tasks[lane]
        # New and most overdue first. Never queue two requests for the same coin.
        busy={coin for coin,_ in self.tasks.values()}
        ready=sorted((c for c in focus if c in meta and c not in busy and self.next_due.get(c,0)<=now),key=lambda c:self.next_due.get(c,0))
        for lane,client in enumerate(self.clients):
            if lane in self.tasks or not ready:continue
            c=ready.pop(0);client.meta=dict(meta);self.tasks[lane]=(c,pool.submit(client.candle,c,now))
        # Keep cached confirmed bars only while useful, including recently rotated coins.
        for c,b in list(self.candles.items()):
            if now-b['closed_ts']>600:self.candles.pop(c,None)
        return self.candles

def run(once=False):
    stop=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:stop.set())
    folder=configured()
    sync_token=get_token()
    cloud_file=local_file()
    if cloud_file:sync_token=None  # one web transport at a time
    deadline=time.monotonic()+30
    with single_worker(paper.DB):
        if not paper.DB.exists() and folder and ((folder/NAME).exists() or (folder/'Survival100-previous.zip').exists()):
            result=restore(folder);LOG.info('Restored existing account backup: %s',result['ts'])
        if cloud_file:
            local=paper.read_snapshot()
            try:check_file_resume(cloud_file,local)
            except OSError:
                if local is None:raise RuntimeError("Cloud file unavailable; restore and verify account first.")
                LOG.warning("Cloud file unavailable; continue local ledger only and retry export.")
        elif sync_token:
            warning=check_resume(sync_token,paper.read_snapshot())
            if warning:LOG.warning(warning)
        # Once the existing local/remote account has been verified, archive and
        # initialize a separate $100 campaign exactly once. No network orders.
        account,archive,imported=prepare_v13(paper.DB)
        if archive:LOG.info('V13 campaign initialized; verified archive=%s; retained V13 research=%s',archive,imported)
        market=PublicMarket();candclients=[PublicMarket() for _ in range(CANDLE_WORKERS)];scheduler=CandleScheduler(candclients);governor=Capacity();quality=FocusQuality();stream=StreamFeed();stream.start()
        research=Research(paper.DB.parent/'gainers_v12.json');research_client=PublicMarket();research_task=None;research_due=0;research_state=research.status();
        local_guard=LocalGuard();hist=collections.deque(maxlen=100);candles={};focus=[];focus_since={};watch=[];watch_due=0;rest_due=0;focus_due=0;last_hist=0;last_view=0;last_backup=0;backup_due=0;last_track=0;rest_task=None;err=None;last_backup_error=None;sync_due=0;sync_task=None;last_sync=0;sync_error=None;journal_task=None;backup_task=None;extra=[]
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1+CANDLE_WORKERS) as pool, concurrent.futures.ThreadPoolExecutor(max_workers=1) as sync_pool, concurrent.futures.ThreadPoolExecutor(max_workers=1) as journal_pool, concurrent.futures.ThreadPoolExecutor(max_workers=1) as backup_pool, concurrent.futures.ThreadPoolExecutor(max_workers=1) as research_pool:
                while not stop.is_set():
                    now=int(time.time())
                    if rest_task and rest_task.done():
                        try:
                            observed_ts,observed_markets,_=rest_task.result();err=None
                            local_guard.observe(observed_ts,observed_markets)
                        except Exception as exc:err=f'{type(exc).__name__}: {str(exc)[:120]}';LOG.warning('REST data: %s',err)
                        rest_task=None
                    if now>=rest_due and rest_task is None:rest_task=pool.submit(market.refresh,now);rest_due=now+15
                    ws_markets,ws_quotes,flows,health=stream.snapshot(now)
                    rest_fresh=0<=now-market.rest_ts<=20 if market.rest_ts else False
                    markets=dict(market.rest_markets) if rest_fresh else {};quotes={c:q for c,q in market.rest_quotes.items() if paper.quote(q,now)} if rest_fresh else {}
                    for c,m in ws_markets.items():
                        # All-market WS may omit OI; use fresh REST/single ticker only, never old invented OI.
                        prior=markets.get(c,{});markets[c]={**m,'oi_contracts':m.get('oi_contracts') if m.get('oi_contracts') is not None else prior.get('oi_contracts'),'funding_pct':m.get('funding_pct') if m.get('funding_pct') is not None else prior.get('funding_pct')}
                    for c,q in ws_quotes.items():
                        if c not in quotes or q['ts']>=quotes[c]['ts']:quotes[c]=q
                    if markets and now-last_hist>=15:
                        hist.append((now,markets));last_hist=now
                    if journal_task is not None and journal_task.done():
                        try:extra=journal_task.result()
                        except Exception as exc:LOG.warning('V5 journal: %s',exc)
                        journal_task=None
                    if research_task is not None and research_task.done():
                        try:research_state=research_task.result()
                        except Exception as exc:
                            LOG.warning('MEXC daily research: %s',str(exc)[:120]);research_state={**research.status(),'state':'retry'};research_due=now+300
                        research_task=None
                    # Secondary task: one public candle request every 15s; never overlap critical market refresh with research start.
                    if not once and rest_fresh and market.rest_markets and research_task is None and now>=research_due and not err and health.get('ws'):
                        research_due=now+(300 if research_state.get('state') in ('complete','disk_low') else 15)
                        research_task=research_pool.submit(research.tick,research_client,dict(market.rest_markets),now)
                    pinned=paper.pending_coins()
                    if markets and (now>=focus_due or not focus):
                        quality.observe(now,focus=focus,since=focus_since,flows=flows,detail=health.get('flow_detail',{}),
                                        quotes={c:valid for c,q in quotes.items() if (valid:=paper.quote(q,now))},
                                        pinned=pinned,healthy=bool(health['ws'] and not health.get('ws_subscription_error') and not err))
                        old_focus=focus
                        focus=select_focus(markets,hist,now,pinned,focus,since=focus_since,priority=list(dict.fromkeys(research.priorities(now)+extra)),capacity=max(governor.limit,len(pinned)),quality=quality)
                        quality.record_rotation(old_focus,focus,pinned)
                        focus_since={c:focus_since.get(c,now) for c in focus};focus_due=now+60
                        watch_due=0
                    elif markets:
                        focus=list(dict.fromkeys(list(pinned)+focus))[:max(governor.limit,len(pinned))];focus_since={c:focus_since.get(c,now) for c in focus}
                    # Metrics from a removed coin must not contribute to the new capacity.
                    flows={c:f for c,f in flows.items() if c in focus}
                    health['flow_detail']={c:d for c,d in health.get('flow_detail',{}).items() if c in focus}
                    stream.set_focus(focus,market.meta)
                    candles=scheduler.poll(focus,market.meta,now,pool)
                    if markets and now-last_track>=15 and journal_task is None:
                        journal_task=journal_pool.submit(journal_tick,dict(markets),dict(candles),now);last_track=now
                    if backup_task is not None and backup_task.done():
                        try:last_backup=backup_task.result()['ts'];last_backup_error=None
                        except Exception as exc:last_backup_error=str(exc)[:180];LOG.warning('Backup: %s',last_backup_error)
                        backup_task=None
                    candidates=build_candidates(focus,markets,quotes,flows,candles,hist,now)
                    gainer_context=set(research.priorities(now))
                    for coin,x in candidates.items():x['gainer_context']=coin in gainer_context
                    if now>=watch_due:
                        watch=watch_decisions(focus,markets,quotes,flows,candles,hist,now,flow_detail=health.get('flow_detail'),candle_errors=scheduler.errors);watch_due=now+15
                    # If trades stream disconnected or no full snapshot, no new positions.
                    healthy=bool(markets and health['ws'] and len(hist)>=2 and market.meta_ts and now-market.meta_ts<7200)
                    if sync_task is not None and sync_task.done():
                        try:last_sync=sync_task.result();sync_error=None;LOG.info('Web snapshot synced')
                        except SyncError as exc:sync_error=str(exc);sync_due=max(sync_due,now+exc.retry);LOG.warning('Web sync: %s',sync_error)
                        except Exception as exc:sync_error='Lỗi đồng bộ ('+type(exc).__name__+'); kiểm tra worker.log';sync_due=max(sync_due,now+300);LOG.warning('Web sync failed (%s): %s',type(exc).__name__,str(exc)[:160])
                        sync_task=None
                    changes=[m['change24_pct'] for m in markets.values() if paper.n(m.get('change24_pct')) is not None and (m.get('turnover24_usdt') or 0)>=paper.MIN_TURNOVER_USDT]
                    breadth=sum(v<0 for v in changes)/len(changes) if changes else None
                    telemetry={**health,'down_breadth':breadth,'market_regime':('BEAR' if breadth>=.65 else 'BULL' if breadth<=.35 else 'MIXED') if breadth is not None else 'UNKNOWN','collector_revision':COLLECTOR_REVISION,'flow_ready':len(flows),'fresh_candles':sum(c in candles and 0<=now-candles[c]['closed_ts']<=180 for c in focus),'full_features':sum(paper.complete_numeric(v) for v in candidates.values()),'rest_age':now-market.rest_ts if market.rest_ts else None,'rest_error':err,'universe':len(markets),'focus_coins':focus,'complete_features':len(candidates),'backup_folder_configured':bool(folder),'last_backup':last_backup or None,'backup_error':last_backup_error,'host':os.environ.get('COMPUTERNAME','local'),'web_sync_enabled':bool(sync_token or cloud_file),'web_sync_method':'cloudfile' if cloud_file else 'github' if sync_token else None,'web_sync_last':last_sync or None,'web_sync_error':sync_error}
                    usable_flow=sum(f.get('flow_trades',0)>=20 and f.get('flow_usdt',0)>=1500 and
                                    bool((q:=paper.quote(quotes.get(c),now)) and q['spread']<=paper.SPREAD_MAX_PCT)
                                    for c,f in flows.items())
                    previous_limit=governor.limit
                    governor.update(now,focus=len(focus),flow=usable_flow,candles=telemetry['fresh_candles'],
                                    full=telemetry['full_features'],ws=healthy,rest_error=err,
                                    subscription_error=health.get('ws_subscription_error'),
                                    reconnects=health.get('ws_reconnects',0),pinned=len(pinned),liquidity_rotation=True)
                    if governor.limit!=previous_limit:
                        focus_due=0
                        LOG.info('Research capacity %s -> %s: %s',previous_limit,governor.limit,governor.reason)
                    rejects=collections.Counter()
                    for d in health.get('flow_detail',{}).values():rejects.update(d.get('rejects',{}))
                    telemetry.update(engine_revision=ENGINE_REVISION, diagnostics_revision=DIAGNOSTICS_REVISION,
                                     sampling_revision=0 if (paper.DB.parent/'wide-sampling-off.flag').exists() else SAMPLING_REVISION, daily_research=research_state,
                                     v13_guard=local_guard.summary(now),v13_ready=sum('v13_asof' in x for x in candidates.values()),
                                     flow_rejects=dict(rejects),quality_ready=usable_flow,
                                     quality_cooling=len(quality.cooldown),quality_rotations=quality.rotations,
                                     focus_limit=governor.limit,pending_limit=governor.pending_limit(),
                                     capacity_reason=governor.reason)
                    a=paper.step(quotes,candidates,now,feed=telemetry,allow_new=healthy,watch=watch,adaptive=True,
                                 research_limit=governor.pending_limit())
                    if now-last_view>=15:
                        last_view=now
                        try:
                            paper.write_snapshot(now=now)
                        except OSError as exc:
                            # SQLite has already committed. A nonessential JSON export
                            # must not kill the worker or prevent web sync/backup.
                            LOG.warning('Local snapshot export failed; will retry: %s',exc)
                        LOG.info('equity %.4f cash %.4f positions %s market %s flow %s/%s candles %s features %s WS reconnects %s',a['equity'],a['cash'],len(a['positions']),len(markets),len(flows),len(focus),telemetry['fresh_candles'],len(candidates),health.get('ws_reconnects',0))
                    if folder and now>=backup_due and backup_task is None:
                        backup_due=now+(INTERVAL if sync_token or cloud_file else 300)
                        backup_task=backup_pool.submit(make_backup,folder)
                    if (sync_token or cloud_file) and sync_task is None and now>=sync_due:
                        sync_due=now+(CLOUD_INTERVAL if cloud_file else INTERVAL)
                        sync_task=sync_pool.submit(publish_latest_file,cloud_file) if cloud_file else sync_pool.submit(publish_latest,sync_token)
                    if once and (market.rest_ts or err or time.monotonic()>=deadline):break
                    stop.wait(2)
        finally:
            stream.close();market.close();research_client.close()
            for client in candclients:client.close()


def main():
    p=argparse.ArgumentParser();p.add_argument('--once',action='store_true');args=p.parse_args()
    paper.DB.parent.mkdir(parents=True,exist_ok=True)
    handler=RotatingFileHandler(paper.DB.parent/'worker.log',maxBytes=2_000_000,backupCount=3,encoding='utf-8')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',handlers=[handler,logging.StreamHandler()]);run(args.once)

if __name__=='__main__':main()

