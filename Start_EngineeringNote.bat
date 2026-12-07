@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if exist ".venv\Scripts\python.exe" goto check_package
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv .venv
) else (
    where python >nul 2>&1
    if errorlevel 1 goto no_python
    python -m venv .venv
)
if errorlevel 1 goto fail
:check_package
".venv\Scripts\python.exe" -c "import pymupdf" >nul 2>&1
if not errorlevel 1 goto run
 echo First run: installing the PDF engine. Internet is required for this step only.
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
:run
if /i "%~1"=="cloud" goto cloud
 echo Starting EngineeringNote v0.4.3. Keep this window open.
".venv\Scripts\python.exe" server.py --local --open-browser
if errorlevel 1 goto fail
exit /b 0
:cloud
".venv\Scripts\python.exe" migrate_local_data.py --open
exit /b %errorlevel%
:no_python
 echo Python 3.10 or later is required. Install Python from https://www.python.org/downloads/windows/ then run this file again.
 pause
 exit /b 1
:fail
 echo Setup or launch failed. Check the error messages above. If the app is already running, open http://127.0.0.1:8764/ in your browser.
 pause
 exit /b 1
