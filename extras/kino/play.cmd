@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "KINO_ACTION=--coop"
if "%~2"=="host" set "KINO_ACTION=--coop-host"
if "%~2"=="join" set "KINO_ACTION=--coop-join"
if "%~2"=="solo" set "KINO_ACTION=--mode menu"
if "%~2"=="setup" set "KINO_ACTION=--setup"
set "PY=runtime\python.exe"
if exist "%PY%" goto launch
set "PY=py -3"
where py >nul 2>nul || set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 (
    echo Extract the complete kit including runtime, or install Python 3.11 or newer.
    pause
    exit /b 1
)
:launch
if "%~1"=="" (
    %PY% play.py %KINO_ACTION%
) else (
    %PY% play.py --game "%~f1" %KINO_ACTION%
)
if errorlevel 1 (
    echo Check README.md for setup and private network help.
    echo For a failed join, check Tailscale or home Wi-Fi and ask for a fresh invite.
    pause
    exit /b 1
)
if "%KINO_ACTION%"=="--setup" pause
exit /b 0
