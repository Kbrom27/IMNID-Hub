@echo off
setlocal
cd /d "%~dp0"
title IMNID Hub - Background Service Launcher

set "HUB_EXTRA_ARGS="
if /I "%~1"=="--background" set "HUB_EXTRA_ARGS=--no-browser"
if /I "%~1"=="--no-browser" set "HUB_EXTRA_ARGS=--no-browser"

:: If IMNID Hub is already running in the background tray, open UI (unless --background) and exit
tasklist /FI "IMAGENAME eq IMNID-Hub.exe" 2>NUL | find /I /N "IMNID-Hub.exe" >NUL
if "%ERRORLEVEL%"=="0" (
    if "%HUB_EXTRA_ARGS%"=="" (
        start "" "http://localhost:8085"
    )
    exit /b 0
)

:: Launch IMNID-Hub cleanly in the background (windowless System Tray)
if exist "IMNID-Hub.exe" (
    start "" "%~dp0IMNID-Hub.exe" --port 8085 %HUB_EXTRA_ARGS%
    exit /b 0
) else if exist "run_hub.py" (
    where pythonw >NUL 2>&1
    if "%ERRORLEVEL%"=="0" (
        start "" pythonw "%~dp0run_hub.py" --port 8085 %HUB_EXTRA_ARGS%
    ) else (
        start "IMNID Hub Service" /min python "%~dp0run_hub.py" --port 8085 %HUB_EXTRA_ARGS%
    )
    exit /b 0
) else (
    echo [ERROR] IMNID-Hub.exe was not found in %~dp0
    pause
    exit /b 1
)
