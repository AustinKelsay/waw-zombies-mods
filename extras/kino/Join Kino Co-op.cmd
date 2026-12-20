@echo off
setlocal DisableDelayedExpansion
echo Have your private invite ready. Paste it only at the prompt.
call "%~dp0play.cmd" "%~1" join
exit /b %errorlevel%
