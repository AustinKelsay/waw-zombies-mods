@echo off
setlocal DisableDelayedExpansion
call "%~dp0play.cmd" "%~1" join
exit /b %errorlevel%
