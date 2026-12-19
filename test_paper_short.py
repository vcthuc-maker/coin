"""Synthetic paper-only regression checks, not historical performance."""
import tempfile, unittest
from unittest.mock import patch
from pathlib import Path
import paper_survival as p
from paper_worker import select_focus,watch_decisions
from paper_market import MAX_FOCUS
from paper_sync import public_snapshot,encode,decode,TAG
from test_paper_survival import q,features,T

def bearish(**kw):
    base=features(r1=-.20,r3=-.6,r5=-1.1,r15=-1.2,r60=-1.5,ema5=100.2,ema10=100.5,ema30=101.,ask=100.05,base_low_distance=-.5,resistance_distance=.6,lower_wick=.15,change24=-6,buy_share=.35,cvd_ratio=-.3,buy_usdt60=250,sell_usdt60=800,prev_sell_usdt60=650,prev_buy_usdt60=250,btc5=-.3)
    base.update(kw)
    return base

class TestShort(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'ledger.db'
    def tearDown(self):self.tmp.cleanup()
    def step(self,t,price=100,x=None,quotes=True):
        x=dict(bearish() if x is None else x);x['flow_window_ts']=t//5*5-5
        return p.step({'A':q(t,price)} if quotes else {},{'A':x},t,path=self.path,adaptive=False)
    def enter(self):
        a=self.step(T);self.assertEqual(a['positions'],{})
        a=self.step(T+2);position=a['positions']['A'];self.assertEqual(position['side'],'SHORT')
        self.assertLess(position['entry'],100);self.assertGreater(position['mark'],100);self.assertLess(a['cash'],100);self.assertLess(a['equity'],100)
        return a
    def test_setup_and_panic(self):
        self.assertEqual(p.evaluate_candidate(bearish())[:2],(100,'breakdown'))
        self.assertEqual(p.evaluate_candidate(bearish(base_low_distance=.5))[1],'predump')
        self.assertIsNone(p.evaluate_candidate(bearish(r5=-8))[0])
        self.assertIn('PANIC',p.evaluate_candidate(bearish(r5=-8))[2])
        for x in [bearish(lower_wick=.9),bearish(flow_fresh=False),bearish(btc5=.8),bearish(base_low_distance=-4),bearish(buy_share=None)]:
            self.assertIsNone(p.evaluate_candidate(x)[0])
    def test_short_profit_and_flow_exit(self):
        a=self.enter();n=a['positions']['A']['notional'];self.assertLessEqual(n,25)
        a=self.step(T+10,96);self.assertIn('A',a['positions']);self.assertGreater(a['equity'],100)
        for t in (T+15,T+20,T+25,T+30):a=self.step(t,96,bearish(buy_usdt60=900,sell_usdt60=50))
        self.assertFalse(a['positions']);snap=p.read_snapshot(self.path,T+30);trade=snap['trades'][0]
        self.assertGreater(trade['net_usdt'],0);self.assertGreater(trade['exit'],96);self.assertGreater(trade['fee_out'],0);self.assertEqual(snap['side_stats']['SHORT']['wins'],1)
        self.assertAlmostEqual(a['cash'],100+trade['net_usdt'])
        pub=public_snapshot(snap,now=T+30)
        with patch('paper_sync.time.time',return_value=T+30):roundtrip=decode({'tag_name':TAG,'prerelease':True,'draft':False,'body':encode(pub)})
        self.assertEqual(roundtrip['trades'][0]['side'],'SHORT');self.assertEqual(roundtrip['side_stats']['SHORT']['closed'],1)
    def test_adverse_price_stop(self):
        self.enter();a=self.step(T+10,104);self.assertFalse(a['positions'])
        trade=p.read_snapshot(self.path,T+10)['trades'][0]
        self.assertGreater(trade['exit'],104);self.assertLess(trade['net_usdt'],0);self.assertAlmostEqual(a['cash'],100+trade['net_usdt'])
    def test_gap_limited_collateral_no_credit(self):
        a=self.enter();reserved=a['positions']['A']['notional']+a['positions']['A']['fee_in']
        a=self.step(T+10,400);self.assertFalse(a['positions']);self.assertAlmostEqual(a['cash'],100-reserved)
    def test_missing_or_reversing_flow_never_enters(self):
        self.step(T);a=self.step(T+2,x=bearish(prev_sell_usdt60=None));self.assertFalse(a['positions'])
        self.assertEqual(p.read_snapshot(self.path,T+2)['forecasts'][0]['status'],'missed_entry')
    def test_panic_diagnostic_only(self):
        a=self.step(T,x=bearish(r3=-5));self.assertFalse(a['positions'])
        self.assertTrue(a['decisions'][0]['status'].startswith('PANIC SELL'))
        self.assertFalse(p.read_snapshot(self.path,T)['forecasts'])
    def test_restart_and_stale_quote(self):
        a=self.enter();b=self.step(T+2);self.assertEqual(a['cash'],b['cash'])
        c=self.step(T+50,quotes=False);self.assertFalse(c['equity_complete']);self.assertEqual(c['positions']['A']['side'],'SHORT')
        self.assertEqual(p.read_snapshot(self.path,T+50)['forecast_counts']['missing_gap'],1)
    def test_funding_side(self):
        qq=p.quote(q(T),T);qq['funding']=-.001
        self.assertEqual(p.debit_rate(qq,'SHORT'),.001);self.assertEqual(p.debit_rate(qq,'LONG'),p.FUNDING_FLOOR_PER_HOUR)
    def test_focus_both_sides(self):
        markets={f'C{i}':{'price':100.,'turnover24_usdt':2e6,'change24_pct':float(i-20)} for i in range(40)}
        focus=select_focus(markets,[],T,['C5'],[])
        self.assertEqual(len(focus),MAX_FOCUS);self.assertIn('C5',focus);self.assertIn('C39',focus);self.assertIn('C0',focus)
        audit=watch_decisions(focus,markets,{}, {}, {}, [],T)
        self.assertTrue(any(r['coin']=='C0' for r in audit))
    def test_no_short_reentry_without_cooldown(self):
        self.enter();self.step(T+10,104);a=self.step(T+20);self.assertFalse(a['positions'])
        self.assertEqual(len(p.read_snapshot(self.path,T+20)['forecasts']),1)
