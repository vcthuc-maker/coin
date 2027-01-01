"""Synthetic V14 tests; verify behavior, not investment performance."""
import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import paper_adaptive as a
import paper_survival as p
import paper_campaign as campaign
import paper_sync as sync
from test_paper_v13 import CH, START
from test_paper_v10 import KEY
from test_paper_survival import q, features
H=3600

def examples(start, good=True, engine=16):
    # 12 distinct coins and 5 hour blocks = 60 independent-by-key challenger
    # observations. The same-era baseline includes 12 other coins per hour.
    for i in range(120):
        challenger=i<60
        time=start+H+(i%60//12)*H+60
        ret=(1.5 if i%5!=4 else -.5) if challenger and good else -.25
        yield dict(id=f'{start}:{i}',coin=f'C{i%12+12*(not challenger)}',
                   signal_ts=time-1,entry_ts=time,completed_at=time+120,
                   status='flow_exit',model=p.MODEL,strategy='prepump',strategy_version=10,
                   score=75,adaptive_group=KEY,adaptive_revision=a.REVISION,
                   collector_engine=engine,adaptive_profiles=['standard']+([CH] if challenger else []),
                   return_pct=ret)

class V14Tests(unittest.TestCase):
    def test_score_70_requires_original_guards(self):
        x=features(v13_asof=START-60,v13_observed_at=START,v13_trend=1)
        self.assertIn(CH,a.v14_profiles(70,x,'LONG'))
        self.assertNotIn(CH,a.v13_profiles(70,x,'LONG'))
        self.assertEqual(a.v14_profiles(69,x,'LONG'),[])
        self.assertEqual(a.v14_profiles(70,{**x,'spread':.51},'LONG'),[])
        self.assertNotIn(CH,a.v14_profiles(70,{**x,'v13_trend':-1},'LONG'))

    def test_no_calendar_day_gate_and_dedup(self):
        rows=list(examples(START))
        m=a.v13_report(rows,CH,START,START+6*H,v14=True)
        self.assertEqual(m['days'],1);self.assertEqual(m['n'],60)
        self.assertTrue(a.v14_qualified(m))
        self.assertFalse(a.v13_qualified(m))
        self.assertFalse(a.v14_qualified({**m,'blocks':3}))
        self.assertFalse(a.v14_qualified({**m,'win_rate':.69}))
        self.assertFalse(a.v14_qualified({**m,'hour_mean':0}))
        self.assertEqual(a.v13_report(rows+rows,CH,START,START+6*H,v14=True)['n'],60)
        self.assertEqual(a.v13_report(list(examples(START,engine=15)),CH,START,START+6*H,v14=True)['n'],0)

    def test_forward_only_and_retry(self):
        state=a.fresh_state(START);state.update(v14=True,v13_only=True)
        g=a.init_group(START);state['groups'][KEY]=g
        g['v13_shadow']=a.shadow_reset(START,'test')
        training=list(examples(START));now=START+6*H
        a.shadow_review(state,KEY,g,training,now,False)
        self.assertEqual(g['v13_shadow']['stage'],'validate')
        a.shadow_review(state,KEY,g,training,now+H,False)
        self.assertEqual(g['v13_shadow']['validation']['n'],0)
        self.assertEqual(g['stage'],'collect')
        a.shadow_review(state,KEY,g,training+list(examples(now)),now+6*H,False)
        self.assertEqual(g['stage'],'active')
        state['reviewed_at']=now+6*H
        self.assertIsNotNone(a.permit(state,KEY,[CH],now+6*H))
        self.assertIsNone(a.permit(state,KEY,[CH],now+7*H))
        a.retreat(state,KEY,g,now+6*H,'test decline')
        self.assertEqual(g['retry_at'],now+7*H)
        self.assertIsNone(a.permit(state,KEY,[CH],now+6*H))

    def test_migration_ledger_and_hourly_cadence(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'ledger.db'
            t=START
            with p.connect(path) as db:
                old=p.load_account(db)
                old.update(campaign=campaign.CAMPAIGN,account_id='a'*32,campaign_started_at=t-100,closed=0,heartbeat=t-1)
                old['adaptive']=a.fresh_state(t-100)
                old['adaptive']['groups'][KEY]=a.init_group(t-100)
                p.save_account(db,old)
                p.save_forecast(db,list(examples(t-7*H,engine=15))[0])
            before=campaign.prepare(path,t)[0]
            p.step({}, {},t,path=path,feed={'engine_revision':16})
            p.step({}, {},t+300,path=path,feed={'engine_revision':16})
            with p.connect(path) as db:
                curr=p.load_account(db)
                self.assertEqual(curr['account_id'],before['account_id'])
                self.assertEqual(curr['initial'],before['initial'])
                self.assertEqual(curr['adaptive']['profile_reviewed_at'],t)
                self.assertIn(KEY,curr['adaptive']['v13_history']['groups'])
                self.assertEqual(db.execute('SELECT COUNT(*) FROM forecasts').fetchone()[0],1)
            p.step({}, {},t+H,path=path,feed={'engine_revision':16})
            with p.connect(path) as db:
                self.assertEqual(p.load_account(db)['adaptive']['profile_reviewed_at'],t+H)

    def test_end_to_end_70_pair_and_public_windows(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'ledger.db';t=START+10*H
            for delta in (0,2):
                now=t+delta
                x=features(flow_window_ts=now//5*5-5,v13_asof=t-60,v13_observed_at=now,v13_trend=1)
                with patch.object(p,'evaluate_candidate',return_value=(70,'prepump','test')):
                    p.step({'A':q(now)},{'A':x},now,path=path,feed={'engine_revision':16,'market_regime':'BULL'})
            snap=p.read_snapshot(path,t+2)
            f=snap['forecasts'][0]
            self.assertEqual(f['collector_engine'],16)
            self.assertIn(CH,f['adaptive_profiles'])
            self.assertFalse(f['paper_opened'])
            self.assertEqual(snap['account']['cash'],100)
            public=sync.validate(sync.public_snapshot(snap,now=t+2))
            self.assertEqual(set(public['account']['feed']['v14_windows']),{'1','4','24'})
            self.assertTrue(public['account']['adaptive_summary']['v14'])

if __name__=='__main__':unittest.main()
