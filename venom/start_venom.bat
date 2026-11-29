@echo off
cd /d "%~dp0"
echo ==================================================
echo   Project VENOM - Zero-Dependency Launcher
echo ==================================================

set "PY_CMD="

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 --version >nul 2>nul
    if %errorlevel%==0 set "PY_CMD=py -3"
)

if "%PY_CMD%"=="" (
    for %%D in ("%LocalAppData%\Programs\Python\Python313\python.exe" "%LocalAppData%\Programs\Python\Python312\python.exe" "%LocalAppData%\Programs\Python\Python311\python.exe" "%LocalAppData%\Programs\Python\Python310\python.exe" "C:\Python312\python.exe" "C:\Python311\python.exe") do (
        if exist %%D (
            set "PY_CMD=%%~D"
            goto :found_py
        )
    )
)

if "%PY_CMD%"=="" (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        echo %%P | findstr /i "WindowsApps" >nul
        if errorlevel 1 (
            set "PY_CMD=%%P"
            goto :found_py
        )
    )
)

:found_py
if "%PY_CMD%"=="" (
    echo [INFO] Python 3 not found. Opening standalone Browser Edition...
    echo [INFO] You can also install Python via: winget install -e --id Python.Python.3.12
    start "" "%~dp0index.html"
    exit /b 0
)

echo [OK] Python: %PY_CMD%
echo [OK] Starting Project VENOM (Zero pip dependencies) at http://127.0.0.1:8000
echo [OK] Please open http://127.0.0.1:8000 in Chrome or Edge.
start "" "http://127.0.0.1:8000"
%PY_CMD% venom_brain.py
pause
