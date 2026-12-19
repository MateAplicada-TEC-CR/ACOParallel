@echo off
setlocal
cd /d "%~dp0"
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
set "PYTHONHOME="
set "PYTHONPATH="
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  if defined PYTHON312 (
    "%PYTHON312%" -m venv .venv
  ) else (
    py -3.12 -m venv .venv
  )
  if errorlevel 1 goto setup_error
)
"%PY%" -c "import sys;sys.exit(sys.version_info[:2] != (3,12) or sys.maxsize <= 2**32)"
if errorlevel 1 goto setup_error
if not exist ".venv\ready" (
  echo Installing verified packages into the local environment...
  "%PY%" -m pip install --disable-pip-version-check --only-binary=:all: --require-hashes -r requirements.txt
  if errorlevel 1 goto failed
  "%PY%" -m pip check
  if errorlevel 1 goto failed
  echo ready> ".venv\ready"
)
if /i "%~1"=="primary" goto primary
if /i "%~1"=="replica" goto replica
echo 1. Primary campaign
echo 2. Replication campaign
choice /c 12 /n /m "Select the campaign: "
if errorlevel 2 goto replica
:primary
set "PLAN=primary"
goto menu
:replica
set "PLAN=replica"
:menu
echo.
echo Aco Paralel / %PLAN%
echo 1. Verify inputs and hardware
echo 2. Start or resume the smoke test
echo 3. Start or resume the formal campaign
echo 4. Pause the formal campaign after the current trial
echo 5. Pause the smoke test after the current trial
echo 6. Open local output
echo 7. Exit
choice /c 1234567 /n /m "Select an action: "
if errorlevel 7 exit /b
if errorlevel 6 goto browse
if errorlevel 5 (set "ACTION=pause-smoke") else if errorlevel 4 (set "ACTION=pause") else if errorlevel 3 (set "ACTION=run") else if errorlevel 2 (set "ACTION=smoke") else set "ACTION=check"
"%PY%" -B run.py %PLAN% %ACTION%
if errorlevel 1 goto failed
goto menu
:browse
if not exist "output\%PLAN%" mkdir "output\%PLAN%"
explorer "%CD%\output\%PLAN%"
goto menu
:setup_error
echo Install 64-bit CPython 3.12 and the Python launcher, or set PYTHON312 to the executable path.
:failed
echo The action stopped. Review the messages above.
pause
exit /b 1
