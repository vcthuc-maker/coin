"""In-place Windows V9 update: verified source, staged tests, ledger backup.
No changes to Python installation, scheduled task, credentials, or data paths.
Run after stopping the paper worker and local dashboard."""
from __future__ import annotations
import hashlib, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
BASE='https://raw.githubusercontent.com/vcthuc-maker/coin/main/'
FILES={'paper_survival.py': 'f908e72ab6ad596187e1703aa16acdaa0f477ba470ad09499e3edf61ead6706d', 'paper_market.py': '28f38dc896a8c1983f011c471c870e864bbe7b8196fa513c1a2875af95c1e563', 'paper_worker.py': '69ee8f93df9b64a999267732224ba43c970a0b3ea4b9661e85875ae4e6bb5344', 'paper_ui.py': '9ae1d4ab3ad096dd73ece248e336fde644c1501aae9ceff79cc395d7ca15b654', 'paper_sync.py': 'd31174e06a9476ceb094e2b32421c6fe674f616bf9f306fbe58c6232c141903f', 'paper_backup.py': 'de3ffff04063cc1c7da366944d8056b0f816da659eeb2d439499b7990d58e0f3', 'test_paper_survival.py': 'ee0587a2f47f632b148b8d251f1a04119d020e6d1176ab877d63d9d61523ff2e', 'test_paper_sync.py': '19cbdca080362066f222ad8d832ea770e3e354331f35a37984db59a66f89005c', 'app.py': '1fe9efa672b0360556247af6f2664b831cf384b5a255f240caccdab3cda0b8ec', 'SURVIVAL100_V9.md': 'eaf9cd4ec4f46f27f3072f45e698ca81ee3a4f24436bd2c00a2f572649f545d4'}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def download(stage):
    for name,expected in FILES.items():
        print('Download:',name,flush=True)
        subprocess.run(['curl.exe','--fail','--location','--retry','2','--max-time','60','--output',str(stage/name),BASE+name],check=True)
        if sha(stage/name)!=expected:raise RuntimeError('Checksum mismatch: '+name+'; no update applied.')

def update():
    if os.name!='nt':raise RuntimeError('This updater is designed for Windows.')
    if not (ROOT/'.venv'/'Scripts'/'python.exe').is_file():raise RuntimeError('Run from the installed coin-main folder with its .venv.')
    if not (ROOT/'paper_worker.py').is_file():raise RuntimeError('Installed program not found.')
    # Use the existing worker's lock and SQLite backup code; never delete its ledger.
    from paper_worker import single_worker
    from paper_survival import DB
    from paper_backup import make_backup
    if not DB.is_file():raise RuntimeError('Existing paper account DB not found. Keep account safe; contact support before updating.')
    with tempfile.TemporaryDirectory(prefix='.v9-stage-',dir=ROOT) as td:
        stage=Path(td)
        for source in ROOT.glob('*.py'):
            shutil.copy2(source,stage/source.name)
        download(stage)
        print('Running staged tests (no live account changes)...',flush=True)
        env=os.environ.copy()
        for key in ('PAPER_DB','PAPER_SNAPSHOT','PREPUMP_TRACKER_DB','PAPER_BACKUP_DIR','PYTHONPATH'):env.pop(key,None)
        subprocess.run([sys.executable,'-B','-m','unittest','-q','test_paper_survival','test_paper_sync','test_paper_cloudfile'],cwd=stage,env=env,check=True)
        # If worker was restarted by Task Scheduler, refuse to overwrite files.
        with single_worker(DB):
            saved=ROOT/'update-backups'/('pre-v9-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid()))
            saved.mkdir(parents=True,exist_ok=False)
            make_backup(saved/'ledger')
            for name in FILES:
                if (ROOT/name).is_file():shutil.copy2(ROOT/name,saved/name)
            replaced=[]
            try:
                for name in FILES:
                    target=ROOT/name;temp=stage/(name+'.new')
                    shutil.copy2(stage/name,temp)
                    os.replace(temp,target);replaced.append(name)
            except BaseException:
                for name in reversed(replaced):
                    if (saved/name).exists():shutil.copy2(saved/name,ROOT/name)
                    else:(ROOT/name).unlink(missing_ok=True)
                raise
        print('UPDATE V9 OK. Account DB, cloud configuration and Windows task preserved.')
        print('Backup:',saved)
        print('Start again: schtasks /Run /TN "PrePump-Survival100-Paper"')
        print('Dashboard: RUN_PAPER_DASHBOARD.bat')

if __name__=='__main__':
    try:update()
    except Exception as exc:
        print('UPDATE NOT COMPLETED:',exc)
        print('Do not delete data or .venv; if worker is active, stop it with Ctrl+C and retry.')
        sys.exit(1)
