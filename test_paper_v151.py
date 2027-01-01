"""Forward-only diagnostics: no new entries, no altered baseline or risk policy."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import paper_survival as p
import paper_flow_study as study
import paper_sync as sync
from test_paper_survival import q, features, T


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'account.sqlite3'
        self.feed={'engine_revision':17,'market_regime':'BULL'}
    def tearDown(self):
        self.temp.cleanup()
    def tick(self,t,price=100.,weak=False,missing=False):
        x=features(flow_window_ts=t//5*5-5,v13_asof=T-60,v13_observed_at=t,v13_trend=1)
        if weak:x.update(buy_usdt60=50.,sell_usdt60=800.,buy_share=.3,cvd_ratio=-.4)
        return p.step({'A':q(t,price)},{} if missing else {'A':x},t,path=self.path,feed=self.feed)
    def get(self,t):
        snap=p.read_snapshot(self.path,t)
        return snap,snap['account']['feed']['flow_study']
    def enter(self):
        self.tick(T);self.tick(T+2)
    def test_matched_forward_delays_and_no_new_ledger_rows(self):
        self.enter()
        for s in range(5,66,5):self.tick(T+s,100+s*.005,weak=True)
        snap,r=self.get(T+65)
        self.assertEqual(r['total'],1)
        self.assertEqual(r['baseline']['measured'],1)
        self.assertEqual(r['baseline']['mean_hold_s'],18)
        self.assertEqual(r['variants']['30']['paired'],1)
        self.assertEqual(r['variants']['45']['paired'],1)
        self.assertEqual(r['variants']['60']['paired'],1)
        self.assertGreater(r['variants']['60']['delta_mean_pct'],0)
        self.assertEqual(snap['account']['cash'],100.)
        self.assertEqual(snap['account']['positions'],{})
        self.assertEqual(snap['trades'],[])
        self.assertEqual(len(snap['forecasts']),1)
        self.assertEqual(snap['forecasts'][0]['status'],'flow_exit')
        self.assertAlmostEqual(r['baseline']['mean_net_pct'],snap['forecasts'][0]['return_pct'])
        with p.connect(self.path) as db:
            state=study._get(db,snap['forecasts'][0]['id'])
            self.assertEqual([state['variants'][str(s)]['hold_s'] for s in study.ALTERNATIVES],[33,48,63])
        # Adaptive samples stay limited to the original forecast.
        self.assertEqual(snap['forecast_counts'],{'flow_exit':1})
    def test_hard_stop_not_delayed(self):
        self.enter();self.tick(T+5,95.,weak=True)
        snap,r=self.get(T+5)
        self.assertEqual(snap['forecasts'][0]['status'],'stop')
        for sec in study.ALTERNATIVES:
            self.assertEqual(r['variants'][str(sec)]['paired'],1)
            self.assertAlmostEqual(r['variants'][str(sec)]['delta_mean_pct'],0.)
    def test_missing_flow_censors_only_variants(self):
        self.enter();self.tick(T+5,missing=True)
        for s in range(10,26,5):self.tick(T+s,weak=True)
        snap,r=self.get(T+25)
        self.assertEqual(r['baseline']['measured'],1)
        for m in r['variants'].values():
            self.assertEqual(m['paired'],0);self.assertEqual(m['censored'],1)
        self.assertEqual(snap['forecasts'][0]['status'],'flow_exit')
    def test_gap_no_invented_result(self):
        self.enter()
        p.step({}, {},T+60,path=self.path,feed=self.feed)
        snap,r=self.get(T+60)
        self.assertEqual(snap['forecasts'][0]['status'],'missing_gap')
        self.assertEqual(r['baseline']['measured'],0)
        self.assertTrue(all(v['censored']==1 and v['paired']==0 for v in r['variants'].values()))
    def test_short_post_checkpoints_and_missing(self):
        with p.connect(self.path) as db:
            f={'id':'short','coin':'A','side':'SHORT','strategy':'breakdown','entry':100.,'entry_ts':T,
               'last_ts':T,'qty':1.,'notional':100.,'fee_in':.05,'funding_usdt':0.,'fund_rate':0.,
               'exit_policy':p.exit_policy(features(),'breakdown',v15=True),'status':'open'}
            study.start(db,f,p.quote(q(T),T))
            f.update(status='flow_exit',return_pct=-.1)
            study.finish(db,f,p.quote(q(T+20),T+20))
            study.advance(db,{'A':q(T+80,99.)},{},T+80)
            r=study.report(db,T+80)
            self.assertEqual(r['post']['1']['favorable'],1)
            self.assertEqual(r['post']['1']['measured'],1)
            self.assertAlmostEqual(r['post']['1']['mean_pct'],1.)
            study.advance(db,{'A':q(T+300,98.)},{},T+300)
            self.assertEqual(study.report(db,T+300)['post']['3']['missing'],1)
            study.advance(db,{}, {},T+1000)
            self.assertEqual(study.report(db,T+1000)['post']['15']['missing'],1)
    def test_public_report_valid_and_no_arbitrary_fields(self):
        self.enter();self.tick(T+5,95.,weak=True)
        snap,_=self.get(T+5)
        snap['account']['feed']['flow_study']['secret']='DO-NOT-SHARE'
        snap['account']['feed']['filter_report']['reasons']['private-path']=4
        view=sync.public_snapshot(snap,now=T+5)
        with patch('paper_sync.time.time',return_value=T+5):sync.validate(view)
        body=sync.encode(view)
        self.assertNotIn('DO-NOT-SHARE',body);self.assertNotIn('private-path',body)
        self.assertIn('flow_study',view['account']['feed'])
        bad=copy.deepcopy(view);bad['account']['feed']['flow_study']['variants']['30']['paired']=100
        with patch('paper_sync.time.time',return_value=T+5),self.assertRaises(ValueError):sync.validate(bad)
    def test_filter_codes_multi_and_ambiguity(self):
        self.assertEqual(study.decision_codes({'status':'Không đạt','reason':'RVOL 5M < 1,3; Mua chủ động < 54%'}),{'rvol','flow_direction'})
        self.assertEqual(study.decision_codes({'status':'Không đạt','reason':'SHORT chưa đủ thanh khoản, dòng lệnh, OI hoặc dữ liệu hợp lệ'}),{'short_group'})
        self.assertEqual(study.decision_codes({'status':'Ngoài trọng tâm','reason':'GTGD 24h < 100.000 USDT'}),{'turnover'})


if __name__=='__main__':unittest.main()
