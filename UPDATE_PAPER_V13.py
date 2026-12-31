"""In-place Windows V13 MEXC Research update: verified source, staged tests, ledger backup.
No changes to Python installation, scheduled task, credentials, or data paths.
Run after stopping the paper worker and local dashboard."""
from __future__ import annotations
import hashlib, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
BASE='https://raw.githubusercontent.com/vcthuc-maker/coin/main/'
FILES={'paper_survival.py': 'c79ccc703e19923db9aad84e2e0d9610e6dfc337c27ee7ec66cc72409db4f1a1', 'paper_market.py': '2635fbdc7b59f85c3178704cbe0d60b77f3a500156a6fc736916a82d49b8dcef', 'paper_worker.py': '8b93cf0e11e9ed870e68746e9aa5b449087b4adc77142500be41903a72fe1076', 'paper_ui.py': '7d3da2b0916e4b6ace4123fc7b768fa31b0d150e9946bbd59ea04ee681391c7a', 'paper_sync.py': 'e50fddd66ab892cde83ccb0e2395b2e858ad01ab169add668e3b4df14e641a42', 'paper_backup.py': 'de3ffff04063cc1c7da366944d8056b0f816da659eeb2d439499b7990d58e0f3', 'test_paper_survival.py': '3b00cf27e2363b98a4f185476cdf27c2822369a24a2811bdf1b44dbf7fe8576a', 'test_paper_sync.py': '583528dbdbd39c656929b508637d3a7dbb5f896def5aad2558907998be93a2d9', 'test_paper_cloudfile.py': '6802806cad48aff1674c252a1d6e47c52f87fa90aecfda4f2a48624e80687dfd', 'app.py': 'a80e30fcedd3edef6894d617ad81b7b7fced2711af641b0f3cd7aa0558bea41f', 'dump_scanner.py': '857903fa2aebe84eaf576a3e76c577ff1651c1c90145543eb8fbfa44b83f16fe', 'test_paper_short.py': '7393ac49d95e60dbf562de9b43e943f2d92fc63a1f8d7d8e62d15ddb8b1d63a6', 'test_dump_scanner.py': '432e4b5ee09cbdbe60a0a5b0eac6460b637a5fd875887c3b9075230f86ef6062', 'test_paper_v96.py': '276723617247d454a77a18ac19e19560016c0daf14a171f2e354afefa90cfe31', 'paper_cloudfile.py': '50af0fd09e0e193b27a6acc36dddd2d523bac9e88617aeb5e61d436fa5cfca0a', 'test_paper_v97.py': '9877c2bf4415c83930ec82843be82a80780ea6945549bf53d371ba2af1ef0267', 'paper_adaptive.py': '2ff072bd1c869aaba679b5fe63d5ffe7ea346642fd271c520f23d658be509f65', 'test_paper_v10.py': '08af688aa87276bda52c0c51b3a4fd3c388d8513a589f4566bcbdd64a68c2df3', 'SURVIVAL100_V10.md': 'fdf8d7251d3e722a89cab38dd938147a7a9ff88e4b2db50bcbe1dc813a04ab25', 'paper_capacity.py': 'd2e3baddb068e98d938be2c3f2a8a401b4a228a5fc780d0fc9ce2863dfe77795', 'paper_research.py': 'a9e47395694b95fe666741a731a42a6deac9cfeebb42a297481a32ce4aeff409', 'RUN_PAPER_RESEARCH.bat': '5ae4f8eeddb53f64453500539e811e987ade94fbb5aabf8ddc3971ea4c41974a', 'test_paper_v11.py': '7653ffb0fcf686ede7a285c33532be943f66b987771240f36fd512378f68253e', 'SURVIVAL100_V11.md': '8c11b476d5329485771a0c8483d012a3f3dab72c6eafb83d9bfa2f915e58d25c', 'test_paper_v111.py': '54999d0ec2fb218890f21402348c07fbdc6e24133fc9bcb24988433d9e607104', 'SURVIVAL100_V111.md': '6cb76ab5c6c91c2846ad3ab06e375d9dc10511dee077f838d1172e69557b7c5e', 'mexc_top_gainers.py': '9875f0b84f31666ddcb31c1b965bf10f79e770638bfa777dea997df2264ab70f', 'mexc_gainer_seed.json': 'f046482e1fbc73d6e63b0ae3c722dd0b9bbd2f254fd954773a934122e84c72ee', 'paper_gainers.py': '3bd84cf69b9cc1c7a11744203c3c91aa6c77c3951ed04937bb632c0ee85178dc', 'test_paper_v12.py': '5fe0a679abaca306e257e765b351ef1059735213edde6dbb19bad13be3b8d911', 'SURVIVAL100_V12.md': 'a8e8abbbf4dd3f6cfd98f8380d0bdba1ba74199ce95d5e1be8611ee532411f63', 'test_paper_v121.py': 'd9f3739128c618770562ea1ffc86331678a7a7222f9d3bbabed80a2a2c1eeaab', 'SURVIVAL100_V121.md': 'cd70d1ea64637c79d3225cd010d5b5195d91672b760e466964ca2440fe946f6a', 'paper_v13.py': '586eb4e010922a42af7f7aa69faba977b64c8a590f120e273498acc2c562b8ec', 'test_paper_v13.py': 'a262a33fa1edca1b844658defea150f6df98aaf5910ad15a912f71d1eeac71f2', 'SURVIVAL100_V13.md': 'e76c71dd054916d71089398ac9455a101205cf1ab7cb3cb1cbc98dc154b35a59'}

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
    if shutil.disk_usage(ROOT).free<max(200*1024**2,3*DB.stat().st_size):raise RuntimeError('Insufficient disk space to stage and back up the ledger; free disk space first.')
    with tempfile.TemporaryDirectory(prefix='.v13-stage-',dir=ROOT) as td:
        stage=Path(td)
        for source in ROOT.glob('*.py'):
            shutil.copy2(source,stage/source.name)
        download(stage)
        print('Running staged tests (no live account changes)...',flush=True)
        env=os.environ.copy()
        for key in ('PAPER_DB','PAPER_SNAPSHOT','PREPUMP_TRACKER_DB','PAPER_BACKUP_DIR','PYTHONPATH'):env.pop(key,None)
        subprocess.run([sys.executable,'-B','-m','unittest','-q','test_paper_survival','test_paper_sync','test_paper_cloudfile','test_paper_short','test_dump_scanner','test_paper_v96','test_paper_v97','test_paper_v10','test_paper_v11','test_paper_v111','test_paper_v12','test_paper_v121','test_paper_v13'],cwd=stage,env=env,check=True)
        # If worker was restarted by Task Scheduler, refuse to overwrite files.
        with single_worker(DB):
            saved=ROOT/'update-backups'/('pre-v13-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid()))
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
        print('UPDATE V13 OK. Account DB, cloud configuration and Windows task preserved.')
        print('Backup:',saved)
        print('Start again: schtasks /Run /TN "PrePump-Survival100-Paper"')
        print('Dashboard: RUN_PAPER_DASHBOARD.bat')

if __name__=='__main__':
    try:update()
    except Exception as exc:
        print('UPDATE NOT COMPLETED:',exc)
        print('Do not delete data or .venv; if worker is active, stop it with Ctrl+C and retry.')
        sys.exit(1)

