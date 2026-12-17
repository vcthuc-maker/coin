@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  where py >nul 2>nul
  if errorlevel 1 (
    python -m venv .venv || goto fail
  ) else (
    py -3 -m venv .venv || goto fail
  )
)
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto fail
.venv\Scripts\python.exe -m unittest -q test_paper_survival test_paper_sync test_paper_cloudfile || goto fail
.venv\Scripts\python.exe paper_backup.py configure || goto fail
echo De xem tu xa khong token, chay ENABLE_PAPER_ONEDRIVE_SYNC.bat mot lan.
echo Neu da co GitHub token, co the dung ENABLE_PAPER_WEB_SYNC.bat.
echo SETUP OK. Chay RUN_PAPER_WORKER.bat va RUN_PAPER_DASHBOARD.bat.
echo Neu chuyen may, CHAY RESTORE_PAPER_WINDOWS.bat truoc worker.
pause
exit /b 0
:fail
echo Cai dat that bai. Kiem tra Python 3.12+, Internet va thu muc.
pause
exit /b 1
