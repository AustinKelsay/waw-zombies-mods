@echo off
setlocal DisableDelayedExpansion
echo Send the private invite to one friend. Keep this window open.
call "%~dp0play.cmd" "%~1" host
exit /b %errorlevel%
