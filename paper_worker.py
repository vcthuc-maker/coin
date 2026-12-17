"""Independent runner: public data -> V5 tracker -> Survival100 paper ledger.
Run on one active machine only; web dashboards are read-only for the paper account.
"""
from __future__ import annotations
import argparse, collections, concurrent.futures, contextlib, logging, os, signal, threading, time
from logging.handlers import RotatingFileHandler
from pathlib import Path
import continuous_tracker as tracker
import paper_survival as paper
from paper_market import PublicMarket,StreamFeed,MAX_FOCUS
from paper_backup import configured,make_backup,restore,NAME
from paper_sync import get_token,publish_latest,check_resume,SyncError,INTERVAL
from paper_cloudfile import local_file,publish_latest_file,check_file_resume,INTERVAL as CLOUD_INTERVAL

LOG=logging.getLogger('survival100')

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


def select_focus(markets,hist,now,pinned,old):
    pool=[c for c,m in markets.items() if tracker.crypto_candidate(c) and (m.get('turnover24_usdt') or 0)>=500000 and -8<=(m.get('change24_pct') or 0)<=15]
    def score(c):
        row=markets[c];p=row['price'];r=paper.ret(p,history_metric(hist,c,now,3));r5=paper.ret(p,history_metric(hist,c,now,5));return (max(0,r or 0)+max(0,r5 or 0),row.get('turnover24_usdt') or 0,c)
    ranked=sorted(pool,key=score,reverse=True)
    # Pin open positions/forward observations; rotate exploration after 5m only.
    result=list(dict.fromkeys(c for c in pinned+old[:2] if c in markets))[:MAX_FOCUS]
    core=max(0,MAX_FOCUS-2-len(result));result+= [c for c in ranked if c not in result][:core]
    remaining=sorted(c for c in pool if c not in result)
    if remaining:
        offset=(now//300*2)%len(remaining);result+=(remaining[offset:]+remaining[:offset])[:MAX_FOCUS-len(result)]
    return result


def build_candidates(focus,markets,quotes,flows,candles,hist,now):
    out={};btc=markets.get('BTC',{});btc5=paper.ret(btc.get('price'),history_metric(hist,'BTC',now,5))
    for c in focus:
        m=markets.get(c);q=paper.quote(quotes.get(c),now);bar=candles.get(c);flow=flows.get(c)
        if not m or not q or not bar or not flow:continue
        oi5=paper.ret(m.get('oi_contracts'),history_metric(hist,c,now,5,'oi_contracts'))
        funding=q.get('funding');p=m['price']
        out[c]={**flow,'r3':paper.ret(p,history_metric(hist,c,now,3)),'r5':paper.ret(p,history_metric(hist,c,now,5)),'r15':bar.get('15m'),'rvol':bar.get('rvol'),'volume5':bar.get('volume5m'),'base_width':bar.get('base_width'),'distance':paper.ret(p,bar.get('base_high')),'wick':bar.get('wick'),'oi5':oi5,'funding':funding*100 if funding is not None else None,'btc5':btc5,'change24':m.get('change24_pct'),'turnover':m.get('turnover24_usdt'),'spread':q['spread'],'candle_fresh':0<=now-bar['closed_ts']<=180,'flow_fresh':True,'quote_fresh':True}
    return out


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
        market=PublicMarket();candclient=PublicMarket();stream=StreamFeed();stream.start()
        hist=collections.deque(maxlen=100);candles={};focus=[];rest_due=0;focus_due=0;detail_due=0;last_hist=0;last_view=0;last_backup=0;backup_due=0;last_track=0;rest_task=None;bar_task=None;bar_key=None;bar_queue=[];err=None;last_backup_error=None;sync_due=0;sync_task=None;last_sync=0;sync_error=None
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool, concurrent.futures.ThreadPoolExecutor(max_workers=1) as sync_pool:
                while not stop.is_set():
                    now=int(time.time())
                    if rest_task and rest_task.done():
                        try:rest_task.result();err=None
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
                    if markets and now-last_track>=15:
                        try:tracker.tick(markets,now,source='worker');last_track=now
                        except Exception as exc:LOG.warning('V5 journal: %s',exc)
                    pinned=paper.pending_coins()
                    if markets and (now>=focus_due or not focus):
                        try:extra=tracker.priority_coins(now,limit=3)
                        except Exception:extra=[]
                        focus=select_focus(markets,hist,now,pinned+extra,focus);focus_due=now+300
                    elif markets:
                        focus=list(dict.fromkeys([c for c in pinned if c in markets]+focus))[:MAX_FOCUS]
                    stream.set_focus(focus,market.meta)
                    if bar_task and bar_task.done():
                        try:
                            bar=bar_task.result()
                            if bar:candles[bar_key]=bar
                        except Exception as exc:LOG.warning('Candle %s: %s',bar_key,str(exc)[:100])
                        bar_task=None
                    if now>=detail_due and focus:
                        bar_queue=list(focus);detail_due=now+60
                    if bar_queue and bar_task is None:
                        bar_key=bar_queue.pop(0);candclient.meta=dict(market.meta)
                        if bar_key in candclient.meta:bar_task=pool.submit(candclient.candle,bar_key,now)
                    if markets and now-last_view>=15:
                        try:tracker.ingest_candles(markets,{('FUTURES',markets[c]['pair']):bar for c,bar in candles.items() if c in markets},now,source='worker')
                        except Exception as exc:LOG.warning('V5 candle journal: %s',exc)
                    candidates=build_candidates(focus,markets,quotes,flows,candles,hist,now)
                    # If trades stream disconnected or no full snapshot, no new positions.
                    healthy=bool(markets and health['ws'] and len(hist)>=2 and market.meta_ts and now-market.meta_ts<7200)
                    if sync_task is not None and sync_task.done():
                        try:last_sync=sync_task.result();sync_error=None;LOG.info('Web snapshot synced')
                        except SyncError as exc:sync_error=str(exc);sync_due=max(sync_due,now+exc.retry);LOG.warning('Web sync: %s',sync_error)
                        except Exception:sync_error='Lỗi đồng bộ không xác định';sync_due=max(sync_due,now+300);LOG.warning('Web sync failed')
                        sync_task=None
                    telemetry={**health,'rest_age':now-market.rest_ts if market.rest_ts else None,'rest_error':err,'universe':len(markets),'focus_coins':focus,'complete_features':len(candidates),'backup_folder_configured':bool(folder),'last_backup':last_backup or None,'backup_error':last_backup_error,'host':os.environ.get('COMPUTERNAME','local'),'web_sync_enabled':bool(sync_token or cloud_file),'web_sync_method':'cloudfile' if cloud_file else 'github' if sync_token else None,'web_sync_last':last_sync or None,'web_sync_error':sync_error}
                    a=paper.step(quotes,candidates,now,feed=telemetry,allow_new=healthy)
                    if now-last_view>=15:
                        paper.write_snapshot(now=now);last_view=now;LOG.info('equity %.4f cash %.4f positions %s market %s flow %s',a['equity'],a['cash'],len(a['positions']),len(markets),len(flows))
                    if folder and now>=backup_due:
                        backup_due=now+(INTERVAL if sync_token or cloud_file else 300)
                        try:make_backup(folder);last_backup=now;last_backup_error=None
                        except Exception as exc:last_backup_error=str(exc)[:180];LOG.warning('Backup: %s',last_backup_error)
                    if (sync_token or cloud_file) and sync_task is None and now>=sync_due:
                        sync_due=now+(CLOUD_INTERVAL if cloud_file else INTERVAL)
                        sync_task=sync_pool.submit(publish_latest_file,cloud_file) if cloud_file else sync_pool.submit(publish_latest,sync_token)
                    if once and (market.rest_ts or err or time.monotonic()>=deadline):break
                    stop.wait(2)
        finally:stream.close();market.close();candclient.close()


def main():
    p=argparse.ArgumentParser();p.add_argument('--once',action='store_true');args=p.parse_args()
    paper.DB.parent.mkdir(parents=True,exist_ok=True)
    handler=RotatingFileHandler(paper.DB.parent/'worker.log',maxBytes=2_000_000,backupCount=3,encoding='utf-8')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',handlers=[handler,logging.StreamHandler()]);run(args.once)

if __name__=='__main__':main()
