"""Portable consistent backup of paper and tracker SQLite databases.
Use a user-selected synced folder (OneDrive/Drive etc.); never commit balances to GitHub.
This is backup/restore, NOT a multi-writer distributed database.
"""
from __future__ import annotations
import argparse,hashlib,json,os,shutil,sqlite3,tempfile,time,zipfile
from pathlib import Path
from contextlib import closing
from paper_survival import DB as PAPER_DB
from continuous_tracker import DB_PATH as TRACKER_DB
ROOT=Path(__file__).resolve().parent
CONFIG=ROOT/'paper_local_config.json'
NAME='Survival100-latest.zip'


def configured():
    env=os.environ.get('PAPER_BACKUP_DIR')
    if env:return Path(env).expanduser()
    try:
        p=json.loads(CONFIG.read_text(encoding='utf-8')).get('backup_dir')
        return Path(p).expanduser() if p else None
    except (OSError,ValueError,TypeError):return None


def digest(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()


def copy_db(src,dst):
    src=Path(src)
    if not src.is_file():return False
    # sqlite3.Connection.__exit__ commits/rolls back but does NOT close.
    # Explicitly release both handles before ZIP/archive cleanup on Windows.
    with closing(sqlite3.connect(src,timeout=15)) as db,closing(sqlite3.connect(dst,timeout=15)) as out:
        db.backup(out)
        if out.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise RuntimeError('Backup DB integrity check failed')
        out.commit()
    return True


def make_backup(folder=None,*,paper=PAPER_DB,tracker=TRACKER_DB):
    folder=Path(folder or configured() or '')
    if not folder.is_absolute():raise ValueError('Choose an absolute synced backup folder first')
    folder.mkdir(parents=True,exist_ok=True)
    # Paper state is authoritative and transaction-consistent. V5 tracker is ancillary.
    with tempfile.TemporaryDirectory(dir=folder,prefix='.survival-') as tmp:
        tmp=Path(tmp);files={}
        for name,src in [('paper.sqlite3',paper),('tracker.sqlite3',tracker)]:
            p=tmp/name
            if copy_db(src,p):files[name]=digest(p)
        if 'paper.sqlite3' not in files:raise RuntimeError('No paper ledger; no empty backup written')
        meta={'version':1,'ts':int(time.time()),'sha256':files}
        archive=tmp/'backup.zip'
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=4) as z:
            z.writestr('manifest.json',json.dumps(meta))
            for name in files:z.write(tmp/name,name)
        latest=folder/NAME
        # Keep previous known file on disk until the new archive is complete.
        if latest.exists():
            previous=folder/'Survival100-previous.zip'
            # Rename previous generation; never delete the sole verified archive before replacement.
            try:
                shutil.copyfile(latest,tmp/'previous.zip');os.replace(tmp/'previous.zip',previous)
            except OSError:pass
        os.replace(archive,latest)
        return meta


def restore(folder=None,*,paper=PAPER_DB,tracker=TRACKER_DB):
    folder=Path(folder or configured() or '')
    if not folder.is_absolute():raise ValueError('Choose the same synced backup folder')
    targets={'paper.sqlite3':Path(paper),'tracker.sqlite3':Path(tracker)}
    if targets['paper.sqlite3'].exists():raise RuntimeError('Local paper DB already exists; refusing to overwrite/reset account')
    archive=folder/NAME
    if not archive.is_file():archive=folder/'Survival100-previous.zip'
    if not archive.is_file():raise FileNotFoundError('No verified backup in selected folder')
    with tempfile.TemporaryDirectory() as td,zipfile.ZipFile(archive) as z:
        td=Path(td);manifest=json.loads(z.read('manifest.json'));sha=manifest.get('sha256',{})
        if manifest.get('version')!=1 or 'paper.sqlite3' not in sha:raise RuntimeError('Invalid backup manifest')
        for name,expected in sha.items():
            if name not in targets:raise RuntimeError('Unexpected backup member')
            info=z.getinfo(name)
            if info.file_size>512*1024*1024:raise RuntimeError('Backup member too large')
            p=td/name
            with z.open(name) as src,open(p,'wb') as dst:
                for b in iter(lambda:src.read(1024*1024),b''):dst.write(b)
            if digest(p)!=expected:raise RuntimeError('Backup checksum mismatch')
            with closing(sqlite3.connect(p)) as db:
                if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise RuntimeError('Backup integrity failed')
                if name=='paper.sqlite3' and not db.execute('SELECT 1 FROM account WHERE id=1').fetchone():raise RuntimeError('Missing paper account')
        # Never overwrite a local tracker or existing paper DB.
        for name in sha:
            target=targets[name]
            if target.exists():continue
            target.parent.mkdir(parents=True,exist_ok=True);temp=target.with_suffix('.restore-temp');temp.write_bytes((td/name).read_bytes());os.replace(temp,target)
        return manifest


def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['configure','backup','restore']);p.add_argument('--folder');args=p.parse_args()
    if args.action=='configure':
        folder=Path(args.folder or input('Duong dan thu muc dong bo OneDrive/Drive (de trong de bo qua): ').strip().strip('"')).expanduser()
        if not folder.is_absolute():print('Khong cau hinh sao luu cloud.');return
        folder.mkdir(parents=True,exist_ok=True);CONFIG.write_text(json.dumps({'backup_dir':str(folder)},ensure_ascii=False),encoding='utf-8');print('Da cau hinh:',folder)
    elif args.action=='backup':print(make_backup(args.folder))
    else:print('Da khoi phuc:',restore(args.folder))

if __name__=='__main__':main()
