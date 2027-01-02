"""Synthetic tests for expanded, forward-only MEXC paper sampling."""
import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import paper_adaptive as a
import paper_survival as p
import paper_sync as sync
from test_paper_survival import T, features, q
from test_paper_v14 import examples, H
from test_paper_short import bearish
from test_paper_v10 import KEY

PROFILE='v152_momentum'
FEED={'engine_revision':17,'diagnostics_revision':1,'sampling_revision':1,'market_regime':'BULL'}

def widened(t,**kw):
    return features(**{'flow_window_ts':t//5*5-5,'rvol':1.1,'flow_usdt':1000,'flow_trades':12,**kw})

def cohort(start,good=True):
    for r in examples(start,good=good,engine=17):
        labels=[a.WIDE_BASE]+([PROFILE] if 'v13_momentum' in r['adaptive_profiles'] else [])
        yield {**r,'sampling_revision':1,'wide_entry':True,'adaptive_profiles':labels}

class V152Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'ledger.sqlite3'
    def tearDown(self):self.tmp.cleanup()
    def tick(self,t,x=None,price=100,feed=FEED):
        return p.step({'A':q(t,price)},{'A':widened(t) if x is None else x},t,path=self.path,feed=feed)
    def test_expanded_forward_fill_no_funds_until_verified(self):
        self.assertIsNone(p.evaluate_candidate(widened(T))[0])
        self.assertGreaterEqual(p.wide_candidate(widened(T),T)[0],50)
        self.tick(T)
        self.assertEqual(p.read_snapshot(self.path,T)['forecasts'][0]['status'],'queued')
        self.tick(T+2)
        s=p.read_snapshot(self.path,T+2);f=s['forecasts'][0]
        self.assertTrue(f['wide_entry']);self.assertEqual(f['status'],'open')
        self.assertIn(PROFILE,f['adaptive_profiles']);self.assertNotIn('standard',f['adaptive_profiles'])
        self.assertFalse(f['paper_opened']);self.assertEqual(s['account']['cash'],100.)
        self.tick(T+5,price=95)
        s=p.read_snapshot(self.path,T+5)
        self.assertEqual(s['forecasts'][0]['status'],'stop')
        self.assertEqual(s['account']['feed']['wide_24h']['negative'],1)
        self.assertEqual(s['account']['cash'],100.)
        with patch('paper_sync.time.time',return_value=T+5):
            export=sync.validate(sync.public_snapshot(s,now=T+5))
        self.assertTrue(export['forecasts'][0]['wide_entry'])
        self.assertEqual(export['account']['feed']['wide_24h']['measured'],1)
    def test_dashboard_forecast_details(self):
        # The helper can be exercised in the CLI-only environment as well as
        # the actual Streamlit installation used by CI and Windows.
        import sys, types
        try:
            import streamlit
        except ModuleNotFoundError:
            fake=types.ModuleType('streamlit');fake.cache_resource=lambda f:f
            with patch.dict(sys.modules,{'streamlit':fake}):
                import paper_ui as ui
        else:
            import paper_ui as ui
        self.tick(T);self.tick(T+2);self.tick(T+5,price=95)
        snap=p.read_snapshot(self.path,T+5)
        rows=ui.forecast_detail_rows(snap['forecasts'])
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]['Coin'],rows[0]['Hướng'],rows[0]['Kết quả']),('A','LONG','Lỗ'))
        self.assertEqual(rows[0]['Mở lệnh giả lập'],'Không')
        self.assertAlmostEqual(rows[0]['PnL dự báo %'],round(snap['forecasts'][0]['return_pct'],4))
        public=sync.public_snapshot(snap,now=T+5)
        self.assertEqual(ui.forecast_detail_rows(public['forecasts']),rows)
        other={'coin':'B','signal_ts':T+6,'side':'SHORT','score':75,'status':'open','paper_opened':True}
        all_rows=ui.forecast_detail_rows(snap['forecasts']+[other],wide_only=False)
        self.assertEqual([r['Coin'] for r in all_rows],['B','A'])
        self.assertIsNone(all_rows[0]['PnL dự báo %'])
        self.assertEqual(all_rows[0]['Kết quả'],'—')

    def test_one_wide_observation_per_coin_hour(self):
        self.tick(T);self.tick(T+2);self.tick(T+5,price=95.)
        self.tick(T+1801)
        self.assertEqual(len(p.read_snapshot(self.path,T+1801)['forecasts']),1)
        self.tick(T+3600)
        self.assertEqual(len(p.read_snapshot(self.path,T+3600)['forecasts']),2)
    def test_missing_or_off_does_not_admit(self):
        self.tick(T,widened(T,flow_fresh=False))
        self.assertEqual(p.read_snapshot(self.path,T)['forecasts'],[])
        self.tick(T+2,feed={**FEED,'sampling_revision':0})
        self.assertEqual(p.read_snapshot(self.path,T+2)['forecasts'],[])
        self.tick(T+4)
        self.tick(T+6,feed={**FEED,'sampling_revision':0})
        f=p.read_snapshot(self.path,T+6)['forecasts'][0]
        self.assertEqual(f['status'],'missed_entry')
        self.assertFalse(f['paper_opened'])
    def test_no_reuse_or_mixing_and_future_required(self):
        rows=list(cohort(T));end=T+6*H
        self.assertEqual(a.v13_report(rows,'v13_momentum',T,end,v14=True,v15=True)['n'],0)
        self.assertEqual(a.v13_report(list(examples(T,engine=17)),PROFILE,T,end,v14=True,v15=True)['n'],0)
        m=a.v13_report(rows+rows,PROFILE,T,end,v14=True,v15=True)
        self.assertEqual(m['n'],60);self.assertTrue(a.v14_qualified(m))
        state=a.fresh_state(T);state.update(v15=True,v14=True,v13_only=True,wide_revision=1)
        g=a.init_group(T);state['groups'][KEY]=g;g['v13_shadow']=a.shadow_reset(T,'test')
        a.shadow_review(state,KEY,g,rows,end,False)
        self.assertEqual(g['v13_shadow']['stage'],'validate')
        self.assertEqual(g['stage'],'collect')
        a.shadow_review(state,KEY,g,rows,end+H,False)
        self.assertEqual(g['v13_shadow']['validation']['n'],0)
        a.shadow_review(state,KEY,g,rows+list(cohort(end)),end+6*H,False)
        self.assertEqual(g['stage'],'active');self.assertEqual(g['profile'],PROFILE)
        state['reviewed_at']=end+6*H
        self.assertTrue(a.permit(state,KEY,[PROFILE],end+6*H))
        self.assertIsNone(a.permit(state,KEY,[a.WIDE_BASE],end+6*H))
        self.assertIsNone(a.permit({**state,'wide_revision':0},KEY,[PROFILE],end+6*H))
        # Save a genuinely two-stage-qualified profile, then require a fresh
        # signal + later bid/ask before even the paper ledger allocates money.
        now=end+6*H+2
        state['profile_reviewed_at']=state['reviewed_at']
        with p.connect(self.path) as db:
            account=p.initial();account.update(adaptive=state,heartbeat=now-1,account_id='a'*32)
            p.save_account(db,account)
        self.tick(now);self.tick(now+2)
        snap=p.read_snapshot(self.path,now+2)
        self.assertTrue(snap['forecasts'][0]['paper_opened'])
        self.assertEqual(snap['account']['positions']['A']['adaptive_profile'],PROFILE)
        self.assertLess(snap['account']['cash'],100.)
    def test_short_relaxed_and_strict_unchanged(self):
        def short(t):
            return bearish(flow_window_ts=t//5*5-5,rvol=1.1,flow_usdt=1000,flow_trades=12)
        self.assertIsNone(p.evaluate_candidate(short(T))[0])
        self.assertEqual(p.wide_candidate(short(T),T)[1],'breakdown')
        self.tick(T,short(T));self.tick(T+2,short(T+2))
        f=p.read_snapshot(self.path,T+2)['forecasts'][0]
        self.assertEqual(f['side'],'SHORT');self.assertTrue(f['wide_entry'])
        self.tick(T+5,short(T+5),price=105)
        self.assertEqual(p.read_snapshot(self.path,T+5)['forecasts'][0]['status'],'stop')
        strict_path=self.path.with_name('strict.db')
        for t in (T,T+2):
            x=features(flow_window_ts=t//5*5-5,v13_asof=T-60,v13_observed_at=t,v13_trend=1)
            p.step({'A':q(t)},{'A':x},t,path=strict_path,feed=FEED)
        f=p.read_snapshot(strict_path,T+2)['forecasts'][0]
        self.assertFalse(f['wide_entry'])
        self.assertIn('v13_momentum',f['adaptive_profiles'])
        self.assertNotIn(a.WIDE_BASE,f['adaptive_profiles'])

    def test_bad_holdout_rejected(self):
        state=a.fresh_state(T);state.update(v15=True,v14=True,v13_only=True,wide_revision=1)
        g=a.init_group(T);state['groups'][KEY]=g;g['v13_shadow']=a.shadow_reset(T,'test')
        rows=list(cohort(T));end=T+6*H
        a.shadow_review(state,KEY,g,rows,end,False)
        a.shadow_review(state,KEY,g,rows+list(cohort(end,good=False)),end+6*H,False)
        self.assertEqual(g['stage'],'collect')
        self.assertEqual(g['v13_shadow']['stage'],'collect')
    def test_bound_capacity_and_15min_review(self):
        cs={str(i):widened(T) for i in range(12)}
        qs={c:q(T) for c in cs}
        res=p.step(qs,cs,T,path=self.path,feed=FEED)
        self.assertEqual(len(p.read_snapshot(self.path,T)['forecasts']),4)
        res=p.step({}, {},T+900,path=self.path,feed=FEED)
        self.assertEqual(res['adaptive']['profile_reviewed_at'],T+900)

if __name__=='__main__':unittest.main()
