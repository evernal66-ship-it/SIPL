@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
".\runtime\python.exe" -B -X utf8 speech_cli.py demo
set "STATUS=%ERRORLEVEL%"
if not defined SIGNALDESK_NO_PAUSE pause
endlocal & exit /b %STATUS%
