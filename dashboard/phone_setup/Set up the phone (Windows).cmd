@echo off
rem OptiGate phone setup: double-click this file. It runs setup-phone.ps1 beside it.
title OptiGate phone setup
if not exist "%~dp0setup-phone.ps1" (
    echo.
    echo Unpack the whole folder first: close this window, right-click the
    echo downloaded zip file, choose Extract All, then open the new folder.
    echo.
    pause
    exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-phone.ps1"
echo.
pause
