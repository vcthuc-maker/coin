@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Chay SETUP_PAPER_WINDOWS.bat truoc.
  pause
  exit /b 1
)
.venv\Scripts\python.exe paper_cloudfile.py configure
if errorlevel 1 (
  echo Chua cau hinh duoc file cloud. Kiem tra thu muc OneDrive/Google Drive.
  pause
  exit /b 1
)
echo Khoi dong lai RUN_PAPER_WORKER.bat de xuat tom tat gia lap.
pause
