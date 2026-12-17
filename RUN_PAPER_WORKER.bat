@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Chay SETUP_PAPER_WINDOWS.bat truoc.
  exit /b 1
)
.venv\Scripts\python.exe paper_worker.py
exit /b %ERRORLEVEL%
