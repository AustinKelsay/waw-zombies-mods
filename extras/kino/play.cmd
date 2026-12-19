@echo off
setlocal DisableDelayedExpansion
set "MODS=%LOCALAPPDATA%\Activision\CoDWaW\mods"
set "GAME=%ProgramFiles(x86)%\Steam\steamapps\common\Call of Duty World at War\CoDWaW.exe"
if not "%~1"=="" set "GAME=%~f1"
if not exist "%GAME%" (
    echo Drag your Steam CoDWaW.exe onto this launcher.
    pause
    exit /b 1
)
for %%G in ("%GAME%") do (
    if /i not "%%~nxG"=="CoDWaW.exe" exit /b 1
    set "DIR=%%~dpG."
)
set "PY=py -3"
where py >nul 2>nul || set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 (
    echo Python 3.11 or newer is required.
    pause
    exit /b 1
)
if not exist "%MODS%\waw_gauntlet\kino\" (
    %PY% "%~dp0build.py" --kino "%MODS%\kinodertoten_updated" --release "%MODS%\waw_gauntlet" --mods "%MODS%"
    if errorlevel 1 goto failed
)
%PY% "%~dp0play.py" --game "%DIR%" --coop
if not errorlevel 1 exit /b 0
:failed
echo Check the required builds in README.md.
pause
exit /b 1
