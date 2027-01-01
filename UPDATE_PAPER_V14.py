"""V14 in-place update of the independent V13 paper account.
No ledger reset, no new credentials, no changes to task scheduling.
Run only after stopping worker and dashboard.
"""
from __future__ import annotations
import hashlib, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
BASE='https://raw.githubusercontent.com/vcthuc-maker/coin/5fafdbcb7f320035a28b6fe0ffa2e157dd3f000d/'
FILES={'paper_adaptive.py': '267a67bc0fa4c27626dd0622caf21aa28225d3f0c8d05926dc46f52f84be1900', 'paper_survival.py': '3ff7d6f31a9a09a5813d75823606581f36e7e1f6ae967f5e6d3adcdc255530e9', 'paper_worker.py': '4a13c56bae3172654b219c0cb18392c61b9ca8c2d0ebac3dbf43366f56a3d935', 'paper_ui.py': '3a00aec98a2c58d7ad8a75ce326568dc25586795835da5f36d48b2d27c631292', 'paper_sync.py': '0179257dd76adcf48a3fe3525008ce0b1c81a257f38d88e04124751c869469b3', 'app.py': '2ec1b3a935e7f2fdca5800adddc94dc63fbf28929f677ef5a4d38ec9e274661e', 'paper_dashboard.py': 'f0349a862ecbde22961a0fd32718abfd4ca8abf337fc8ad19ad7948e3868802f', 'test_paper_v13.py': '82dfaa9dd25d3faf77781a0d2e63aebde6910b3d795ee487aeba024e820d3dc5', 'test_paper_v121.py': '6e426da3ef4f0b56ee0c7234c90608532ae0b018dd9a218404c6122fc91697ee', 'test_paper_v14.py': '64b20a0f43ce963a7d49c9d04916497977cf2a60d594d0f8d170298d82cdcb4f', 'SURVIVAL100_V14.md': '1c30b773996d73cb65faae5dafa36b3bc784a6c95d210febc9e59548ffd10722', 'README.md': '8da5c802078061f979fc3a5f2c85cedb6aed65c438d780fc16c94bdcd202bba3', 'mexc_gainer_seed.json': 'f046482e1fbc73d6e63b0ae3c722dd0b9bbd2f254fd954773a934122e84c72ee'}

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
    from paper_worker import single_worker
    from paper_survival import DB, connect, load_account
    from paper_backup import make_backup
    if not DB.is_file():raise RuntimeError('Existing paper account DB not found. Keep account safe; contact support before updating.')
    if shutil.disk_usage(ROOT).free<max(200*1024**2,3*DB.stat().st_size):raise RuntimeError('Insufficient disk space to stage and back up the ledger; free disk space first.')
    with tempfile.TemporaryDirectory(prefix='.v14-stage-',dir=ROOT) as td:
        stage=Path(td)
        for source in ROOT.glob('*.py'):
            shutil.copy2(source,stage/source.name)
        download(stage)
        print('Running staged tests (no live account changes)...',flush=True)
        env=os.environ.copy()
        for key in ('PAPER_DB','PAPER_SNAPSHOT','PREPUMP_TRACKER_DB','PAPER_BACKUP_DIR','PYTHONPATH'):env.pop(key,None)
        subprocess.run([sys.executable,'-B','-m','unittest','-q','test_paper_survival','test_paper_sync','test_paper_cloudfile','test_paper_short','test_dump_scanner','test_paper_v96','test_paper_v97','test_paper_v10','test_paper_v11','test_paper_v111','test_paper_v12','test_paper_v121','test_paper_v13','test_paper_campaign','test_paper_v14','test_continuous_tracker'],cwd=stage,env=env,check=True)
        # If worker was restarted by Task Scheduler, refuse to overwrite files.
        with single_worker(DB):
            with connect(DB) as db:
                account=load_account(db)
                if account.get('campaign')!='v13-independent-1' or not account.get('account_id'):
                    raise RuntimeError('Existing independent V13 account required; no update applied.')
            saved=ROOT/'update-backups'/('pre-v14-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid()))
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
        print('UPDATE V14 OK. Restart the Worker; the existing independent V13 ledger is preserved. No reset.')
        print('Backup:',saved)
        print('Start again: schtasks /Run /TN "PrePump-Survival100-Paper"')
        print('Dashboard: RUN_PAPER_DASHBOARD.bat')

if __name__=='__main__':
    try:update()
    except Exception as exc:
        print('UPDATE NOT COMPLETED:',exc)
        print('Do not delete data or .venv; if worker is active, stop it with Ctrl+C and retry.')
        sys.exit(1)

