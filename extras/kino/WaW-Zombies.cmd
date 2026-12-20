@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
if not exist "runtime\python.exe" (
    echo Extract the entire Windows Friend Kit, including runtime.
    pause
    exit /b 1
)
runtime\python.exe gui.py %*
