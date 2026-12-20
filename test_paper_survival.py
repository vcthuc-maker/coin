import tempfile,unittest,sqlite3,json,concurrent.futures
import httpx
from pathlib import Path
from unittest.mock import patch
from paper_survival import step as _production_step,read_snapshot,score_candidate,START,permission,calibration,connect,MAX_DD,MAX_PENDING,evaluate_candidate,STRATEGY_VERSION,save_forecast,MIN_TURNOVER_USDT
from paper_market import FlowBuffer,parse_ticker,candle_features,MAX_FOCUS,PublicMarket,CandleUnavailable
from paper_worker import select_focus,watch_decisions,CandleScheduler,FOCUS_DWELL
from paper_backup import make_backup,restore
T=1800000000

def step(*args,**kwargs):
    return _production_step(*args,adaptive=False,**kwargs)  # legacy execution regression only

def q(t,p=100,spread=.0005):return {'bid':p,'ask':p*(1+spread),'ts':t,'funding':.0001,'size':.01,'step':1.,'minimum':1.}
def features(**kw):return {'flow_window_ts':T-5,'buy_usdt60':800.,'prev_buy_usdt60':650.,'prev_sell_usdt60':250.,'sell_usdt60':250.,'flow_trades60':20,'prev_flow_trades60':20,'ema5':99.5,'ema10':99.,'ema30':98.5,'bid':100.,'r1':.25,'r3':.6,'r5':1.1,'r15':1.2,'r60':1.5,'atr_pct':.25,'support_distance':.4,'rvol':3.,'volume5':9000,'base_width':2.,'distance':.2,'wick':.15,'buy_share':.65,'cvd_ratio':.3,'flow_usdt':10000,'flow_seconds':180,'flow_trades':50,'oi5':1.,'funding':.01,'btc5':.3,'change24':3.,'turnover':2000000,'spread':.05,'candle_fresh':True,'flow_fresh':True,'quote_fresh':True,**kw}

class TestPaper(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.dir=Path(self.tmp.name);self.path=self.dir/'paper.sqlite3'
    def tearDown(self):self.tmp.cleanup()
    def step(self,t,p=100,feat=None,allow=True):
        feat=dict(features() if feat is None else feat);feat['flow_window_ts']=t//5*5-5
        return step({'A':q(t,p)}, {'A':feat},t,path=self.path,allow_new=allow)
    def test_snapshot_retries_windows_permission_error(self):
        from paper_survival import write_snapshot
        self.step(T)
        target=self.dir/'latest.json'
        target.write_text('{"old":true}',encoding='utf-8')
        real_replace=Path.replace
        attempts=[]
        def temporarily_locked(source,dest):
            attempts.append(source)
            self.assertEqual(json.loads(target.read_text(encoding='utf-8')),{'old':True})
            if len(attempts)<3:raise PermissionError(13,'File in use')
            return real_replace(source,dest)
        with patch.object(Path,'replace',temporarily_locked),patch('paper_survival.time.sleep') as sleep:
            snap=write_snapshot(self.path,target,T)
        self.assertEqual(len(attempts),3)
        self.assertEqual(sleep.call_count,2)
        self.assertEqual(json.loads(target.read_text(encoding='utf-8')),snap)
        self.assertEqual(list(self.dir.glob('*.tmp')),[])

    def test_snapshot_persistent_lock_preserves_last_good_json_and_ledger(self):
        from paper_survival import write_snapshot
        self.step(T)
        target=self.dir/'latest.json'
        first=write_snapshot(self.path,target,T)
        self.step(T+2)
        with patch.object(Path,'replace',side_effect=PermissionError(13,'File in use')),patch('paper_survival.time.sleep') as sleep:
            with self.assertRaises(PermissionError):
                write_snapshot(self.path,target,T+2)
        self.assertEqual(sleep.call_count,5)
        self.assertEqual(json.loads(target.read_text(encoding='utf-8')),first)
        self.assertEqual(read_snapshot(self.path,T+2)['ts'],T+2)
        self.assertEqual(list(self.dir.glob('*.tmp')),[])
        snap=write_snapshot(self.path,target,T+2)
        self.assertEqual(json.loads(target.read_text(encoding='utf-8')),snap)

    def test_no_data_no_entry(self):
        a=step({}, {}, T,path=self.path,allow_new=False);self.assertEqual(a['equity'],100);self.assertEqual(a['positions'],{})
    def test_required_data(self):
        self.assertIsNone(score_candidate(features(buy_share=None))[0]);self.assertIsNone(score_candidate(features(flow_fresh=False))[0]);self.assertIsNone(score_candidate(features(spread=.5))[0]);self.assertEqual(score_candidate(features())[0],100)
    def test_no_fill_on_signal_quote_and_stop_gap_actual(self):
        a=self.step(T);self.assertFalse(a['positions']);a=self.step(T+2);self.assertTrue(a['positions']);entry=a['positions']['A']['entry'];self.assertGreater(entry,100)
        a=self.step(T+10,95);self.assertFalse(a['positions']);self.assertLess(a['equity'],100);r=read_snapshot(self.path,T+10)['trades'][0];self.assertLess(r['exit'],95);self.assertLess(r['net_usdt'],0);self.assertGreater(r['fee_in']+r['fee_out'],0)
    def test_target_profit_net_fees(self):
        self.step(T);self.step(T+2);a=self.step(T+10,104);self.assertIn('A',a['positions'])
        for t in (T+15,T+20,T+25,T+30):a=self.step(t,104,features(buy_usdt60=50,sell_usdt60=800))
        self.assertGreater(a['cash'],100);self.assertEqual(a['closed'],1);self.assertEqual(a['positions'],{});self.assertGreater(a['realized'],0)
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
    def test_atr_stop_and_smaller_budget(self):
        from paper_survival import exit_policy,size_position,initial,quote,EXPLORE_RISK
        low=exit_policy(features(atr_pct=.1),'prepump')
        high=exit_policy(features(atr_pct=2),'prepump')
        self.assertEqual(low['stop'],.012);self.assertEqual(high['stop'],.020)
        a=initial();qq=quote(q(T),T)
        low_size=size_position(a,qq,'Tập thử rủi ro thấp',low['stop'])[1]
        high_size=size_position(a,qq,'Tập thử rủi ro thấp',high['stop'])[1]
        self.assertLess(high_size,low_size)
        self.assertLessEqual(high_size*high['stop'],100*EXPLORE_RISK)
        self.step(T,feat=features(atr_pct=1));a=self.step(T+2,feat=features(atr_pct=1))
        self.assertEqual(a['positions']['A']['exit_policy']['stop'],.02)
        a=self.step(T+10,98.8,features(atr_pct=.1))
        self.assertIn('A',a['positions']);self.assertEqual(a['positions']['A']['exit_policy']['stop'],.02)
        a=self.step(T+20,97.9,features(atr_pct=2));self.assertFalse(a['positions'])
    def test_longer_hold_requires_fresh_trend_and_has_hard_limit(self):
        from paper_survival import HOLD_POLICY
        self.step(T);self.step(T+2)
        # Flat observed price, synthetic intact indicators; exercise engine, not performance.
        a=self.step(T+45*60);self.assertIn('A',a['positions'])
        a=self.step(T+2+HOLD_POLICY['prepump'][0]);self.assertIn('A',a['positions'])
        a=self.step(T+2+HOLD_POLICY['prepump'][1]);self.assertIn('A',a['positions'])
        a=self.step(T+4+HOLD_POLICY['prepump'][1],feat=features(buy_usdt60=400,prev_buy_usdt60=450,sell_usdt60=400))
        self.assertFalse(a['positions']);self.assertIn('Hết thời gian',read_snapshot(self.path)['trades'][0]['exit_reason'])
    def test_extension_refused_without_fresh_flow(self):
        self.step(T);self.step(T+2)
        a=self.step(T+3602,feat=features(flow_fresh=False));self.assertIn('A',a['positions'])
        a=self.step(T+3632,feat=features(flow_fresh=False))
        self.assertFalse(a['positions'])
        self.assertIn('Dữ liệu xác nhận thiếu',read_snapshot(self.path)['trades'][0]['exit_reason'])
    def test_recovery_one_retry_wait_and_new_confirmation(self):
        self.step(T);self.step(T+2);self.step(T+10,98)
        a=self.step(T+100,99);self.assertFalse(a['positions'])
        self.assertEqual(len(read_snapshot(self.path)['forecasts']),1)
        a=self.step(T+310,99,features(r1=.01));self.assertFalse(a['positions'])
        self.assertEqual(len(read_snapshot(self.path)['forecasts']),1)
        self.step(T+320,99);a=self.step(T+322,99)
        self.assertIn('A',a['positions']);self.assertTrue(a['positions']['A']['reentry_of'])
        a=self.step(T+330,97);self.assertFalse(a['positions'])
        self.step(T+640,99);a=self.step(T+642,99)
        self.assertFalse(a['positions']);self.assertEqual(len(read_snapshot(self.path)['forecasts']),2)
    def test_no_entry_if_confirmation_fades_next_quote(self):
        self.step(T);a=self.step(T+2,feat=features(r1=-.6))
        self.assertFalse(a['positions']);self.assertEqual(read_snapshot(self.path)['forecasts'][0]['status'],'missed_entry')
    def test_post_exit_observation_no_backfill_no_change_ledger(self):
        self.step(T);self.step(T+2);a=self.step(T+10,98)
        before=a['realized'];t=T+10
        step({'A':q(t+900,105)},{},t+900,path=self.path)
        step({'A':q(t+1800+61,106)},{},t+1800+61,path=self.path)
        step({'A':q(t+3600,102)},{},t+3600,path=self.path)
        snap=read_snapshot(self.path,t+3600);post=snap['trades'][0]['post_exit']
        self.assertIn('15',post['points']);self.assertNotIn('30',post['points']);self.assertIn('60',post['points'])
        self.assertGreater(post['points']['15']['exit_pct'],0);self.assertGreater(post['max_gap'],40)
        self.assertEqual(snap['account']['realized'],before);self.assertEqual(snap['account']['closed'],1)
    def test_multitimeframe_gate(self):
        self.assertIsNone(score_candidate(features(r1=-.4))[0])
        self.assertIsNone(score_candidate(features(r60=-1.1))[0])
        self.assertIsNone(score_candidate(features(atr_pct=None))[0])
        self.assertIsNone(score_candidate(features(support_distance=-.3))[0])
    def test_reentry_not_counted_as_independent_calibration(self):
        with connect(self.path) as db:
            f={'id':'a','coin':'A','signal_ts':T-500,'status':'target','model':'survival-v1','strategy':'prepump','strategy_version':STRATEGY_VERSION,'score':100,'completed_at':T-50,'return_pct':2.3}
            save_forecast(db,f);save_forecast(db,{**f,'id':'b','reentry_of':'a'})
            self.assertEqual(calibration(db,100,T,'prepump')['n'],1)
    def test_legacy_position_keeps_old_stop(self):
        from paper_survival import load_account,save_account
        self.step(T);self.step(T+2,feat=features(atr_pct=2))
        with connect(self.path) as db:
            a=load_account(db);a['positions']['A'].pop('exit_policy');a['positions']['A']['strategy_version']=4;save_account(db,a)
        a=self.step(T+10,98.7);self.assertFalse(a['positions'])
    def test_atr_closed_bars_no_lookahead(self):
        raw={'time':[T-65*60+i*60 for i in range(66)],'open':[100]*66,'high':[101]*66,'low':[99]*66,'close':[100]*66,'amount':[1000]*66}
        raw['high'][-1]=10000
        result=candle_features(raw,T);self.assertAlmostEqual(result['atr_pct'],2.)
        self.assertEqual(result['closed_ts'],T)
    def test_icnt_like_pullback_and_target_cross_hold(self):
        # Synthetic normalized prices: NOT a replay of historical ICNT quotes.
        self.step(T);self.step(T+2)
        a=self.step(T+10,102);self.assertIn('A',a['positions'])
        a=self.step(T+15,101.0);self.assertIn('A',a['positions'])
        a=self.step(T+20,104);self.assertIn('A',a['positions'])
        self.assertEqual(a['positions']['A']['hold_state']['state'],'strong')
        self.assertEqual(read_snapshot(self.path)['forecasts'][0]['status'],'open')
        # A transient weak window resets when buying recovers.
        a=self.step(T+25,103.8,features(buy_usdt60=300,prev_buy_usdt60=800))
        self.assertIn('A',a['positions'])
        a=self.step(T+30,104.1);self.assertNotIn('weak_since',a['positions']['A'])
        self.assertEqual(a['closed'],0)
    def test_confirmed_buy_contraction_and_forecast_match(self):
        self.step(T);self.step(T+2);self.step(T+10,102)
        weak=features(buy_usdt60=300,prev_buy_usdt60=800,sell_usdt60=200)
        for offset in (15,16,17,20,25):
            a=self.step(T+offset,102,weak);self.assertIn('A',a['positions'])
        a=self.step(T+30,102,weak);self.assertNotIn('A',a['positions'])
        r=read_snapshot(self.path);self.assertIn('GTGD mua',r['trades'][0]['exit_reason'])
        self.assertEqual(r['forecasts'][0]['status'],'flow_exit')
        self.assertAlmostEqual(r['trades'][0]['net_pct'],r['forecasts'][0]['return_pct'],places=5)
    def test_selling_confirmed_even_without_target_hit(self):
        self.step(T);self.step(T+2)
        weak=features(buy_usdt60=200,sell_usdt60=800,buy_share=.42,cvd_ratio=-.16,r3=-.4)
        for offset in (5,10,15,20):a=self.step(T+offset,100.1,weak)
        self.assertFalse(a['positions']);self.assertIn('Bán chủ động',read_snapshot(self.path)['trades'][0]['exit_reason'])
    def test_profit_guard_overrides_strong_buying(self):
        self.step(T);self.step(T+2);a=self.step(T+10,106)
        self.assertIn('A',a['positions'])
        a=self.step(T+15,102)
        self.assertFalse(a['positions']);self.assertIn('Bảo vệ lợi nhuận',read_snapshot(self.path)['trades'][0]['exit_reason'])
    def test_legacy_v93_keeps_target_after_update(self):
        from paper_survival import load_account,save_account
        self.step(T);self.step(T+2)
        with connect(self.path) as db:
            a=load_account(db);p=a['positions']['A'];p['strategy_version']=5;p['exit_policy'].pop('trend_follow');save_account(db,a)
        a=self.step(T+10,104);self.assertFalse(a['positions']);self.assertIn('Đạt mục tiêu',read_snapshot(self.path)['trades'][0]['exit_reason'])
    def test_no_signal_on_unconfirmed_or_missing_buy_flow(self):
        a=self.step(T,feat=features(buy_usdt60=50,sell_usdt60=1000))
        self.assertEqual(a['decisions'][0]['status'],'Chờ dòng mua xác nhận')
        self.assertFalse(read_snapshot(self.path)['forecasts'])
        a=self.step(T+5,feat=features(flow_trades60=0))
        self.assertFalse(read_snapshot(self.path)['forecasts'])
    def test_completed_flow_windows_do_not_count_current_bucket(self):
        b=FlowBuffer();b.reset(T)
        # observed samples in two complete windows + excluded recent bucket
        for i,t,side,v in ((1,T+90,1,2),(2,T+150,1,4),(3,T+155,2,1),(4,T+179,1,100)):
            b.add({'i':str(i),'p':100,'v':v,'T':side,'M':2,'t':t*1000},1,t)
        m=b.metrics(T+180)
        self.assertEqual(m['flow_window_ts'],T+175)
        self.assertEqual(m['prev_buy_usdt60'],200)
        self.assertEqual(m['buy_usdt60'],400)
        self.assertEqual(m['sell_usdt60'],100)
    def test_weak_confirmation_requires_distinct_recent_windows(self):
        from paper_survival import exit_policy,exit_decision
        r={'exit_policy':exit_policy(features(),'pump'),'peak_net':.012}
        x=features(buy_usdt60=100,prev_buy_usdt60=800,flow_window_ts=T)
        for t in range(T,T+16):
            status,_=exit_decision(r,.008,60,x,now=t)
            self.assertIsNone(status)
        self.assertEqual(r['hold_state']['state'],'weak')
        # Old evidence is too stale, so earlier weak sequence cannot close.
        status,_=exit_decision(r,.008,90,{**x,'flow_window_ts':T+30},now=T+30)
        self.assertIsNone(status)
    def test_strong_trend_exit_stop_still_overrides(self):
        self.step(T);self.step(T+2)
        a=self.step(T+10,97.0);self.assertFalse(a['positions'])
        self.assertIn('Cắt lỗ',read_snapshot(self.path)['trades'][0]['exit_reason'])
    def test_drawdown_lock_no_new(self):
        self.step(T);self.step(T+2);a=self.step(T+10,5);self.assertTrue(a['halt']);self.assertFalse(a['positions']);self.assertGreaterEqual(a['cash'],0)

if __name__=='__main__':unittest.main()

