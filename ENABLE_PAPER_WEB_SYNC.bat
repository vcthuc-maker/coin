@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Chay SETUP_PAPER_WINDOWS.bat truoc.
  pause
  exit /b 1
)
.venv\Scripts\python.exe paper_sync.py configure
if errorlevel 1 (
  echo Chua cau hinh dong bo. Kiem tra token va thu lai.
  pause
  exit /b 1
)
echo Khoi dong lai worker de gui du lieu gia lap len website.
pause
