"""V13 campaign regression tests: no network or real money."""
import copy, json, sqlite3, tempfile, time, unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import httpx
import paper_survival as p
import paper_adaptive as ad
import paper_campaign as campaign
import paper_sync as sync
from paper_cloudfile import setup_file, publish_file, parse_file, check_file_resume
from test_paper_survival import features, q
from test_paper_v13 import cohort_rows, CH, KEY, DAY

class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.db=self.root/'account.sqlite3'
        self.now=int(time.time())-60
    def tearDown(self):self.tmp.cleanup()
    def old(self,**updates):
        a=p.initial();a.update(account_id='a'*32,heartbeat=self.now-20,last_step=self.now-20,
                              cash=99.083,equity=99.083,realized=-.917,closed=21,wins=7,fees=.263,funding=.002)
        a.update(updates)
        with p.connect(self.db) as db:p.save_account(db,a)
        return a
    def test_migrate_archive_and_restart_retains_only_v13(self):
        self.old(positions={'OLD':{'id':'old-position'}})
        past=self.now-15*DAY
        rows=list(cohort_rows(past))
        legacy=dict(rows[0],id='legacy',collector_engine=14)
        queued=dict(rows[1],id='queued',status='queued')
        opened=dict(rows[2],id='open',status='open',paper_opened=True)
        invalid=dict(rows[3],id='invalid',return_pct=None)
        with p.connect(self.db) as db:
            for f in rows+[legacy,queued,opened,invalid]:p.save_forecast(db,f)
            db.execute('INSERT INTO trades VALUES (?,?,?)',('old',self.now-100,'{}'))
            db.execute('INSERT INTO equity VALUES (?,?,?,?)',(self.now-100,99.083,99.083,1))
        a,archive,n=campaign.prepare(self.db,self.now)
        self.assertTrue(archive.is_file());self.assertEqual(n,len(rows)+1)
        self.assertEqual(a['campaign'],campaign.CAMPAIGN)
        self.assertEqual((a['cash'],a['equity'],a['closed'],a['wins'],a['realized'],a['fees'],a['funding']),(100,100,0,0,0,0,0))
        self.assertEqual(a['previous_account_id'],'a'*32);self.assertNotEqual(a['account_id'],'a'*32)
        self.assertFalse(a['positions'])
        with p.connect(self.db) as db:
            data=[json.loads(r[0]) for r in db.execute('SELECT payload FROM forecasts')]
            self.assertTrue(all(f['collector_engine']==15 and f['imported_research'] and not f['paper_opened'] for f in data))
            self.assertEqual([f['status'] for f in data if f['id']=='open'],['missing_gap'])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM trades').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM equity').fetchone()[0],1)
            a['cash']=98.;p.save_account(db,a)
        with closing(sqlite3.connect(archive)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM trades').fetchone()[0],1)
            old=json.loads(db.execute('SELECT payload FROM account').fetchone()[0])
            self.assertEqual(old['cash'],99.083);self.assertIn('OLD',old['positions'])
        b,archive2,n=campaign.prepare(self.db,self.now+10)
        self.assertIsNone(archive2);self.assertEqual(n,0);self.assertEqual(b['cash'],98.)
        self.assertEqual(b['account_id'],a['account_id'])
    def test_backup_failure_leaves_old_balance(self):
        self.old()
        with patch('paper_campaign.copy_db',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):campaign.prepare(self.db,self.now)
        with p.connect(self.db) as db:self.assertEqual(p.load_account(db)['cash'],99.083)
    def test_old_gate_never_opens_and_cannot_train_from_legacy_rows(self):
        old=ad.fresh_state(self.now-20*DAY);g=ad.init_group(self.now-20*DAY);old['groups'][KEY]=g
        g.update(stage='active',profile='standard',activated_at=self.now-300,last_verified_at=self.now-300,
                 validation=ad.metrics(list(cohort_rows(self.now-15*DAY))[:60]))
        self.old(adaptive=old)
        with p.connect(self.db) as db:
            for r in cohort_rows(self.now-15*DAY):p.save_forecast(db,dict(r,collector_engine=14))
        a,_,n=campaign.prepare(self.db,self.now);self.assertEqual(n,0)
        for delta in (2,4):
            t=self.now+delta
            a=p.step({'A':q(t)},{'A':features(flow_window_ts=t//5*5-5,v13_asof=t-60,v13_observed_at=t,v13_trend=1)},t,path=self.db,feed={'engine_revision':15,'market_regime':'BULL'})
        self.assertFalse(a['positions']);self.assertEqual(a['cash'],100)
        self.assertIsNone(ad.permit(a['adaptive'],KEY,['standard'],self.now+4))
    def test_preserves_valid_v13_holdout_and_fills_next_quote(self):
        start=self.now-25*DAY;selected=start+12*DAY;activated=selected+12*DAY
        train=list(cohort_rows(start));hold=list(cohort_rows(selected))
        state=ad.fresh_state(start);g=ad.init_group(start);state['groups'][KEY]=g
        g['v13_shadow']=ad.shadow_reset(start,'test')
        ad.shadow_review(state,KEY,g,train,selected,False)
        ad.shadow_review(state,KEY,g,train+hold,activated,False)
        self.assertEqual(g['profile'],CH)
        self.old(adaptive=state)
        with p.connect(self.db) as db:
            for f in train+hold:p.save_forecast(db,f)
        a,_,_=campaign.prepare(self.db,self.now)
        self.assertEqual(a['adaptive']['groups'][KEY]['profile'],CH)
        for delta in (2,4):
            t=self.now+delta
            a=p.step({'A':q(t)},{'A':features(flow_window_ts=t//5*5-5,v13_asof=t-60,v13_observed_at=t,v13_trend=1)},t,path=self.db,feed={'engine_revision':15,'market_regime':'BULL'})
            if delta==2:self.assertFalse(a['positions'])
        self.assertEqual(a['positions']['A']['adaptive_profile'],CH)
        self.assertLess(a['cash'],100)
        self.assertEqual(a['positions']['A']['mode'],ad.LOW_RISK)
    def test_only_training_never_used_as_holdout(self):
        start=self.now-15*DAY;selected=self.now-3*DAY
        train=list(cohort_rows(start))
        old=ad.fresh_state(start);g=ad.init_group(start);old['groups'][KEY]=g
        g['v13_shadow']=ad.shadow_reset(start,'test')
        ad.shadow_review(old,KEY,g,train,selected,False)
        self.old(adaptive=old)
        with p.connect(self.db) as db:
            for f in train:p.save_forecast(db,f)
        a,_,_=campaign.prepare(self.db,self.now)
        self.assertEqual(a['adaptive']['groups'][KEY]['v13_shadow']['selected_at'],selected)
        with p.connect(self.db) as db:
            s=ad.review(db,a['adaptive'],self.now+1,force=True,v13_only=True)
        self.assertEqual(s['groups'][KEY]['v13_shadow']['validation']['n'],0)
        self.assertIsNone(ad.permit(s,KEY,[CH,'standard'],self.now+1))
    def test_rollover_cloud_only_exact_predecessor(self):
        self.old()
        old=p.read_snapshot(self.db,self.now)
        target=setup_file(self.root/'cloud');publish_file(target,old)
        original=target.read_bytes()
        campaign.prepare(self.db,self.now)
        new=p.read_snapshot(self.db,self.now)
        self.assertTrue(sync.campaign_rollover(old,new))
        check_file_resume(target,new)
        wrong=copy.deepcopy(new);wrong['account']['previous_account_id']='b'*32
        with self.assertRaises(sync.SyncError):publish_file(target,wrong)
        self.assertEqual(target.read_bytes(),original)
        publish_file(target,new)
        d=parse_file(target.read_bytes());self.assertEqual(d['account']['campaign'],campaign.CAMPAIGN)
        self.assertEqual(d['account']['closed'],0)
        self.assertEqual(d['account']['cash'],100)
        with self.assertRaises(sync.SyncError):publish_file(target,old)
    def test_rollover_github_exact_predecessor_and_newer_guard(self):
        self.old();old=p.read_snapshot(self.db,self.now);prior=sync.public_snapshot(old)
        release={'id':7,'tag_name':sync.TAG,'draft':False,'prerelease':True,'body':sync.encode(prior)}
        calls=[]
        def handler(r):
            calls.append(r.method)
            if r.method=='PATCH':release['body']=json.loads(r.content)['body']
            return httpx.Response(200,json=release)
        campaign.prepare(self.db,self.now);new=p.read_snapshot(self.db,self.now)
        newer=copy.deepcopy(prior);newer['ts']=self.now+1
        self.assertFalse(sync.campaign_rollover(newer,new))
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            self.assertIsNone(sync.check_resume('x',new,client))
            sync.publish('x',new,client=client)
            self.assertEqual(sync.decode(release)['account']['campaign'],campaign.CAMPAIGN)
            with self.assertRaises(sync.SyncError):sync.publish('x',old,client=client)
        self.assertEqual(calls.count('PATCH'),1)

if __name__=='__main__':unittest.main()
