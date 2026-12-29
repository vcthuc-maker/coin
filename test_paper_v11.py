"""V11 deterministic regression fixtures, not measured market performance."""
import tempfile, time, unittest
from pathlib import Path
from paper_capacity import Capacity, MAX_FOCUS
from paper_worker import select_focus
import paper_survival as p
import paper_adaptive as adaptive
from paper_research import evaluate, outcome, STEP, LOOKBACK, HORIZON, parse
from paper_sync import public_snapshot, encode, validate
from test_paper_survival import features, q
from test_paper_v10 import insert, KEY

class CapacityTests(unittest.TestCase):
    def test_ramp_and_degrade(self):
        c=Capacity()
        def tick(t,good=True,pinned=0):
            return c.update(t,focus=c.limit,flow=c.limit if good else 0,
                            candles=c.limit,full=c.limit if good else 0,ws=good,
                            rest_error=None,subscription_error=None,reconnects=0,pinned=pinned)
        self.assertEqual(tick(100),24)
        self.assertEqual(tick(200),24)
        self.assertEqual(tick(520),32)
        self.assertEqual(tick(940),40)
        self.assertEqual(c.pending_limit(),20)
        self.assertEqual(tick(1360,False,35),35)
        self.assertEqual(tick(1780,False,0),27)
        self.assertEqual(tick(2200,False,0),19)
        self.assertEqual(tick(2620,False,0),18)
        self.assertEqual(c.pending_limit(),10)

    def test_capacity_pins_and_focus_bounds(self):
        markets={f'C{i}':{'price':100,'turnover24_usdt':2e6,'change24_pct':i-30} for i in range(60)}
        pinned=[f'C{i}' for i in range(23)]
        focus=select_focus(markets,[],100,pinned,[],capacity=24)
        self.assertEqual(len(focus),24)
        self.assertTrue(set(pinned)<=set(focus))
        self.assertEqual(len(select_focus(markets,[],100,[],[],capacity=100)),MAX_FOCUS)

class LiveRegression(unittest.TestCase):
    def setUp(self):
        self.t=int(time.time())-120
        self.dir=tempfile.TemporaryDirectory()
        self.path=Path(self.dir.name)/'paper.db'
    def tearDown(self):self.dir.cleanup()
    def test_expand_research_only_and_preserve_capital(self):
        t=self.t
        cand={f'C{i}':features(flow_window_ts=t//5*5-5) for i in range(25)}
        quotes={c:q(t) for c in cand}
        feed={'market_regime':'BULL','engine_revision':11,'focus_limit':40,'capacity_reason':'test','host':'PRIVATE'}
        a=p.step(quotes,cand,t,path=self.path,feed=feed,research_limit=20)
        self.assertEqual(a['feed']['pending_active'],20)
        self.assertEqual(a['feed']['pending_limit'],20)
        self.assertEqual(a['cash'],100)
        self.assertFalse(a['positions'])
        self.assertEqual(a['feed']['decision_counts']['Đủ số tín hiệu đang kiểm chứng'],5)
        self.assertEqual(p.read_snapshot(self.path,t)['forecast_counts']['queued'],20)
        snap=public_snapshot(p.read_snapshot(self.path,t),now=t)
        self.assertEqual(snap['account']['feed']['pending_active'],20)
        self.assertNotIn('PRIVATE',encode(snap))
        validate(snap)
        self.assertEqual(snap['account']['feed']['research_24h']['signals'],20)
        # Capacity reduction must not cancel existing forecasts.
        a=p.step({}, {}, t+1,path=self.path,feed=feed,research_limit=8)
        self.assertEqual(a['feed']['pending_active'],20)

    def test_preserve_23_legacy_v10_samples(self):
        start=self.t-10*86400
        with p.connect(self.path) as db:
            a=p.initial();a['adaptive']=adaptive.fresh_state(start-1)
            a['cash']=99.23;a['equity']=99.23;p.save_account(db,a)
            insert(db,start,[1.5]*10+[-.8]*12+[0])
        a=p.step({}, {},self.t,path=self.path,feed={'engine_revision':11,'market_regime':'BULL'},research_limit=20)
        self.assertEqual(a['cash'],99.23)
        self.assertEqual(a['adaptive']['groups'][KEY]['training_profiles']['standard']['n'],23)
        self.assertEqual(a['adaptive']['groups'][KEY]['stage'],'collect')
        self.assertFalse(a['positions'])
        snap=p.read_snapshot(self.path,self.t)
        row=next(r for r in snap['strategy_stats'] if r['strategy_version']==10 and r['strategy']=='prepump')
        self.assertEqual((row['measured'],row['positive'],row['negative'],row['flat']), (23,10,12,1))
        self.assertGreater(row['pf'],0)
        self.assertEqual(snap['forecast_counts']['flow_exit'],23)
        self.assertEqual(row['loss_by_exit'],{'flow_exit':12})

class ProxyResearchTests(unittest.TestCase):
    def test_stop_first_and_gap_price(self):
        result=outcome([(100,104,97,102,1)],'LONG')
        self.assertEqual(result[1],'stop');self.assertAlmostEqual(result[0],-2)
        result=outcome([(100,101,99,100,1),(95,98,94,96,1)],'LONG')
        self.assertEqual(result[1],'stop');self.assertAlmostEqual(result[0],-5.5)
        self.assertEqual(outcome([(100,103,96,98,1)],'SHORT')[1],'stop')
    def test_time_split_gap_and_baseline(self):
        start=0;end=300*200
        bars={t:(100,100.1,99.9,100,10) for t in range(start,end,STEP)}
        data=evaluate({'A':bars},start,end)
        self.assertEqual(data['kind'],'ohlcv_proxy_only')
        train=next(r for r in data['results'] if r['period']=='train' and r['side']=='LONG' and r['profile']=='baseline')
        hold=next(r for r in data['results'] if r['period']=='holdout' and r['side']=='LONG' and r['profile']=='baseline')
        self.assertGreater(train['samples'],0);self.assertGreater(hold['samples'],0)
        self.assertEqual(hold['win_pct'],0)
        self.assertEqual(hold['mean_net_pct'],-.5)
        bars.pop(LOOKBACK*STEP)
        missing=evaluate({'A':bars},start,end)['coverage']['A']['missing_windows']
        self.assertGreater(missing,0)
    def test_closed_bars_only(self):
        data={k:[0,300] if k=='time' else [100,100] for k in ('time','open','high','low','close','amount')}
        self.assertEqual(list(parse(data,300)),[0])

if __name__=='__main__':unittest.main()
