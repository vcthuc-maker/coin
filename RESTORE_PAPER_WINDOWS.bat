@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Chay SETUP_PAPER_WINDOWS.bat truoc.
  pause
  exit /b 1
)
echo CHI KHOI PHUC KHI MAY CU DA TAT WORKER. Khong chay dong thoi hai tai khoan.
choice /c YN /n /m "May cu da dung? Y/N: "
if errorlevel 2 exit /b 1
.venv\Scripts\python.exe paper_backup.py restore
if errorlevel 1 (
  echo Khoi phuc that bai. KHONG chay worker hay tao lai 100 USD.
  pause
  exit /b 1
)
echo Khoi phuc OK. Chay RUN_PAPER_WORKER.bat va RUN_PAPER_DASHBOARD.bat.
pause
