"""Forward-only synthetic fixtures: validate logic, not market performance."""
import tempfile,unittest
from pathlib import Path
import paper_adaptive as m
import paper_survival as p
from test_paper_survival import T,features,q
from test_paper_short import bearish
from paper_sync import public_snapshot, encode, decode, TAG
from unittest.mock import patch
DAY=86400
KEY='prepump|BULL'
PROFILES=list(m.PROFILE_NAMES)

def sample(i,start,ret=1.,key=KEY,profiles=PROFILES,status='flow_exit'):
    t=start+1+(i//8)*DAY+(i%8)*300
    return dict(id=f'{key}:{start}:{i}',coin=f'C{i%8}',signal_ts=t-2,entry_ts=t,completed_at=t+120,
                status=status,model=p.MODEL,strategy=key.split('|')[0],strategy_version=10,score=100,
                adaptive_group=key,adaptive_revision=m.REVISION,adaptive_profiles=profiles,return_pct=ret)

def insert(db,start,results,key=KEY,profiles=PROFILES):
    for i,v in enumerate(results):
        p.save_forecast(db,sample(i,start,v,key,profiles,'missing_gap' if v is None else 'flow_exit'))

GOOD=[1.5]*32+[-.8]*8
BAD=[.1]*32+[-2.]*8

class Adaptive(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'account.db'
    def tearDown(self):self.tmp.cleanup()
    def review_train(self,db):
        start=T-6*DAY;s=m.fresh_state(start-1);insert(db,start,GOOD)
        return m.review(db,s,T)
    def active(self,db):
        s=self.review_train(db);insert(db,T,GOOD)
        return m.review(db,s,T+6*DAY)
    def step(self,t,x=None,price=100,regime='BULL',allow=True):
        x=dict(features() if x is None else x,flow_window_ts=t//5*5-5)
        return p.step({'A':q(t,price)},{'A':x},t,path=self.path,feed={'market_regime':regime},allow_new=allow)
    def test_profiles_precise_and_missing(self):
        self.assertEqual(m.profiles(100,features(),'LONG'),PROFILES)
        self.assertEqual(m.profiles(100,features(prev_sell_usdt60=400),'LONG'),PROFILES[:2])
        self.assertEqual(m.profiles(100,bearish(),'SHORT'),PROFILES)
        self.assertFalse(m.profiles(100,features(sell_usdt60=None),'LONG'))
        self.assertFalse(m.profiles(100,features(spread=.51),'LONG'))
    def test_collect_learns_then_requires_new_data(self):
        with p.connect(self.path) as db:
            s=self.review_train(db);g=s['groups'][KEY]
            self.assertEqual(g['stage'],'validate');self.assertEqual(g['validation']['n'],0)
            self.assertIsNone(m.permit(s,KEY,PROFILES,T))
            s=m.review(db,s,T+DAY)
            self.assertEqual(s['groups'][KEY]['validation']['n'],0)
            insert(db,T,GOOD)
            s=m.review(db,s,T+6*DAY)
        self.assertEqual(s['groups'][KEY]['stage'],'active')
        self.assertIsNotNone(m.permit(s,KEY,PROFILES,T+6*DAY))
        self.assertIsNone(m.permit(s,'prepump|BEAR',PROFILES,T+6*DAY))
        self.assertIsNone(m.permit(s,KEY,PROFILES,T+6*DAY+2*m.REVIEW+1))
    def test_high_win_bad_expectancy_never_activated(self):
        with p.connect(self.path) as db:
            s=self.review_train(db);insert(db,T,BAD);s=m.review(db,s,T+6*DAY)
        self.assertEqual(s['groups'][KEY]['stage'],'collect');self.assertIsNone(m.permit(s,KEY,PROFILES,T+6*DAY))
    def test_missing_gap_and_too_few_days_reject(self):
        with p.connect(self.path) as db:
            s=self.review_train(db);insert(db,T,[1.5]*32+[None]*8);s=m.review(db,s,T+6*DAY)
        self.assertEqual(s['groups'][KEY]['stage'],'collect')
        rows=[dict(sample(i,T),entry_ts=T+i+1) for i in range(40)]
        self.assertFalse(m.qualified(m.metrics(rows)))
    def test_training_missing_and_old_versions_not_counted(self):
        with p.connect(self.path) as db:
            start=T-6*DAY
            for i in range(65):p.save_forecast(db,dict(sample(i,start),strategy_version=9))
            s=m.review(db,m.fresh_state(start-1),T)
        self.assertFalse(s['groups'])
    def test_live_paper_gate_and_separate_shadow(self):
        a=self.step(T)
        self.assertFalse(a['positions']);self.assertEqual(a['cash'],100)
        a=self.step(T+2);self.assertFalse(a['positions'])
        snap=p.read_snapshot(self.path,T+2);self.assertTrue(snap['forecasts'][0]['adaptive_profiles'])
        self.assertFalse(snap['forecasts'][0]['paper_opened'])
        self.step(T+10,price=95)
        snap=p.read_snapshot(self.path,T+10)
        self.assertEqual(snap['forecast_counts']['stop'],1)
        self.assertEqual(snap['account']['cash'],100)
        self.assertFalse(snap['trades'])
        self.assertIn('adaptive_summary',snap['account'])
    def test_validated_model_allocates_low_risk_only(self):
        now=T+6*DAY
        with p.connect(self.path) as db:
            s=self.active(db);a=p.initial();a['adaptive']=s;a['cash']=99.083;a['equity']=99.083;p.save_account(db,a)
        self.step(now+10);a=self.step(now+12)
        position=a['positions']['A'];self.assertEqual(position['mode'],m.LOW_RISK)
        self.assertEqual(position['adaptive_group'],KEY)
        self.assertLessEqual(position['notional']*position['exit_policy']['stop'],99.083*p.EXPLORE_RISK)
        self.assertLess(a['cash'],99.083)
        self.step(now+20,price=95)
        snap=p.read_snapshot(self.path,now+20)
        self.assertEqual(snap['trades'][0]['adaptive_group'],KEY)
    def test_regime_changes_between_signal_and_fill(self):
        now=T+6*DAY
        with p.connect(self.path) as db:
            a=p.initial();a['adaptive']=self.active(db);p.save_account(db,a)
        self.step(now+10);a=self.step(now+12,regime='BEAR')
        self.assertFalse(a['positions'])
        self.assertFalse(p.read_snapshot(self.path,now+12)['forecasts'][0]['adaptive_profiles'])
    def test_frozen_does_not_promote_but_guard_can_disable(self):
        with p.connect(self.path) as db:
            s=self.review_train(db);insert(db,T,GOOD)
            now=T+6*DAY;s=m.review(db,s,now,frozen=True)
            self.assertEqual(s['groups'][KEY]['stage'],'validate')
            s=m.review(db,s,now+m.REVIEW)
            self.assertEqual(s['groups'][KEY]['stage'],'active')
            start=now+m.REVIEW
            insert(db,start,[-1.]*24)
            s=m.review(db,s,start+4*DAY,frozen=True)
        self.assertEqual(s['groups'][KEY]['stage'],'collect')
        self.assertIsNone(s['groups'][KEY]['profile'])
    def test_actual_ledger_guard_disables_even_if_shadow_good(self):
        with p.connect(self.path) as db:
            s=self.active(db);now=T+6*DAY;g=s['groups'][KEY]
            for i in range(10):
                trade=dict(strategy_version=10,adaptive_revision=m.REVISION,adaptive_group=KEY,adaptive_profile=g['profile'],adaptive_activated_at=now,net_pct=-.2,net_usdt=-.03,closed_at=now+10+i)
                db.execute('INSERT INTO trades VALUES (?,?,?)',(str(i),trade['closed_at'],p.dumps(trade)))
            s=m.review(db,s,now+100,force=True)
        self.assertEqual(s['groups'][KEY]['stage'],'collect')
        self.assertIn('Sổ giả lập',s['groups'][KEY]['reason'])
    def test_cash_preserved_and_freeze_flag(self):
        with p.connect(self.path) as db:
            a=p.initial();a.update(cash=99.083,equity=99.083,closed=21,realized=-.917);p.save_account(db,a)
        (self.path.parent/'adaptive-freeze.flag').touch()
        a=self.step(T);self.assertTrue(a['adaptive']['frozen']);self.assertEqual(a['cash'],99.083);self.assertEqual(a['closed'],21)
        self.assertFalse(a['positions'])
    def test_public_summary_roundtrip_and_no_raw_state(self):
        self.step(T);snap=p.read_snapshot(self.path,T)
        self.assertIn('adaptive_summary',snap['account']);self.assertNotIn('adaptive',snap['account'])
        view=public_snapshot(snap,now=T)
        with patch('paper_sync.time.time',return_value=T):
            recovered=decode({'tag_name':TAG,'prerelease':True,'draft':False,'body':encode(view)})
        self.assertEqual(recovered['account']['adaptive_summary']['groups'][0]['group'],KEY)
    def test_expired_approval_requires_fresh_evidence(self):
        with p.connect(self.path) as db:
            s=self.active(db);now=T+6*DAY
            self.assertIsNone(m.permit(s,KEY,PROFILES,now+m.VALIDITY))
            s=m.review(db,s,now+m.VALIDITY)
        self.assertEqual(s['groups'][KEY]['stage'],'collect')
    def test_renewal_needs_prospective_complete_cohort(self):
        with p.connect(self.path) as db:
            s=self.active(db);now=T+6*DAY;insert(db,now,([1.5]*4+[-.8])*8)
            s=m.review(db,s,now+m.VALIDITY)
        self.assertEqual(s['groups'][KEY]['stage'],'active')
        self.assertEqual(s['groups'][KEY]['last_verified_at'],now+m.VALIDITY)
    def test_unknown_regime_no_eligible_forecast(self):
        a=self.step(T,regime='UNKNOWN')
        self.assertFalse(a['positions']);self.assertFalse(p.read_snapshot(self.path,T)['forecasts'])

if __name__=='__main__':unittest.main()
