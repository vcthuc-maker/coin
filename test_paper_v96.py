"""Regression tests using synthetic quotes, not proof of return."""
from pathlib import Path
import tempfile, unittest
import paper_survival as p
from paper_worker import select_focus,watch_decisions
from paper_market import MAX_FOCUS
from test_paper_survival import q,features,T
from test_paper_short import bearish

class CostAndEntry(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'ledger.db'
    def tearDown(self):self.tmp.cleanup()
    def step(self,t,x=None,spread=.0005,price=100,coin='A',watch=None):
        x=dict(features() if x is None else x);x['flow_window_ts']=t//5*5-5
        return p.step({coin:q(t,price,spread)},{coin:x},t,path=self.path,watch=watch,adaptive=False)
    def test_adaptive_spread_both_sides_and_cap(self):
        self.assertAlmostEqual(p.spread_limit(features()),.20)
        long=features(atr_pct=.8,spread=.35)
        short=bearish(atr_pct=.8,spread=.35)
        self.assertAlmostEqual(p.spread_limit(long),.5)
        self.assertIsNotNone(p.evaluate_long(long)[0])
        self.assertIsNotNone(p.evaluate_short(short)[0])
        self.assertIsNone(p.evaluate_long(features(atr_pct=.8,spread=3.5))[0])
        self.assertIsNone(p.evaluate_short(bearish(atr_pct=.8,spread=3.5))[0])
        for atr in (.1,.25,.4,.8,3):
            x=features(atr_pct=atr)
            self.assertLessEqual(p.spread_limit(x)+100*(2*p.FEE+2*p.SLIP),100*p.COST_STOP_FRACTION*p.risk_stop(x,'LONG')+1e-9)
    def test_spread_at_fill_widens_rejects(self):
        x=features(atr_pct=.8,spread=.35)
        self.step(T,x,spread=.0035)
        a=self.step(T+2,x,spread=.008)
        self.assertFalse(a['positions'])
        self.assertEqual(p.read_snapshot(self.path)['forecasts'][0]['status'],'missed_entry')
    def test_adaptive_quote_fill_and_fields(self):
        x=features(atr_pct=.8,spread=.35)
        self.step(T,x,spread=.0035)
        a=self.step(T+2,x,spread=.0035)
        self.assertIn('A',a['positions'])
        record=a['positions']['A']
        self.assertGreater(record['entry_spread_pct'],.2)
        self.assertLessEqual(record['entry_spread_pct'],record['spread_limit_pct'])
        self.step(T+10,x,spread=.0035,price=95)
        snap=p.read_snapshot(self.path)
        self.assertEqual(snap['trade_report'][0]['closed'],1)
        self.assertLess(snap['trade_report'][0]['net_usdt'],0)
        self.assertIn('exit_spread_pct',snap['trades'][0])
    def test_two_windows_and_strong_symmetry(self):
        x=features(prev_sell_usdt60=900,prev_buy_usdt60=650)
        self.assertEqual(p.entry_flow_trend(x,T)[0],'neutral')
        a=self.step(T,x)
        self.assertFalse(a['positions']);self.assertFalse(p.read_snapshot(self.path)['forecasts'])
        self.assertEqual(p.entry_flow_trend(bearish(prev_buy_usdt60=900),T,'SHORT')[0],'neutral')
        self.assertEqual(p.entry_flow_trend(features(),T)[0],'strong')
    def test_profit_guard_upgraded_and_legacy(self):
        r={'side':'LONG','exit_policy':p.exit_policy(features(),'prepump'),'peak_net':.019}
        x=features(flow_window_ts=T)
        self.assertEqual(p.exit_decision(r,.002,30,x,now=T)[0],'protect')
        old={**r,'exit_policy':{k:v for k,v in r['exit_policy'].items() if k!='profit_guard_v96'}}
        self.assertIsNone(p.exit_decision(old,.002,30,x,now=T)[0])
    def test_pause_after_losses_forecast_continues(self):
        with p.connect(self.path) as db:
            for i in range(3):
                db.execute('INSERT INTO trades VALUES (?,?,?)',(str(i),T-10-i,p.dumps({'coin':f'X{i}','net_usdt':-.1,'closed_at':T-10-i,'exit_reason':'Cắt lỗ'})))
        self.step(T)
        a=self.step(T+2)
        self.assertFalse(a['positions'])
        self.assertGreater(a['loss_pause_seconds'],0)
        self.assertIn('Tạm nghỉ',p.read_snapshot(self.path)['forecasts'][0]['entry_decision'])
        with p.connect(self.path) as db:self.assertEqual(p.loss_pause(db,T+p.LOSS_PAUSE),0)
    def test_alert_spread_blocked_and_priority_without_losing_pinned(self):
        markets={f'C{i}':{'price':100.,'turnover24_usdt':2e6,'change24_pct':0.} for i in range(MAX_FOCUS)}
        markets['CLAWDE']={'price':104.,'turnover24_usdt':134977.,'change24_pct':48.1}
        hist=[(T-180,{c:{**m,'price':100.} for c,m in markets.items()}),(T-300,{c:{**m,'price':100.} for c,m in markets.items()})]
        old=[c for c in markets if c!='CLAWDE']
        focus=select_focus(markets,hist,T,['C0'],old,since=dict.fromkeys(old,T-240))
        self.assertIn('CLAWDE',focus);self.assertIn('C0',focus);self.assertEqual(len(focus),MAX_FOCUS)
        watch=watch_decisions(focus,markets,{'CLAWDE':q(T,104,.035)}, {},{},hist,T)
        alert=next(r for r in watch if r['coin']=='CLAWDE')
        self.assertEqual(alert['alert'],'TĂNG TỐC MỚI');self.assertGreater(alert['spread'],3)
        a=self.step(T,features(atr_pct=1.,spread=3.5),spread=.035,coin='CLAWDE',watch=watch)
        self.assertFalse(a['positions'])
        self.assertTrue(next(r for r in a['decisions'] if r['coin']=='CLAWDE')['alert'])

if __name__=='__main__':unittest.main()
