@echo off
setlocal DisableDelayedExpansion
call "%~dp0play.cmd" "%~1" host
exit /b %errorlevel%
