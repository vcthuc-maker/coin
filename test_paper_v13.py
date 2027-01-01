"""V13 synthetic tests: engineering invariants, not investment results."""
import tempfile,unittest,time
from pathlib import Path
import paper_v13 as v
import paper_adaptive as a
import paper_survival as p
import paper_sync as sync
from test_paper_v10 import KEY
from test_paper_survival import q,features,T
DAY=86400
CH='v13_momentum'
START=(T//DAY-40)*DAY

def candles(now,direction=1):
    return [(t,price,price+.04,price-.04,price+.01*direction,10+i%4)
            for i,t in enumerate(range(now-360*60,now,60))
            for price in (100+direction*.02*i,)]

def cohort_rows(start,better=True,baseline=True):
    # Separate hours and dates, 12 coins; candidate wins 80% with positive expectancy.
    for i in range(120 if baseline else 60):
        ts=start+DAY+(i%10)*DAY+(i//10)*3600+60
        challenger=i<60
        ret=(1.5 if i%5!=4 else -.5) if challenger and better else (-.2 if i%5!=4 else .25)
        yield dict(id=f'{start}:{i}',coin=f'C{i%12}',signal_ts=ts-2,entry_ts=ts,completed_at=ts+120,
                   status='flow_exit',model=p.MODEL,strategy='prepump',strategy_version=10,score=90,
                   adaptive_group=KEY,adaptive_revision=a.REVISION,collector_engine=15,
                   adaptive_profiles=['standard']+([CH] if challenger else []),return_pct=ret)

class V13Tests(unittest.TestCase):
    def test_closed_bars_no_future_or_missing(self):
        now=START+DAY
        history=candles(now)
        baseline=v.features(history,now)
        self.assertEqual(baseline['v13_trend'],1)
        self.assertEqual(baseline,v.features(history+[(now,10000,20000,1,15000,999)],now))
        self.assertEqual(v.features([r for r in history if r[0]!=now-120],now),{})
        self.assertEqual(v.features(candles(now,-1),now)['v13_trend'],-1)
    def test_freshness_direction_and_base_guard(self):
        x=features(v13_asof=T-60,v13_observed_at=T,v13_trend=1,v13_breakout=1)
        self.assertIn(CH,a.v13_profiles(100,x,'LONG'))
        self.assertIn('v13_breakout',a.v13_profiles(100,x,'LONG'))
        self.assertNotIn(CH,a.v13_profiles(100,{**x,'v13_asof':T+1},'LONG'))
        self.assertNotIn(CH,a.v13_profiles(100,{**x,'v13_observed_at':T+500},'LONG'))
        self.assertNotIn(CH,a.v13_profiles(100,x,'SHORT'))
        self.assertEqual(a.v13_profiles(100,{**x,'spread':.9},'LONG'),[])
        self.assertNotIn(CH,a.research_profiles(100,x,'LONG'))
    def test_guard_gap_and_stale(self):
        g=v.LocalGuard()
        for t,price in ((START,100),(START+60,101),(START+300,105)):
            g.observe(t,{'A':{'price':price},'bad':{'price':float('nan')}})
        r=g.summary(START+301)
        self.assertEqual(r['state'],'ready');self.assertEqual(r['coverage']['5'],1)
        self.assertEqual(r['reference_age_s']['5'],300)
        self.assertEqual(r['up'][0]['change_pct'],5)
        self.assertEqual(g.summary(START+400)['state'],'stale')
        self.assertFalse(g.summary(START+400)['up'])
        g.observe(START+9000,{'A':{'price':300}})
        self.assertEqual(g.summary(START+9000)['coverage']['5'],0)
        self.assertEqual(g.summary(START+9000)['state'],'warming')
    def test_challenger_stress_and_baseline(self):
        rows=list(cohort_rows(START))
        m=a.v13_report(rows,CH,START,START+12*DAY)
        self.assertEqual(m['n'],60);self.assertEqual(m['baseline_n'],120)
        self.assertTrue(a.v13_qualified(m))
        self.assertFalse(a.v13_qualified({**m,'stress_mean':-.01}))
        self.assertFalse(a.v13_qualified({**m,'edge_vs_standard':0}))
        self.assertFalse(a.v13_qualified({**m,'baseline_censor':.2}))
        self.assertFalse(a.v13_qualified(a.v13_report(list(cohort_rows(START,baseline=False)),CH,START,START+12*DAY)))
        self.assertEqual(a.v13_report([{**r,'collector_engine':14} for r in rows],CH,START,START+12*DAY)['n'],0)
    def test_future_cohort_and_failure_does_not_disable_incumbent(self):
        s=a.fresh_state(START);g=a.init_group(START);s['groups'][KEY]=g
        g['v13_shadow']=a.shadow_reset(START,'tests')
        train=list(cohort_rows(START));now=START+12*DAY
        a.shadow_review(s,KEY,g,train,now,False)
        self.assertEqual(g['v13_shadow']['stage'],'validate')
        self.assertIsNone(a.permit(s,KEY,[CH],now))
        a.shadow_review(s,KEY,g,train,now+60,False)
        self.assertEqual(g['v13_shadow']['validation']['n'],0)
        failure=list(cohort_rows(now,False))
        a.shadow_review(s,KEY,g,train+failure,now+12*DAY,False)
        self.assertEqual(g['stage'],'collect');self.assertEqual(g['v13_shadow']['stage'],'collect')
        self.assertGreater(g['v13_shadow']['retry_at'],now+12*DAY)
    def test_promote_only_fresh_holdout_and_no_risk_changes(self):
        s=a.fresh_state(START);g=a.init_group(START);s['groups'][KEY]=g
        g['v13_shadow']=a.shadow_reset(START,'tests');train=list(cohort_rows(START));now=START+12*DAY
        a.shadow_review(s,KEY,g,train,now,False)
        fresh=list(cohort_rows(now))
        a.shadow_review(s,KEY,g,train+fresh,now+12*DAY,True)
        self.assertEqual(g['stage'],'collect')
        a.shadow_review(s,KEY,g,train+fresh,now+12*DAY,False)
        self.assertEqual(g['profile'],CH);self.assertEqual(g['stage'],'active')
        s['reviewed_at']=now+12*DAY
        self.assertIsNotNone(a.permit(s,KEY,[CH],s['reviewed_at']))
        self.assertEqual(p.EXPLORE_RISK,.0025);self.assertEqual(p.MAX_POS,2)
    def test_challenger_compares_incumbent(self):
        s=a.fresh_state(START);g=a.init_group(START);s['groups'][KEY]=g
        g.update(stage='active',profile='selective',activated_at=START,v13_shadow=a.shadow_reset(START,'tests'))
        train=list(cohort_rows(START));now=START+12*DAY
        a.shadow_review(s,KEY,g,train,now,False)
        fresh=list(cohort_rows(now))
        # Incumbent has identical performance to challenger, so no switching.
        for r in fresh:
            if CH in r['adaptive_profiles']:r['adaptive_profiles'].append('selective')
        a.shadow_review(s,KEY,g,train+fresh,now+12*DAY,False)
        self.assertEqual(g['profile'],'selective')
        self.assertEqual(g['v13_shadow']['stage'],'collect')
    def test_end_to_end_forward_labels_and_public_snapshot(self):
        from paper_worker import ENGINE_REVISION
        self.assertEqual(ENGINE_REVISION,16)
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'ledger.db'; t=int(time.time())-60
            for delta in (0,2):
                now=t+delta
                p.step({'A':q(now)},{'A':features(flow_window_ts=now//5*5-5,v13_asof=t-60,v13_observed_at=now,v13_trend=1)},now,path=path,feed={'engine_revision':15,'market_regime':'BULL'})
            snap=p.read_snapshot(path,t+2)
            self.assertEqual(snap['forecasts'][0]['collector_engine'],15)
            self.assertIn(CH,snap['forecasts'][0]['adaptive_profiles'])
            self.assertEqual(snap['account']['cash'],100)
            self.assertFalse(snap['account']['positions'])
            public=sync.validate(sync.public_snapshot(snap))
            self.assertEqual(public['account']['feed']['engine_revision'],15)
            self.assertIsInstance(public['account']['adaptive_summary']['groups'][0]['v13_shadow'],dict)

if __name__=='__main__':unittest.main()
