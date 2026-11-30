@echo off
rem FileGuard agent setup. Double-click this file, or run it from any prompt.
rem It asks for the console address and whether this machine is a workstation or a file server,
rem then installs, restarts and reports. No PowerShell knowledge is needed.
setlocal
rem Arguments are passed straight through, so the command the console hands out installs without
rem asking anything: Setup-FileGuard.cmd -ServerUrl "https://..." -EnrollToken "..." [-Role fileserver]
set "SCRIPT=%~dp0deploy\windows\Setup-FileGuard.ps1"
if not exist "%SCRIPT%" (
  echo Could not find "%SCRIPT%". Run this file from the folder you downloaded.
  pause
  exit /b 1
)
net session >nul 2>&1
if errorlevel 1 (
  echo Asking Windows for administrator rights...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%" %*
echo.
pause
