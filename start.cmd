@echo off
rem Double-click friendly wrapper: forwards -Stop / -Status to start.ps1
rem ASCII only on purpose - cmd.exe reads this file as ANSI, Chinese comments would garble.
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
set RC=%ERRORLEVEL%
if not "%RC%"=="0" pause
exit /b %RC%
