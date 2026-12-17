@echo off
setlocal
cd /d "%~dp0"
rem Use a known supported Python version, not the newest default runtime.
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe -c "import sys; sys.exit(not ((3,12) <= sys.version_info[:2] < (3,15)))" >nul 2>nul
  if errorlevel 1 goto badvenv
  goto install
)
where py >nul 2>nul
if errorlevel 1 goto try_python
py -3.12 --version >nul 2>nul
if errorlevel 1 goto missing_python
py -3.12 -m venv .venv || goto fail
goto install
:try_python
python -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" >nul 2>nul
if errorlevel 1 goto missing_python
python -m venv .venv || goto fail
:install
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto fail
.venv\Scripts\python.exe -m unittest -q test_paper_survival test_paper_sync test_paper_cloudfile || goto fail
.venv\Scripts\python.exe paper_backup.py configure || goto fail
echo De xem tu xa khong token, chay ENABLE_PAPER_ONEDRIVE_SYNC.bat mot lan.
echo Neu da co GitHub token, co the dung ENABLE_PAPER_WEB_SYNC.bat.
echo SETUP OK. Chay RUN_PAPER_WORKER.bat va RUN_PAPER_DASHBOARD.bat.
echo Neu chuyen may, CHAY RESTORE_PAPER_WINDOWS.bat truoc worker.
pause
exit /b 0
:missing_python
echo Khong tim thay Python 3.12 hoat dong. Mo CMD va chay:
echo     py install 3.12
echo Hoac cai Python 3.12 tu python.org, sau do chay lai SETUP.
pause
exit /b 1
:badvenv
echo Moi truong .venv cu bi loi/khong tuong thich. Doi ten RIENG thu muc .venv thanh .venv_old.
echo Khong xoa thu muc data hay file backup. Chay lai SETUP sau khi cai Python 3.12.
pause
exit /b 1
:fail
echo Cai dat that bai. Kiem tra Python 3.12, Internet va thu muc.
pause
exit /b 1
