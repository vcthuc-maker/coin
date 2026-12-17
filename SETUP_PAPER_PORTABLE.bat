@echo off
setlocal
cd /d "%~dp0"
rem CPython NuGet distribution, extracted locally. No MSI, admin, PATH changes.
rem Official Python docs: https://docs.python.org/3.14/using/windows.html#the-nuget-org-packages
set "PYROOT=.portable-python\python"
set "PYEXE=%PYROOT%\tools\python.exe"
if not exist "paper_worker.py" (
  echo Hay dat file BAT trong thu muc coin-main da giai nen.
  goto fail
)
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys; sys.exit(not ((3,12) <= sys.version_info[:2] < (3,15)))" >nul 2>nul
  if not errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip --version >nul 2>nul
    if not errorlevel 1 goto install
  )
)
if not exist "%PYEXE%" goto download
"%PYEXE%" --version
if errorlevel 1 goto download
goto venv
:download
echo [1/4] Tai CPython 3.14.11 chinh thuc tu NuGet...
if not exist ".portable-python" mkdir ".portable-python"
curl.exe --fail --location --retry 2 --proto "=https" --output ".portable-python\python.zip" "https://api.nuget.org/v3-flatcontainer/python/3.14.11/python.3.14.11.nupkg"
if errorlevel 1 goto fail
echo [2/4] Giai nen Python cuc bo...
powershell.exe -NoProfile -Command "Expand-Archive -LiteralPath '.portable-python\python.zip' -DestinationPath '.portable-python\python' -Force"
if errorlevel 1 goto fail
if not exist "%PYEXE%" goto fail
"%PYEXE%" --version || goto fail
:venv
echo [3/4] Tao moi truong Python rieng...
if exist ".venv" (
  echo Giu lai moi truong cu, chi doi ten .venv; KHONG sua data.
  ren ".venv" ".venv_previous_%RANDOM%" || goto fail
)
"%PYEXE%" -m venv --without-pip ".venv" || goto fail
"%PYEXE%" -m pip --version >nul 2>nul
if errorlevel 1 "%PYEXE%" -m ensurepip --upgrade
"%PYEXE%" -m pip --python ".venv\Scripts\python.exe" install pip || goto fail
:install
echo [4/4] Cai thu vien va chay kiem thu...
call SETUP_PAPER_WINDOWS.bat
exit /b %ERRORLEVEL%
:fail
echo THONG BAO: Chua cai duoc Python portable. Gui anh loi de kiem tra.
echo Khong xoa thu muc data. Khong vo hieu hoa bao mat Windows.
pause
exit /b 1
