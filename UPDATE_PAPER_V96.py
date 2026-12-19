"""In-place Windows V9.6 update: verified source, staged tests, ledger backup.
No changes to Python installation, scheduled task, credentials, or data paths.
Run after stopping the paper worker and local dashboard."""
from __future__ import annotations
import hashlib, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
BASE='https://raw.githubusercontent.com/vcthuc-maker/coin/main/'
FILES={'paper_survival.py': '4449c7a94e9b1f071ae25d925a41fe81571adb1e3312e0524eb156656a53b4dc', 'paper_market.py': 'b70c5348016ee26aaeba853b2e736e77086b69119fce67e2fe2267b5d1f7724c', 'paper_worker.py': '71e41b7b586d6ee5267c305cad858ab752fc5ba91da55edc3c0583215d4d7bae', 'paper_ui.py': 'cacf7c21fea868bde22bb7b81bbd759b451ce8cf7e2444c97fff857effff7d60', 'paper_sync.py': '5413ee9d941264ec5473058312820d1a1342e143dd2457a6ed00f19a267126c1', 'paper_backup.py': 'de3ffff04063cc1c7da366944d8056b0f816da659eeb2d439499b7990d58e0f3', 'test_paper_survival.py': '0e8f8b0d2bac42834aec34d9ab06cbba4b8b3a17a86da4aa3b694309926a5bf4', 'test_paper_sync.py': '243b63629ae1e7639c3734848c99e01f3154e893ffa84f5e01abfc78947cf937', 'test_paper_cloudfile.py': '634f9a53f5f120ce593824b911c82bffd5022258ecb3308b6a7b0debd7b84046', 'app.py': '6a9273368871a002290d59168b848ea03b6a4ab2f6c573b8195d2fe21c2c9f3b', 'dump_scanner.py': '857903fa2aebe84eaf576a3e76c577ff1651c1c90145543eb8fbfa44b83f16fe', 'test_paper_short.py': 'f839219e0abe4df4c2ec7f54b1f63d2e0b51048e4dff50b1398a4587b914e323', 'test_dump_scanner.py': '432e4b5ee09cbdbe60a0a5b0eac6460b637a5fd875887c3b9075230f86ef6062', 'test_paper_v96.py': 'ca61dfeb80d4caef19fbfe8339c62059c147acf1fb8c376db36a525f1aadbed7', 'SURVIVAL100_V96.md': '6771a19f309effc156391f4c7dc81b74ab219d04b35d8b212f868817df2bc05e', 'paper_cloudfile.py': '50af0fd09e0e193b27a6acc36dddd2d523bac9e88617aeb5e61d436fa5cfca0a'}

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
    with tempfile.TemporaryDirectory(prefix='.v96-stage-',dir=ROOT) as td:
        stage=Path(td)
        for source in ROOT.glob('*.py'):
            shutil.copy2(source,stage/source.name)
        download(stage)
        print('Running staged tests (no live account changes)...',flush=True)
        env=os.environ.copy()
        for key in ('PAPER_DB','PAPER_SNAPSHOT','PREPUMP_TRACKER_DB','PAPER_BACKUP_DIR','PYTHONPATH'):env.pop(key,None)
        subprocess.run([sys.executable,'-B','-m','unittest','-q','test_paper_survival','test_paper_sync','test_paper_cloudfile','test_paper_short','test_dump_scanner','test_paper_v96'],cwd=stage,env=env,check=True)
        # If worker was restarted by Task Scheduler, refuse to overwrite files.
        with single_worker(DB):
            saved=ROOT/'update-backups'/('pre-v96-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid()))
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
        print('UPDATE V9.6 OK. Account DB, cloud configuration and Windows task preserved.')
        print('Backup:',saved)
        print('Start again: schtasks /Run /TN "PrePump-Survival100-Paper"')
        print('Dashboard: RUN_PAPER_DASHBOARD.bat')

if __name__=='__main__':
    try:update()
    except Exception as exc:
        print('UPDATE NOT COMPLETED:',exc)
        print('Do not delete data or .venv; if worker is active, stop it with Ctrl+C and retry.')
        sys.exit(1)

