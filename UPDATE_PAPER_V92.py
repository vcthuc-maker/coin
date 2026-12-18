"""In-place Windows V9.2 update: verified source, staged tests, ledger backup.
No changes to Python installation, scheduled task, credentials, or data paths.
Run after stopping the paper worker and local dashboard."""
from __future__ import annotations
import hashlib, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
BASE='https://raw.githubusercontent.com/vcthuc-maker/coin/main/'
FILES={'paper_survival.py': '8cd56913663d92587754325260150185d18678bb6677475dccb5ac92c65ca2b0', 'paper_market.py': '37764fe169349815d05e0d8f743f7e3513fcc4add546e8e3284528d77bcb5ece', 'paper_worker.py': 'f990f28edcfb9c1cebca28ea099501c5153ade13fe6e16cae921e7d3b3d54b82', 'paper_ui.py': '4f4dffdb20e91df29fa67323de822be9ca3a4165217076f6c62adf69de7eea1d', 'paper_sync.py': '997204e427233d480b65edd9459e1ef83307a97a8ff7d3397078a75e72a70646', 'paper_backup.py': 'de3ffff04063cc1c7da366944d8056b0f816da659eeb2d439499b7990d58e0f3', 'test_paper_survival.py': '16ff0e479f8b5879bcf58ac7dd476849b7f17adc40d7e0bb9d33827e785cf25f', 'test_paper_sync.py': '33c1eef2c3cb88217554a0124e38ff6d260d91a45ed6e0d3c54b304695061b9f', 'app.py': 'd3b5a42b49a835c80eda2074a4692f73f9f5bcfeb3751ef99a0490148f6adec7', 'SURVIVAL100_V92.md': '48817a55777f60636e194b20b5c571fff65f72ef458afffba4c55778ba8f34fd'}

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
    with tempfile.TemporaryDirectory(prefix='.v92-stage-',dir=ROOT) as td:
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
            saved=ROOT/'update-backups'/('pre-v92-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid()))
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
        print('UPDATE V9.2 OK. Account DB, cloud configuration and Windows task preserved.')
        print('Backup:',saved)
        print('Start again: schtasks /Run /TN "PrePump-Survival100-Paper"')
        print('Dashboard: RUN_PAPER_DASHBOARD.bat')

if __name__=='__main__':
    try:update()
    except Exception as exc:
        print('UPDATE NOT COMPLETED:',exc)
        print('Do not delete data or .venv; if worker is active, stop it with Ctrl+C and retry.')
        sys.exit(1)
