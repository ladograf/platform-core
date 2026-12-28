@echo off
setlocal EnableExtensions
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "PY=%ROOT%\runtime\python\python.exe"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"

if not exist "%PY%" (
    echo [platform-core] Portable Python runtime was not found.
    echo [platform-core] Building it before updating skills...
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\scripts\build-portable-win.ps1"
    if errorlevel 1 (
        echo [platform-core] Runtime build failed. See the messages above.
        exit /b 1
    )
)

if not exist "%PY%" (
    echo [platform-core] Embedded Python is missing: "%PY%"
    exit /b 1
)

pushd "%ROOT%" >nul
"%PY%" "%ROOT%\core\skills_manager\sync.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
popd >nul
exit /b %EXIT_CODE%
