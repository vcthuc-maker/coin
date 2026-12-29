@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Missing installed Python environment. Run SETUP_PAPER_WINDOWS.bat first.
  exit /b 1
)
.venv\Scripts\python.exe paper_research.py %*
if errorlevel 1 exit /b 1
echo Research report saved separately. Refresh the local dashboard.
