@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
".\runtime\python.exe" -B -X utf8 check_local.py
set "STATUS=%ERRORLEVEL%"
if not defined SIGNALDESK_NO_PAUSE pause
endlocal & exit /b %STATUS%
