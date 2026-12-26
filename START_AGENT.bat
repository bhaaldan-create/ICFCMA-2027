@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0START_AGENT.ps1"
exit /b %ERRORLEVEL%
