"""In-place Windows V9.3 update: verified source, staged tests, ledger backup.
No changes to Python installation, scheduled task, credentials, or data paths.
Run after stopping the paper worker and local dashboard."""
from __future__ import annotations
import hashlib, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
BASE='https://raw.githubusercontent.com/vcthuc-maker/coin/main/'
FILES={'paper_survival.py': 'b0c5b5236f079ca2758a6b33fb69f8f7df225e90332dd6cc87242594cfee8634', 'paper_market.py': '2b3595aedc523bd7364a2ead62d7cde47aae58314fcbe8671e52b674bd6db4ec', 'paper_worker.py': '165be5f683bff797e17aa45341939b598c419f2819e28b019a34bc35d18f700b', 'paper_ui.py': '853bf32d9d665b1f297b1bd9df534341dfe3eb88364dcd59d383195d87dc905b', 'paper_sync.py': '6993c6eddfbc0251a827ade74ac16ec6c8e7e767cb60a7a7c34aa44ade340307', 'paper_backup.py': 'de3ffff04063cc1c7da366944d8056b0f816da659eeb2d439499b7990d58e0f3', 'test_paper_survival.py': '884d7094d279430d677ea395b450bcd472ae99e2952ecd7dec35324b4cf52f95', 'test_paper_sync.py': 'fa379c762ee9f329d3a8c6688a2eefb9b51293a9146b0e36b3f0737085f94dce', 'app.py': '69c92faf183b44062a22df5120ba92cf75fe1bfdacd4090d0154dd8c239f6b60', 'SURVIVAL100_V93.md': 'b2dd28e6384c1fba41ed317f04422721c48c0d31ed05b849556109d9ceda66b5'}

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
    with tempfile.TemporaryDirectory(prefix='.v93-stage-',dir=ROOT) as td:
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
            saved=ROOT/'update-backups'/('pre-v93-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid()))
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
        print('UPDATE V9.3 OK. Account DB, cloud configuration and Windows task preserved.')
        print('Backup:',saved)
        print('Start again: schtasks /Run /TN "PrePump-Survival100-Paper"')
        print('Dashboard: RUN_PAPER_DASHBOARD.bat')

if __name__=='__main__':
    try:update()
    except Exception as exc:
        print('UPDATE NOT COMPLETED:',exc)
        print('Do not delete data or .venv; if worker is active, stop it with Ctrl+C and retry.')
        sys.exit(1)
