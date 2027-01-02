"""V15.2 in-place expanded sampling update of the existing V15/V15.1 independent paper account.
No ledger reset, no new credentials, no changes to task scheduling.
Run only after stopping worker and dashboard.
"""
from __future__ import annotations
import hashlib, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
BASE='https://raw.githubusercontent.com/vcthuc-maker/coin/1d7c945a0c8083c6198d015c365fb5a6d0981eb2/'
FILES={'paper_survival.py': '5811473cbd8a825897f2e56a74c48e52e894fe188f96de0cdfc532f7c5229d4b', 'paper_adaptive.py': '9a4ca41ddfa50286c0e741fcb94db010b5ae61b19816ef1cbcf9461e125d559f', 'paper_worker.py': '8f16920a92f7527fab577508d8c0dbfd67d7f7b0282661b954ddeca38d4d6483', 'paper_ui.py': '6b91f08f53724ab0eda872fa68883c5b93388ffdca77120f866e230249fc3cd8', 'paper_sync.py': '77e97f74aec69aae8faa007df681d0cd41191e9affdae5079cb346cc2848fc66', 'paper_flow_study.py': '32daffa70d1861e79d9f49ad2c58cc7222d6e8b03876e225b28e07671f19483c', 'test_paper_v151.py': '0e5ef09f9d95a66eae39d0f728c30b2b03a425cc43e21c722de5d3c4a314920e', 'test_paper_v152.py': 'd5ffd3debcc884cce257c61eb774dc5aa4b8f52b0cabaea8658a4cdc737f8dfc', 'SURVIVAL100_V151.md': '856eb90e6ff93dc50b4523a240f394020efffb39e7e34f8aeed5c591b264a785', 'SURVIVAL100_V152.md': '1852c4083052d54836b429de4caa729a8a3131c52b8c5bace86f5455a2301855', 'README.md': '5fbca992424039840f4bfbd75cac9e282118074c610b006bba669707c82ec426', 'mexc_gainer_seed.json': 'f046482e1fbc73d6e63b0ae3c722dd0b9bbd2f254fd954773a934122e84c72ee', 'test_update_v151.py': 'efa01905dfc8c4862ac8c634a970de7712d4f761871111c2648979f8b18ed139', 'test_update_v152.py': 'd4004957972054e9f96192433c6825c226a73e16e10a1c7ab57002e0bbf2176e'}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def download(stage):
    for name,expected in FILES.items():
        print('Download:',name,flush=True)
        subprocess.run(['curl.exe','--fail','--location','--retry','2','--max-time','60','--output',str(stage/name),BASE+name+'?sha256='+expected],check=True)
        if sha(stage/name)!=expected:raise RuntimeError('Checksum mismatch: '+name+'; no update applied.')

def prepare_stage(stage):
    # Installed code is copied first; all required non-Python fixtures are
    # explicitly part of the checksum-verified download manifest.
    for source in ROOT.glob('*.py'):
        shutil.copy2(source,stage/source.name)
    download(stage)

def run_staged_tests(stage):
    print('Running staged tests (no live account changes)...',flush=True)
    env=os.environ.copy()
    for key in ('PAPER_DB','PAPER_SNAPSHOT','PREPUMP_TRACKER_DB','PAPER_BACKUP_DIR','PYTHONPATH'):env.pop(key,None)
    subprocess.run([sys.executable,'-B','-m','unittest','-q','test_paper_survival','test_paper_sync','test_paper_cloudfile','test_paper_short','test_dump_scanner','test_paper_v96','test_paper_v97','test_paper_v10','test_paper_v11','test_paper_v111','test_paper_v12','test_paper_v121','test_paper_v13','test_paper_campaign','test_paper_v14','test_paper_v15','test_paper_v151','test_paper_v152','test_continuous_tracker'],cwd=stage,env=env,check=True)

def update():
    if os.name!='nt':raise RuntimeError('This updater is designed for Windows.')
    if not (ROOT/'.venv'/'Scripts'/'python.exe').is_file():raise RuntimeError('Run from the installed coin-main folder with its .venv.')
    if not (ROOT/'paper_worker.py').is_file():raise RuntimeError('Installed program not found.')
    # Use the existing worker's lock and SQLite backup code; never delete its ledger.
    from paper_worker import single_worker, ENGINE_REVISION
    if ENGINE_REVISION != 17:raise RuntimeError('Requires existing V15 (engine 17); update to V15 first.')
    from paper_survival import DB, connect, load_account
    from paper_backup import make_backup
    if not DB.is_file():raise RuntimeError('Existing paper account DB not found. Keep account safe; contact support before updating.')
    if shutil.disk_usage(ROOT).free<max(200*1024**2,3*DB.stat().st_size):raise RuntimeError('Insufficient disk space to stage and back up the ledger; free disk space first.')
    with tempfile.TemporaryDirectory(prefix='.v152-stage-',dir=ROOT) as td:
        stage=Path(td)
        prepare_stage(stage)
        run_staged_tests(stage)
        # If worker was restarted by Task Scheduler, refuse to overwrite files.
        with single_worker(DB):
            with connect(DB) as db:
                account=load_account(db)
                if account.get('campaign')!='v13-independent-1' or not account.get('account_id'):
                    raise RuntimeError('Existing independent V13 account required; no update applied.')
            saved=ROOT/'update-backups'/('pre-v152-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid()))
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
        print('UPDATE V15.2 OK. Restart the Worker; the existing independent ledger is preserved. No reset.')
        print('Backup:',saved)
        print('Start again: schtasks /Run /TN "PrePump-Survival100-Paper"')
        print('Dashboard: RUN_PAPER_DASHBOARD.bat')

if __name__=='__main__':
    try:update()
    except Exception as exc:
        print('UPDATE NOT COMPLETED:',exc)
        print('Do not delete data or .venv; if worker is active, stop it with Ctrl+C and retry.')
        sys.exit(1)

