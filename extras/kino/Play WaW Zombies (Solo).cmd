@echo off
setlocal DisableDelayedExpansion
call "%~dp0play.cmd" "%~1" solo
exit /b %errorlevel%
