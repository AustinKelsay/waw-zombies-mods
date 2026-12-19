@echo off
setlocal DisableDelayedExpansion
call "%~dp0play.cmd" "%~1" setup
exit /b %errorlevel%
