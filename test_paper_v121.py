"""V12.1 policy change: synthetic data tests, not proof of trading performance."""
import copy,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import paper_adaptive as a
import paper_survival as p
import paper_sync as sync
import paper_gainers as gainers
from test_paper_v10 import sample,insert,KEY,PROFILES,T,DAY
from test_paper_survival import q,features

GOOD70=[1.2]*28+[-.6]*12
BAD67=[1.2]*27+[-.6]*13

class V121(unittest.TestCase):
    def test_70_percent_boundary_and_risk_gates(self):
        score=lambda vals:a.metrics([sample(i,T,v) for i,v in enumerate(vals)])
        self.assertEqual(a.TARGET_WIN,.70)
        self.assertEqual(a.MIN_LOWER,.54)
        m=score(GOOD70)
        self.assertEqual(m['wins'],28)
        self.assertGreater(m['lower'],.54)
        self.assertTrue(a.qualified(m))
        self.assertFalse(a.qualified(score(BAD67)))
        self.assertFalse(a.qualified(score([.1]*28+[-2.]*12)))
        self.assertFalse(a.qualified(score(GOOD70[:-1])))
        self.assertFalse(a.qualified({**m,'pf':1.29}))
        self.assertFalse(a.qualified({**m,'censor':.11}))
        self.assertFalse(a.qualified({**m,'lower':.53}))

    def test_policy_migration_preserves_existing_training_and_requires_future(self):
        with tempfile.TemporaryDirectory() as td, p.connect(Path(td)/'ledger.db') as db:
            start=T-6*DAY
            old=a.fresh_state(start-1);old.pop('policy')
            old['reviewed_at']=T-10
            old['groups'][KEY]=a.init_group(start-1)
            insert(db,start,GOOD70)
            state=a.review(db,old,T,auto=True)
            self.assertEqual(state['policy'],a.policy())
            self.assertEqual(state['started_at'],start-1)
            self.assertEqual(state['groups'][KEY]['training_from'],start-1)
            self.assertEqual(state['groups'][KEY]['stage'],'validate')
            self.assertEqual(state['groups'][KEY]['training']['wins'],28)
            self.assertIsNone(a.permit(state,KEY,PROFILES,T))
            insert(db,T,GOOD70)
            state=a.review(db,state,T+6*DAY,auto=True)
            self.assertEqual(state['groups'][KEY]['stage'],'active')
            self.assertIsNotNone(a.permit(state,KEY,PROFILES,T+6*DAY))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM forecasts').fetchone()[0],80)

    def test_failed_holdout_stays_retired_and_no_reset(self):
        with tempfile.TemporaryDirectory() as td, p.connect(Path(td)/'ledger.db') as db:
            start=T-6*DAY;state=a.fresh_state(start-1);state.pop('policy')
            g=a.init_group(start-1);state['groups'][KEY]=g
            g.update(training_from=T-100,retry_at=T+DAY,last_disabled_profile='standard')
            insert(db,start,GOOD70)
            state=a.review(db,state,T,auto=True)
            self.assertEqual(state['groups'][KEY]['stage'],'collect')
            self.assertEqual(g['training_from'],T-100)
            self.assertEqual(g['retry_at'],T+DAY)
            self.assertEqual(g['last_disabled_profile'],'standard')

    def test_worker_version_and_policy_public_snapshot(self):
        from paper_worker import ENGINE_REVISION
        self.assertIn(ENGINE_REVISION,(14,15,16,17))  # retain legacy heartbeat coverage below
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'ledger.db';t=int(time.time())-60
            for delta in (0,2):
                now=t+delta
                p.step({'A':q(now)},{'A':features(flow_window_ts=now//5*5-5)},now,path=path,feed={'market_regime':'BULL','engine_revision':14})
            snap=p.read_snapshot(path,t+2)
            self.assertEqual(snap['forecasts'][0]['collector_engine'],14)
            self.assertTrue(snap['forecasts'][0]['adaptive_profiles'])
            self.assertEqual(snap['account']['cash'],100)
            self.assertFalse(snap['account']['positions'])
            public=sync.validate(sync.public_snapshot(snap))
            self.assertEqual(public['account']['adaptive_summary']['policy'],a.policy())
            self.assertEqual(public['account']['feed']['engine_revision'],14)

    def test_old_snapshot_does_not_claim_new_policy(self):
        state=a.fresh_state(T);state.pop('policy')
        self.assertEqual(a.public_view(state)['policy'],{'target_win':.75,'min_lower':.60})

    def test_compact_web_profiles_keep_policy_and_selected(self):
        profiles={k:{'n':40,'wins':28,'mean':.4234567891234567,'win_rate':.7,'lower':.545696893456796,'total':40,'pf':4.678987654321,'censor':0,'days':5,'coins':8} for k in list(a.PROFILE_NAMES)+list(a.V12_PROFILE_NAMES)}
        groups=[{'group':k+'|'+reg,'stage':'collect','profile':'standard','training_profiles':copy.deepcopy(profiles),'reason':'Thu mẫu'} for k in sorted(a.STRATEGIES) for reg in sorted(a.REGIMES)]
        d={'account':{'adaptive_summary':{'policy':a.policy(),'groups':groups}},'trades':[],'forecasts':[],'curve':[]}
        before=copy.deepcopy(d)
        with patch('paper_sync.MAX_BODY',15000):
            body=sync.encode(d)
        view=json.loads(body[len(sync.PREFIX):])['account']['adaptive_summary']
        self.assertTrue(view['compact_profiles'])
        self.assertEqual(view['policy'],a.policy())
        self.assertTrue(all('standard' in g['training_profiles'] for g in view['groups']))
        self.assertEqual(d,before)

    def test_historical_field_name_no_profit_claim(self):
        r=gainers.stats([{'day':T,'coin':'x','return_pct':2,'hit':False,'rules':[]}])
        self.assertEqual(r['mean_target_day_return_pct'],2)
        self.assertNotIn('mean_next_day_pct',r)

if __name__=='__main__':unittest.main()
