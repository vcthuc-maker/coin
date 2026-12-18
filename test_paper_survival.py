import tempfile,unittest,sqlite3,json,concurrent.futures
import httpx
from pathlib import Path
from unittest.mock import patch
from paper_survival import step,read_snapshot,score_candidate,START,permission,calibration,connect,MAX_DD,MAX_PENDING,evaluate_candidate,STRATEGY_VERSION,save_forecast,MIN_TURNOVER_USDT
from paper_market import FlowBuffer,parse_ticker,candle_features,MAX_FOCUS,PublicMarket,CandleUnavailable
from paper_worker import select_focus,watch_decisions,CandleScheduler,FOCUS_DWELL
from paper_backup import make_backup,restore
T=1800000000

def q(t,p=100,spread=.0005):return {'bid':p,'ask':p*(1+spread),'ts':t,'funding':.0001,'size':.01,'step':1.,'minimum':1.}
def features(**kw):return {'r3':.6,'r5':1.1,'r15':1.2,'rvol':3.,'volume5':9000,'base_width':2.,'distance':.2,'wick':.15,'buy_share':.65,'cvd_ratio':.3,'flow_usdt':10000,'flow_seconds':180,'flow_trades':50,'oi5':1.,'funding':.01,'btc5':.3,'change24':3.,'turnover':2000000,'spread':.05,'candle_fresh':True,'flow_fresh':True,'quote_fresh':True,**kw}

class TestPaper(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.dir=Path(self.tmp.name);self.path=self.dir/'paper.sqlite3'
    def tearDown(self):self.tmp.cleanup()
    def step(self,t,p=100,feat=None,allow=True):return step({'A':q(t,p)}, {'A':features() if feat is None else feat},t,path=self.path,allow_new=allow)
    def test_no_data_no_entry(self):
        a=step({}, {}, T,path=self.path,allow_new=False);self.assertEqual(a['equity'],100);self.assertEqual(a['positions'],{})
    def test_required_data(self):
        self.assertIsNone(score_candidate(features(buy_share=None))[0]);self.assertIsNone(score_candidate(features(flow_fresh=False))[0]);self.assertIsNone(score_candidate(features(spread=.5))[0]);self.assertEqual(score_candidate(features())[0],100)
    def test_no_fill_on_signal_quote_and_stop_gap_actual(self):
        a=self.step(T);self.assertFalse(a['positions']);a=self.step(T+2);self.assertTrue(a['positions']);entry=a['positions']['A']['entry'];self.assertGreater(entry,100)
        a=self.step(T+10,95);self.assertFalse(a['positions']);self.assertLess(a['equity'],100);r=read_snapshot(self.path,T+10)['trades'][0];self.assertLess(r['exit'],95);self.assertLess(r['net_usdt'],0);self.assertGreater(r['fee_in']+r['fee_out'],0)
    def test_target_profit_net_fees(self):
        self.step(T);self.step(T+2);a=self.step(T+10,104);self.assertGreater(a['cash'],100);self.assertEqual(a['closed'],1);self.assertEqual(a['positions'],{});self.assertGreater(a['realized'],0)
    def test_restart_no_reset_and_duplicate_step(self):
        self.step(T);a=self.step(T+2);b=step({}, {}, T+2,path=self.path);self.assertEqual(a['cash'],b['cash']);self.assertEqual(read_snapshot(self.path,T+3)['account']['positions']['A']['id'],a['positions']['A']['id'])
    def test_gap_forecast_censored_and_position_stale(self):
        self.step(T);self.step(T+2);a=step({}, {}, T+80,path=self.path,allow_new=False);self.assertFalse(a['equity_complete']);self.assertEqual(len(a['positions']),1);self.assertEqual(read_snapshot(self.path,T+80)['forecast_counts']['missing_gap'],1)
    def test_no_new_orders_when_unhealthy(self):
        self.step(T);a=self.step(T+2,allow=False);self.assertFalse(a['positions']);self.assertEqual(read_snapshot(self.path,T+2)['forecasts'][0]['status'],'open')
    def test_missed_entry_price_jump(self):
        self.step(T);a=self.step(T+2,102);self.assertFalse(a['positions']);self.assertEqual(read_snapshot(self.path,T+2)['forecasts'][0]['status'],'missed_entry')
    def test_backup_restore_identical_account_refuses_overwrite(self):
        self.step(T);a=self.step(T+2);folder=self.dir/'sync';make_backup(folder,paper=self.path,tracker=self.dir/'absent');dest=self.dir/'new'/'paper.sqlite3';restore(folder,paper=dest,tracker=self.dir/'new'/'tracker.sqlite3');b=read_snapshot(dest,T+2)['account'];self.assertEqual(a,b)
        with self.assertRaises(RuntimeError):restore(folder,paper=dest,tracker=self.dir/'new'/'tracker.sqlite3')
    def test_backup_restore_closes_every_connection(self):
        # Retain references so GC cannot hide unclosed handles on Linux.
        self.step(T);folder=self.dir/'sync';dest=self.dir/'restored'/'paper.sqlite3'
        captured=[];real_connect=sqlite3.connect
        def tracked(*args,**kwargs):
            db=real_connect(*args,**kwargs);captured.append(db);return db
        with patch('paper_backup.sqlite3.connect',side_effect=tracked):
            make_backup(folder,paper=self.path,tracker=self.dir/'absent')
            restore(folder,paper=dest,tracker=self.dir/'missing-tracker')
        self.assertGreaterEqual(len(captured),3)
        for db in captured:
            with self.assertRaises(sqlite3.ProgrammingError):db.execute('SELECT 1')
    def test_calibration_unknown_not_fake_probability(self):
        self.step(T)
        with connect(self.path) as db:cal=calibration(db,100,T+1)
        self.assertIsNone(cal['rate']);self.assertEqual(cal['n'],0);self.assertEqual(permission(100,cal),'Tập thử rủi ro thấp');self.assertIsNone(permission(80,cal))
    def test_flow_dedup_self_trade_and_contract_size(self):
        b=FlowBuffer();b.reset(T);event={'i':'1','p':100,'v':2,'T':1,'M':2,'t':(T+181)*1000};b.add(event,.1,T+181);b.add(event,.1,T+181);b.add({**event,'i':'2','T':2,'M':1},.1,T+181);v=b.metrics(T+181);self.assertEqual(v['flow_usdt'],20);self.assertEqual(v['flow_trades'],1);self.assertIsNone(b.metrics(T+220));b.reset(T+220);self.assertIsNone(b.metrics(T+221))
    def test_quote_without_real_bidask_and_timestamp_not_fill(self):
        meta={'A':{'symbol':'A_USDT','size':.1,'step':1,'minimum':1}};r={'symbol':'A_USDT','lastPrice':100,'amount24':1000000,'riseFallRate':.03,'bid1':99,'ask1':100}
        self.assertIsNone(parse_ticker(r,meta,T)[2]);self.assertIsNotNone(parse_ticker({**r,'timestamp':T*1000,'holdVol':100},meta,T)[2]);self.assertIsNone(parse_ticker({**r,'timestamp':(T-100)*1000},meta,T))
    def test_four_setups_and_no_24h_cap(self):
        self.assertEqual(evaluate_candidate(features())[1],'prepump')
        self.assertEqual(evaluate_candidate(features(change24=60.64,r3=1.2,r5=2.9,r15=5))[1],'pump')
        self.assertEqual(evaluate_candidate(features(change24=55.33,r3=.3,r5=.55,r15=1.1))[1],'continuation')
        self.assertEqual(evaluate_candidate(features(change24=19,r3=.5,r5=.05,r15=.9,dip_pct=-1.3,bounce_pct=.9,distance=-.4))[1],'recovery')
        self.assertIsNone(evaluate_candidate(features(change24=60,r3=5,r5=9))[0])
        self.assertIsNone(evaluate_candidate(features(change24=60,flow_seconds=90))[0])
        self.assertEqual(permission(85,{'n':0}),'Tập thử rủi ro thấp')
    def test_high_gainer_paper_ledger_and_diagnostics(self):
        feat=features(change24=60.64,r3=1.2,r5=2.9,r15=5)
        watch=[{'coin':'A','change24':60.64,'status':'Chờ','reason':'Kiểm tra'},{'coin':'B','status':'Ngoài trọng tâm','reason':'Chưa có suất'}]
        a=step({'A':q(T)},{'A':feat},T,path=self.path,watch=watch)
        self.assertEqual(a['strategy_version'],STRATEGY_VERSION);self.assertEqual(a['candidates'][0]['strategy'],'pump')
        self.assertFalse(a['positions']);self.assertEqual(a['decisions'][1]['coin'],'B')
        a=step({'A':q(T+2)},{'A':feat},T+2,path=self.path,watch=watch)
        self.assertEqual(a['positions']['A']['strategy'],'pump');self.assertLessEqual(a['positions']['A']['notional'],25)
        v=read_snapshot(self.path,T+2);self.assertEqual(v['forecasts'][0]['entry_decision'],'Đã mở giả lập');self.assertTrue(v['decision_log']);self.assertEqual(v['strategy_stats'][0]['strategy'],'pump')
    def test_legacy_calibration_not_reused(self):
        with connect(self.path) as db:
            for i in range(30):
                save_forecast(db,{'id':str(i),'coin':'A','signal_ts':T-100-i,'status':'target','model':'survival-v1','strategy':'prepump','strategy_version':3,'score':100,'completed_at':T-10,'return_pct':2.2})
            self.assertEqual(calibration(db,100,T,'pump')['n'],0)
            self.assertEqual(calibration(db,100,T,'prepump')['n'],0)
    def test_focus_includes_gainers_keeps_pinned_and_warmup(self):
        markets={f'COIN{i}':{'price':100,'turnover24_usdt':2000000,'change24_pct':i/3} for i in range(40)}
        markets['O']={'price':100,'turnover24_usdt':10000000,'change24_pct':60.64}
        markets['BLESS']={'price':100,'turnover24_usdt':20000000,'change24_pct':55.33}
        markets['SMALL']={'price':100,'turnover24_usdt':10000,'change24_pct':100}
        focus=select_focus(markets,[],T,['COIN0'],[])
        self.assertEqual(len(focus),MAX_FOCUS);self.assertIn('COIN0',focus);self.assertIn('O',focus);self.assertIn('BLESS',focus);self.assertNotIn('SMALL',focus)
        again=select_focus(markets,[],T+60,['COIN0'],focus,since=dict.fromkeys(focus,T))
        self.assertEqual(set(again),set(focus))
        audit=watch_decisions(focus,markets,{}, {}, {}, [], T)
        self.assertTrue(any(x['coin']=='O' and 'dòng lệnh' in x['reason'] for x in audit))
        self.assertTrue(any(x['coin']=='SMALL' and '100.000' in x['reason'] for x in audit))
    def test_idless_public_trade_is_accepted_without_double_count(self):
        b=FlowBuffer();b.reset(T)
        e={'p':100,'v':2,'T':1,'O':1,'M':2,'t':(T+181)*1000+1}
        b.add(e,.1,T+181);b.add(e,.1,T+181)
        b.add({**e,'t':e['t']+1,'T':2},.1,T+181)
        b.add({**e,'t':e['t']+2,'M':1},.1,T+181)
        m=b.metrics(T+181)
        self.assertEqual(m['flow_trades'],2);self.assertEqual(m['flow_idless'],2)
        self.assertEqual(m['flow_usdt'],40);self.assertEqual(m['cvd_ratio'],0)
        self.assertEqual(b.status(T+181)['duplicates'],1)
        self.assertEqual(b.status(T+181)['rejected'],1)
        self.assertIn('giây trước',b.status(T+202)['reason'])
        self.assertIsNone(b.metrics(T+202))
    def test_candle_rejection_is_explicit(self):
        with self.assertRaisesRegex(CandleUnavailable,'thiếu trường'):candle_features({},T,explain=True)
        raw={k:[] for k in ('time','open','high','low','close','amount')}
        with self.assertRaisesRegex(CandleUnavailable,'0/65'):candle_features(raw,T,explain=True)
        self.assertIsNone(candle_features(raw,T))
    def test_public_rest_retries_timeout_without_ssl_bypass(self):
        market=object.__new__(PublicMarket);calls=[]
        def respond(req):
            calls.append(req)
            if len(calls)==1:raise httpx.ConnectTimeout('simulated handshake timeout',request=req)
            return httpx.Response(200,json={'success':True,'data':{'ok':1}})
        market.http=httpx.Client(base_url='https://api.mexc.com',transport=httpx.MockTransport(respond))
        try:
            with patch('paper_market.reserve_request'),patch('paper_market.time.sleep'):
                self.assertEqual(market.get('/api/v1/contract/ticker'),{'ok':1})
            self.assertEqual(len(calls),2)
        finally:market.close()
    def test_candle_two_lanes_slow_request_does_not_block_other(self):
        class Client:
            def candle(self,c,t):raise AssertionError('fake pool does not execute')
        class Pool:
            def __init__(self):self.jobs={}
            def submit(self,fun,c,t):
                fut=concurrent.futures.Future();self.jobs[c]=fut;return fut
        pool=Pool();s=CandleScheduler([Client(),Client()]);meta={c:{} for c in 'ABC'}
        s.poll(['A','B','C'],meta,T,pool);self.assertEqual(set(pool.jobs),{'A','B'})
        pool.jobs['B'].set_result({'closed_ts':T})
        s.poll(['A','B','C'],meta,T+2,pool);self.assertIn('C',pool.jobs);self.assertIn('B',s.candles)
        pool.jobs['C'].set_exception(CandleUnavailable('Nến: 40/65'))
        s.poll(['A','B','C'],meta,T+4,pool);self.assertIn('40/65',s.errors['C']);self.assertNotIn('A',s.errors)
    def test_focus_rotation_staggered_after_dwell(self):
        markets={f'C{i}':{'price':100,'turnover24_usdt':2000000,'change24_pct':float(i)} for i in range(40)}
        old=list(markets)[:MAX_FOCUS]
        next_focus=select_focus(markets,[],T+FOCUS_DWELL,['C0'],old,since=dict.fromkeys(old,T))
        self.assertEqual(len(next_focus),MAX_FOCUS);self.assertIn('C0',next_focus)
        self.assertLessEqual(len(set(next_focus)-set(old)),3)
    def test_turnover_100k_boundary_and_star_like_case(self):
        self.assertEqual(MIN_TURNOVER_USDT,100000)
        self.assertIsNone(score_candidate(features(turnover=99999))[0])
        self.assertEqual(score_candidate(features(turnover=100000))[0],90)
        markets={'STAR':{'price':.04018,'turnover24_usdt':132152,'change24_pct':25.76},
                 'LOW':{'price':1,'turnover24_usdt':99999,'change24_pct':40}}
        focus=select_focus(markets,[],T,[],[])
        self.assertIn('STAR',focus);self.assertNotIn('LOW',focus)
        watch=watch_decisions(focus,markets,{}, {}, {}, [], T)
        self.assertTrue(any(x['coin']=='LOW' and '100.000' in x['reason'] for x in watch))
        # Synthetic complete features test the new gate, not historical STAR performance.
        feat=features(turnover=132152,change24=25.76,r3=.3,r5=.55,r15=1.1)
        score,strategy,_=evaluate_candidate(feat)
        self.assertEqual(strategy,'continuation');self.assertEqual(score,90)
        a=step({'STAR':q(T)},{'STAR':feat},T,path=self.path)
        self.assertFalse(a['positions'])
        a=step({'STAR':q(T+2)},{'STAR':feat},T+2,path=self.path)
        self.assertIn('STAR',a['positions'])
        self.assertLessEqual(a['positions']['STAR']['notional'],25)
    def test_drawdown_lock_no_new(self):
        self.step(T);self.step(T+2);a=self.step(T+10,5);self.assertTrue(a['halt']);self.assertFalse(a['positions']);self.assertGreaterEqual(a['cash'],0)

if __name__=='__main__':unittest.main()
