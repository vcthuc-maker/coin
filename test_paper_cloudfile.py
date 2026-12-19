import json,tempfile,time,unittest
from pathlib import Path
import httpx
from paper_survival import step as _production_step,read_snapshot
from paper_cloudfile import setup_file,parse_file,publish_file,download_url,fetch_public,CloudReader,check_file_resume,WAITING,FILENAME
from paper_sync import SyncError
from test_paper_survival import q,features

def step(*args,**kwargs):
    return _production_step(*args,adaptive=False,**kwargs)

class TestCloudFile(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.db=self.root/'paper.db';self.t=int(time.time())-30
        self.path=setup_file(self.root/'web');step({'A':q(self.t)},{'A':features(flow_window_ts=self.t)},self.t,path=self.db,feed={'host':'PRIVATE-HOST','backup_error':'private-path'})
        self.data=read_snapshot(self.db)
    def tearDown(self):self.tmp.cleanup()
    def test_waiting_file_no_account_and_inplace(self):
        self.assertIsNone(parse_file(self.path.read_bytes()))
        old=self.path.stat().st_ino;publish_file(self.path,self.data)
        self.assertEqual(self.path.stat().st_ino,old)
        d=parse_file(self.path.read_bytes());self.assertEqual(d['account']['equity'],100);self.assertNotIn(b'PRIVATE-HOST',self.path.read_bytes());self.assertNotIn(b'private-path',self.path.read_bytes())
        self.assertEqual(setup_file(self.path.parent),self.path);self.assertEqual(parse_file(self.path.read_bytes()),d)
    def test_update_no_duplicate_or_other_account(self):
        publish_file(self.path,self.data)
        with self.assertRaises(SyncError):publish_file(self.path,self.data)
        step({}, {}, self.t+2,path=self.db);snap=read_snapshot(self.db);publish_file(self.path,snap)
        self.assertEqual(parse_file(self.path.read_bytes())['ts'],snap['ts'])
        with self.assertRaises(SyncError):check_file_resume(self.path,None)
        check_file_resume(self.path,snap)
        snap['account']['account_id']='f'*32;snap['ts']+=1
        with self.assertRaises(SyncError):publish_file(self.path,snap)
    def test_link_conversion_and_reject_bad_host(self):
        self.assertEqual(download_url('https://1drv.ms/u/s!example?e=abc'),'https://1drv.ms/u/s!example?e=abc&download=1')
        self.assertIn('download=1',download_url('https://tenant.sharepoint.com/:u:/s/demo/abc?e=1'))
        self.assertIn('id=Abc123_45678',download_url('https://drive.google.com/file/d/Abc123_45678/view?usp=sharing'))
        for url in ('http://1drv.ms/example','https://evil.net/file','https://tenant.sharepoint.com.evil.net/json','https://127.0.0.1/file','https://1drv.ms:444/file','https://user:pass@1drv.ms/file','https://drive.google.com/drive/folders/abc'):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):download_url(url)
    def test_cloud_download_redirect(self):
        publish_file(self.path,self.data);calls=[]
        def handler(req):
            calls.append(str(req.url))
            if req.url.host=='1drv.ms':return httpx.Response(302,headers={'location':'https://tenant.sharepoint.com/file?download=1'})
            return httpx.Response(200,content=self.path.read_bytes(),headers={'content-type':'application/json'})
        with httpx.Client(transport=httpx.MockTransport(handler)) as c:d=fetch_public('https://1drv.ms/u/example',c)
        self.assertEqual(d['account']['account_id'],self.data['account']['account_id']);self.assertEqual(len(calls),2)
    def test_localhost_redirect_blocked(self):
        calls=[]
        def handler(req):
            calls.append(req.url.host);return httpx.Response(302,headers={'location':'https://127.0.0.1/private'})
        with httpx.Client(transport=httpx.MockTransport(handler)) as c:
            with self.assertRaises(SyncError):fetch_public('https://1drv.ms/u/example',c)
        self.assertEqual(calls,['1drv.ms'])
    def test_cache_and_bad_content_retains_data(self):
        publish_file(self.path,self.data);state={'raw':self.path.read_bytes(),'count':0}
        def handler(req):
            state['count']+=1;return httpx.Response(200,content=state['raw'],headers={'content-type':'application/json'})
        reader=CloudReader('https://1drv.ms/u/example')
        with httpx.Client(transport=httpx.MockTransport(handler)) as c:
            d,e=reader.read(c,now=0);self.assertIsNone(e);self.assertEqual(reader.read(c,now=30),(d,None));self.assertEqual(state['count'],1)
            state['raw']=b'{"truncated":';d2,e2=reader.read(c,now=61);self.assertEqual(d2,d);self.assertIsNotNone(e2)
    def test_placeholder_remote_is_pending(self):
        with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=WAITING))) as c:
            d,e=CloudReader('https://1drv.ms/u/example').read(c,now=0)
        self.assertIsNone(d);self.assertIn('chờ worker',e)
    def test_html_login_not_snapshot(self):
        with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,text='<html>Login</html>',headers={'content-type':'text/html'}))) as c:
            with self.assertRaises(SyncError):fetch_public('https://1drv.ms/u/example',c)
    def test_existing_invalid_file_never_overwritten(self):
        self.path.write_text('not our data')
        with self.assertRaises(SyncError):publish_file(self.path,self.data)
        self.assertEqual(self.path.read_text(),'not our data')

if __name__=='__main__':unittest.main()

