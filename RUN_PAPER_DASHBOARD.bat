@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Chay SETUP_PAPER_WINDOWS.bat truoc.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m streamlit run paper_dashboard.py --server.address 127.0.0.1 --server.port 8501
