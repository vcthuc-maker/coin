"""No-token web sync through ONE public JSON file in a user's synced cloud folder.

The Windows sync client is responsible for uploading. Never share the backup
directory, config files or database. Website downloads selected read-only file.
"""
from __future__ import annotations
import argparse,json,os,threading,time
from pathlib import Path
from urllib.parse import urlparse,parse_qsl,urlencode,urlunparse,urljoin
import re
import httpx
from paper_backup import configured as backup_folder
from paper_survival import MODEL,read_snapshot,DB
from paper_sync import public_snapshot,validate,encode,PREFIX,MAX_BODY,SyncError,campaign_rollover

ROOT=Path(__file__).resolve().parent
LOCAL_CONFIG=ROOT/'paper_public_file_config.json'
SITE_CONFIG=ROOT/'paper_public_source.json'
FILENAME='Survival100-public.json'
INTERVAL=60
WAITING={'schema':1,'model':MODEL,'public_view':True,'state':'waiting_worker'}

def local_file():
    try:
        p=Path(json.loads(LOCAL_CONFIG.read_text(encoding='utf-8'))['file'])
        if p.is_absolute() and p.name==FILENAME:return p
    except (OSError,TypeError,KeyError,ValueError):pass
    return None

def source_url():
    url=os.environ.get('PAPER_CLOUD_SHARE_URL','').strip()
    if url:return url
    try:
        url=json.loads(SITE_CONFIG.read_text(encoding='utf-8')).get('url')
        return url.strip() if isinstance(url,str) else None
    except (OSError,ValueError,TypeError):return None

def parse_file(raw):
    if len(raw)>MAX_BODY:raise ValueError('Snapshot too large')
    d=json.loads(raw.decode('utf-8-sig'))
    if d==WAITING:return None
    return validate(d)

def setup_file(folder):
    folder=Path(folder).expanduser()
    if not folder.is_absolute():raise ValueError('Select an absolute folder synced by OneDrive or Google Drive')
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/FILENAME
    if path.exists():
        # Do not replace an extant file (cloud share identity/permissions may be lost).
        with path.open('rb') as f:parse_file(f.read(MAX_BODY+1))
    else:
        with path.open('xb') as f:f.write(json.dumps(WAITING,separators=(',',':')).encode())
    return path

def check_file_resume(path,local):
    with Path(path).open('rb') as f:prior=parse_file(f.read(MAX_BODY+1))
    if prior is None or campaign_rollover(prior,local):return
    if not local or local['account'].get('account_id')!=prior['account']['account_id']:
        raise SyncError('File cloud thuộc tài khoản khác hoặc thiếu DB. Khôi phục đúng backup; không ghi đè.')
    if local['account']['closed']<prior['account']['closed']:raise SyncError('Backup có ít giao dịch hơn file cloud. Khôi phục bản mới nhất.')
    if local['ts']<prior['ts']:
        a=local['account'];b=prior['account']
        sig=lambda x:{c:(p['opened'],p['entry'],p['qty']) for c,p in x['positions'].items()}
        if abs(a['cash']-b['cash'])>1e-7 or sig(a)!=sig(b):raise SyncError('Tiền mặt/vị thế trong backup cũ khác bản cloud; kiểm tra backup mới nhất.')

def publish_file(path,data,now=None):
    path=Path(path)
    if path.name!=FILENAME or not path.is_absolute():raise SyncError('Đường dẫn file đồng bộ không hợp lệ.')
    snap=validate(public_snapshot(data,now))
    buf=encode(snap)[len(PREFIX):].encode('utf-8')
    # In-place update preserves the cloud item ID and sharing URL. A concurrent reader
    # can see an incomplete JSON; validate and keep last good data until next read.
    try:
        with path.open('r+b') as f:
            prior=parse_file(f.read(MAX_BODY+1))
            if prior:
                rollover=campaign_rollover(prior,snap)
                if not rollover and prior['account']['account_id']!=snap['account']['account_id']:raise SyncError('File cloud thuộc tài khoản khác; không ghi đè.',3600)
                if prior['ts']>=snap['ts'] or (not rollover and prior['account']['closed']>snap['account']['closed']):raise SyncError('Bản xuất cũ hoặc số giao dịch giảm; không ghi đè.',300)
            f.seek(0);f.write(buf);f.truncate();f.flush();os.fsync(f.fileno())
        return snap['synced_at']
    except SyncError:raise
    except (OSError,ValueError,TypeError,KeyError):raise SyncError('Không cập nhật được tệp cloud. Kiểm tra đường dẫn, quyền, hoặc bản file hiện có.',120) from None

def publish_latest_file(path):
    data=read_snapshot()
    if not data:raise SyncError('Chưa có dữ liệu tài khoản')
    return publish_file(path,data)

# Only known cloud storage domains are accepted, no arbitrary URL, userinfo,
# abnormal ports, or redirects to login/private/local hosts.
def _allowed(url,initial=False):
    if len(url)>4096:raise ValueError('Link too long')
    p=urlparse(url);host=(p.hostname or '').lower()
    if p.scheme!='https' or p.username or p.password or p.port not in (None,443):raise ValueError('Use HTTPS public link')
    initial_hosts=host in ('1drv.ms','onedrive.live.com','drive.google.com') or host.endswith('.sharepoint.com')
    known=initial_hosts or host in ('drive.usercontent.google.com','storage.live.com') or host.endswith(('.files.1drv.com','.sharepointonline.com','.googleusercontent.com'))
    if not (initial_hosts if initial else known):raise ValueError('Link must be OneDrive / SharePoint / Google Drive HTTPS')
    return p

def download_url(url):
    p=_allowed(url,initial=True);q=dict(parse_qsl(p.query,keep_blank_values=True))
    if p.hostname=='drive.google.com':
        m=re.match(r'^/file/d/([A-Za-z0-9_-]{10,200})(?:/|$)',p.path)
        file_id=m.group(1) if m else q.get('id')
        if not file_id or not re.fullmatch(r'[A-Za-z0-9_-]{10,200}',file_id):raise ValueError('Share one file, not a Google Drive folder')
        qs={'id':file_id,'export':'download'}
        if q.get('resourcekey'):qs['resourcekey']=q['resourcekey']
        return 'https://drive.google.com/uc?'+urlencode(qs)
    if '/:f:/' in p.path or p.path.startswith('/folders'):raise ValueError('Share the JSON file, not the folder')
    q['download']='1'
    return urlunparse((p.scheme,p.netloc,p.path,p.params,urlencode(q),''))

def fetch_public(url,client=None):
    current=download_url(url)
    owned=client is None
    client=client or httpx.Client(timeout=8,follow_redirects=False,headers={'Accept':'application/json, application/octet-stream, text/plain','User-Agent':'Survival100-Web-CloudFile'})
    try:
        for _ in range(7):
            _allowed(current)
            with client.stream('GET',current,follow_redirects=False) as r:
                if r.is_redirect:
                    dest=r.headers.get('location')
                    if not dest:raise ValueError('Missing download redirect')
                    current=urljoin(current,dest);_allowed(current);continue
                if r.status_code in (401,403,404):raise SyncError('Link chưa thể tải công khai. Kiểm tra quyền Anyone with the link / chỉ xem / cho tải xuống.',300)
                if r.status_code==429:raise SyncError('Cloud đang giới hạn tải. Sẽ tự thử lại.',300)
                if not r.is_success:raise SyncError('Cloud báo lỗi tải tệp (HTTP '+str(r.status_code)+')',120)
                if 'text/html' in r.headers.get('content-type','').lower():raise SyncError('Link trả trang web thay vì JSON. Cần link tải tệp công khai được hỗ trợ.',300)
                buf=bytearray()
                for chunk in r.iter_bytes():
                    buf.extend(chunk)
                    if len(buf)>MAX_BODY:raise SyncError('Tệp không phải bản tóm tắt nhỏ Survival100.',300)
                try:return parse_file(bytes(buf))
                except (ValueError,TypeError,KeyError,AttributeError):raise SyncError('Tệp chưa hợp lệ / đang cập nhật. Sẽ giữ bản cũ.',120) from None
        raise SyncError('Cloud chuyển hướng quá nhiều lần.',300)
    except (ValueError,httpx.HTTPError):raise SyncError('Không tải được link cloud công khai; cần link tải đúng tệp hoặc kiểm tra mạng.',180) from None
    finally:
        if owned:client.close()

class CloudReader:
    def __init__(self,url):
        self.url=url;self.lock=threading.Lock();self.next=0;self.data=None;self.error=None
    def read(self,client=None,now=None):
        t=time.monotonic() if now is None else now
        with self.lock:
            if t<self.next:return self.data,self.error
            self.next=t+INTERVAL
            try:
                d=fetch_public(self.url,client)
                if d is None:self.error='Tệp đã kết nối; đang chờ worker Windows gửi số liệu đầu tiên.'
                elif self.data and (d['ts']<self.data['ts'] or d['account']['account_id']!=self.data['account']['account_id'] or d['account']['closed']<self.data['account']['closed']):self.error='Bản mới không nhất quán; giữ bản trước đã nhận.'
                else:self.data=d;self.error=None
            except SyncError as e:self.error=str(e);self.next=max(self.next,t+e.retry)
            except Exception:self.error='Không đọc được tệp cloud; sẽ giữ bản cuối nếu có.'
            return self.data,self.error

def configure():
    # Default to separate subfolder in the user's selected synced backup directory.
    # This is NOT a shared folder: only the one JSON file is to be shared.
    b=backup_folder()
    onedrive=os.environ.get('OneDrive') or os.environ.get('OneDriveCommercial') or os.environ.get('OneDriveConsumer')
    default=str(b/'WebView') if b else (str(Path(onedrive)/'Survival100-WebView') if onedrive else '')
    print('Chi xuat du lieu GIA LAP. KHONG chia se thu muc hay file ZIP backup.')
    print('Chon thu muc da dong bo OneDrive / Google Drive. De trong de dung:',default or '(chua co)')
    raw=input('Duong dan thu muc: ').strip().strip('"') or default
    if not raw:raise SystemExit('Can thu muc cloud da dang nhap va dong bo.')
    path=setup_file(Path(raw))
    LOCAL_CONFIG.write_text(json.dumps({'file':str(path)},ensure_ascii=False),encoding='utf-8')
    print('Da tao/giu tep:',path)
    print('Mo thu muc, Share DUNG tep Survival100-public.json: Anyone with the link, Can view, cho download.')
    print('Gui link chi xem TEP JSON cho ChatGPT de gan vao website. Khong gui link thu muc/ZIP hay mat khau.')
    if os.name=='nt':os.startfile(str(path.parent))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['configure','disable','status']);args=p.parse_args()
    if args.action=='configure':configure()
    elif args.action=='status':print(local_file() or 'Chua cau hinh')
    else:
        LOCAL_CONFIG.unlink(missing_ok=True)
        print('Da tat xuat file sau khi khoi dong lai worker. Link/file da chia se khong tu bi go.')
