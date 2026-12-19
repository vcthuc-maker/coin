import copy,json,tempfile,time,unittest
from pathlib import Path
import httpx
from paper_survival import step as _production_step,read_snapshot,STRATEGY_VERSION
from test_paper_survival import q,features
from paper_sync import publish,public_snapshot,decode,encode,PublicReader,SyncError,TAG,PREFIX,check_resume

def step(*args,**kwargs):
    return _production_step(*args,adaptive=False,**kwargs)

class TestSync(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.db';self.now=int(time.time())-60
        self.release=None;self.calls=[]
        step({'A':q(self.now)},{'A':features(flow_window_ts=self.now)},self.now,path=self.path,feed={'host':'PRIVATE-HOST','backup_error':'C:/secret-path','ws':True,'universe':500})
        step({'A':q(self.now+2)},{'A':features(flow_window_ts=self.now)},self.now+2,path=self.path)
        for dt in (5,10,15,20):
            t=self.now+dt
            step({'A':q(t,104)},{'A':features(flow_window_ts=t,buy_usdt60=50,sell_usdt60=800)},t,path=self.path,feed={'host':'PRIVATE-HOST','backup_error':'C:/secret-path','ws':True,'universe':500})
        self.snap=read_snapshot(self.path)
    def tearDown(self):self.tmp.cleanup()
    def handler(self,r):
        self.calls.append(r.method)
        if r.method=='GET':return httpx.Response(200,json=self.release) if self.release else httpx.Response(404)
        data=json.loads(r.content)
        if r.method=='POST':
            self.release={'id':7,'tag_name':TAG,'draft':False,'prerelease':True,'body':data['body']}
        elif r.method=='PATCH':self.release['body']=data['body']
        else:raise AssertionError(r.method)
        return httpx.Response(201 if r.method=='POST' else 200,json=self.release)
    def client(self):return httpx.Client(transport=httpx.MockTransport(self.handler))
    def test_create_update_public_reader(self):
        with self.client() as c:
            publish('test',self.snap,client=c)
            step({}, {}, self.now+22,path=self.path)
            snap=read_snapshot(self.path);publish('test',snap,client=c)
            data,err=PublicReader().read(c,now=0)
        self.assertIsNone(err);self.assertEqual(data['ts'],snap['ts']);self.assertEqual(data['account']['closed'],1)
        self.assertEqual(self.calls,['GET','POST','GET','PATCH','GET'])
    def test_public_privacy_and_nonreal_money(self):
        data=public_snapshot(self.snap)
        body=encode(data)
        self.assertNotIn('PRIVATE-HOST',body);self.assertNotIn('secret-path',body);self.assertNotIn('github_pat_',body)
        self.assertTrue(data['account']['feed']['backup_failed']);self.assertEqual(data['account']['initial'],100)
        self.assertEqual(data['trades'][0]['net_usdt'],self.snap['trades'][0]['net_usdt'])
    def test_decisions_public_allowlist_and_version(self):
        self.snap['account']['decisions']=[{'coin':'O','score':85,'strategy':'pump','status':'Chờ giá','reason':'Dữ liệu mới','host':'DO-NOT-SHARE'}]
        d=public_snapshot(self.snap)
        self.assertEqual(d['account']['strategy_version'],STRATEGY_VERSION)
        self.assertEqual(d['account']['decisions'][0]['strategy'],'pump')
        self.assertNotIn('DO-NOT-SHARE',encode(d))
        self.assertEqual(decode({'tag_name':TAG,'prerelease':True,'draft':False,'body':encode(d)})['account']['decisions'][0]['coin'],'O')
    def test_post_exit_public_fields_and_strategy_policy(self):
        p=self.snap['trades'][0]['post_exit'];p['points']={'15':{'ts':self.now+900,'exit_pct':1.2,'entry_pct':3.5,'private':'DO-NOT-SHARE'}}
        p['samples']=1;p['private']='DO-NOT-SHARE'
        d=public_snapshot(self.snap);body=encode(d)
        self.assertNotIn('DO-NOT-SHARE',body)
        result=decode({'tag_name':TAG,'prerelease':True,'draft':False,'body':body})
        self.assertAlmostEqual(result['trades'][0]['post_exit']['points']['15']['exit_pct'],1.2)
    def test_reject_different_account_and_stale(self):
        with self.client() as c:
            publish('test',self.snap,client=c)
            with self.assertRaises(SyncError):publish('test',self.snap,client=c)
            modified=copy.deepcopy(self.snap);modified['ts']+=1;modified['account']['account_id']='f'*32
            with self.assertRaises(SyncError):publish('test',modified,client=c)
        self.assertNotIn('PATCH',self.calls)
    def test_reader_keeps_last_data_and_backoff(self):
        reader=PublicReader()
        with self.client() as c:
            publish('test',self.snap,client=c)
            a,err=reader.read(c,now=0)
            calls=len(self.calls);self.assertEqual(reader.read(c,now=10),(a,None));self.assertEqual(len(self.calls),calls)
            self.release=None
            b,err=reader.read(c,now=140)
            self.assertEqual(a,b);self.assertTrue(err)
    def test_unrelated_release_not_overwritten(self):
        self.release={'id':7,'tag_name':TAG,'draft':False,'prerelease':True,'body':'not ours'}
        with self.client() as c:
            with self.assertRaises(SyncError):publish('test',self.snap,client=c)
        self.assertEqual(self.calls,['GET'])
    def test_resume_refuses_missing_account(self):
        with self.client() as c:
            publish("test",self.snap,client=c)
            with self.assertRaises(SyncError):check_resume("test",None,c)
            self.assertIsNone(check_resume("test",self.snap,c))
    def test_regression_blocked(self):
        with self.client() as c:
            publish('test',self.snap,client=c)
            d=copy.deepcopy(self.snap);d['ts']+=1;d['account']['closed']=0
            with self.assertRaises(SyncError):publish('test',d,client=c)
    def test_invalid_remote_data_rejected(self):
        d=public_snapshot(self.snap);d['trades'][0]['net_usdt']='unknown'
        with self.assertRaises(ValueError):decode({'tag_name':TAG,'prerelease':True,'draft':False,'body':encode(d)})
    def test_reader_empty_not_fake_account(self):
        with self.client() as c:
            d,e=PublicReader().read(c,now=0)
        self.assertIsNone(d);self.assertTrue(e)

if __name__=='__main__':unittest.main()

