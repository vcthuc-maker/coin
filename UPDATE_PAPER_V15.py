"""V15 in-place update of the existing V14 independent paper account.
No ledger reset, no new credentials, no changes to task scheduling.
Run only after stopping worker and dashboard.
"""
from __future__ import annotations
import hashlib, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
BASE='https://raw.githubusercontent.com/vcthuc-maker/coin/d3bea4264ab281c7cca78d1d48a7cabc1eb93302/'
FILES={'paper_adaptive.py': '352bf9cfdd4ac63e6dc052920da8e5318a611b312295c85e2728a15bc15ead65', 'paper_survival.py': 'a6f3f5c0a2238dfd1579e85a63828a2ba8dc6521e8318672d18646b9521aa390', 'paper_worker.py': '6822dfc4013ccc95ee4186c4ae515677c13f127fa78103f0636b49a4940ea7d8', 'paper_ui.py': '52eff324b7260ba885e4ebf8246fc7b614b926a72cb1ffd975c262a25bf7569a', 'paper_sync.py': 'da16b25e1cc6853b6e124eaf4d0e3f5db99af72907f0483e16179d66800b7c27', 'app.py': 'ee833c8e6d70e786ec178e6fbaf3bd0da154744810a53f854813b73b3f12c0f5', 'paper_dashboard.py': '301f5759e80886cc988d0bcde008260933ceda106b76ae106d85cc5672d095b1', 'test_paper_v13.py': 'ace5fc346247fa7655d5bba9d2a174f90a03bf5a305e6fb2abe41766dbc5aec2', 'test_paper_v121.py': 'e840e3c0d274ee479c425d5e04b701cc5951b4fd31e885795a3bf87d4d55a44f', 'test_paper_v15.py': '4d756415235e1f9f43279ae8715def6a09d6993c37667391e44532b83f7d15cf', 'SURVIVAL100_V15.md': '43dd2b86985376a9a9846c39fd5f274b9597c540ca88c1f3bd91a297c326e9e7', 'README.md': '5e013a60bc3735f5adeced5f56c1c2abbab9f250d08ac49059f507a4859a5b90', 'mexc_gainer_seed.json': 'f046482e1fbc73d6e63b0ae3c722dd0b9bbd2f254fd954773a934122e84c72ee'}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def download(stage):
    for name,expected in FILES.items():
        print('Download:',name,flush=True)
        subprocess.run(['curl.exe','--fail','--location','--retry','2','--max-time','60','--output',str(stage/name),BASE+name+'?sha256='+expected],check=True)
        if sha(stage/name)!=expected:raise RuntimeError('Checksum mismatch: '+name+'; no update applied.')

def update():
    if os.name!='nt':raise RuntimeError('This updater is designed for Windows.')
    if not (ROOT/'.venv'/'Scripts'/'python.exe').is_file():raise RuntimeError('Run from the installed coin-main folder with its .venv.')
    if not (ROOT/'paper_worker.py').is_file():raise RuntimeError('Installed program not found.')
    # Use the existing worker's lock and SQLite backup code; never delete its ledger.
    from paper_worker import single_worker, ENGINE_REVISION
    if ENGINE_REVISION not in (16,17):raise RuntimeError("Requires existing V14 (engine 16); update to V14 first.")
    from paper_survival import DB, connect, load_account
    from paper_backup import make_backup
    if not DB.is_file():raise RuntimeError('Existing paper account DB not found. Keep account safe; contact support before updating.')
    if shutil.disk_usage(ROOT).free<max(200*1024**2,3*DB.stat().st_size):raise RuntimeError('Insufficient disk space to stage and back up the ledger; free disk space first.')
    with tempfile.TemporaryDirectory(prefix='.v15-stage-',dir=ROOT) as td:
        stage=Path(td)
        for source in ROOT.glob('*.py'):
            shutil.copy2(source,stage/source.name)
        download(stage)
        print('Running staged tests (no live account changes)...',flush=True)
        env=os.environ.copy()
        for key in ('PAPER_DB','PAPER_SNAPSHOT','PREPUMP_TRACKER_DB','PAPER_BACKUP_DIR','PYTHONPATH'):env.pop(key,None)
        subprocess.run([sys.executable,'-B','-m','unittest','-q','test_paper_survival','test_paper_sync','test_paper_cloudfile','test_paper_short','test_dump_scanner','test_paper_v96','test_paper_v97','test_paper_v10','test_paper_v11','test_paper_v111','test_paper_v12','test_paper_v121','test_paper_v13','test_paper_campaign','test_paper_v14','test_paper_v15','test_continuous_tracker'],cwd=stage,env=env,check=True)
        # If worker was restarted by Task Scheduler, refuse to overwrite files.
        with single_worker(DB):
            with connect(DB) as db:
                account=load_account(db)
                if account.get('campaign')!='v13-independent-1' or not account.get('account_id'):
                    raise RuntimeError('Existing independent V13 account required; no update applied.')
            saved=ROOT/'update-backups'/('pre-v15-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid()))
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
        print('UPDATE V15 OK. Restart the Worker; the existing independent ledger is preserved. No reset.')
        print('Backup:',saved)
        print('Start again: schtasks /Run /TN "PrePump-Survival100-Paper"')
        print('Dashboard: RUN_PAPER_DASHBOARD.bat')

if __name__=='__main__':
    try:update()
    except Exception as exc:
        print('UPDATE NOT COMPLETED:',exc)
        print('Do not delete data or .venv; if worker is active, stop it with Ctrl+C and retry.')
        sys.exit(1)

