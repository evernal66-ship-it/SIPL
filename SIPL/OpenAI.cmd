@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
".\runtime\python.exe" -B -X utf8 launch.py --openai
set "STATUS=%ERRORLEVEL%"
if not "%STATUS%"=="0" if not defined SIGNALDESK_NO_PAUSE pause
endlocal & exit /b %STATUS%
