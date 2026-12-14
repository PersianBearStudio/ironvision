@echo off
chcp 65001 >nul
title IronVision - Hand Control Interface
cd /d "%~dp0"

echo.
echo   ================================================
echo      I R O N V I S I O N   -   Hand Control
echo   ================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating a virtual environment...
    python -m venv .venv
    if errorlevel 1 goto :error
    echo [2/3] Installing dependencies ^(first run only, takes a few minutes^)...
    ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
    ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
    if errorlevel 1 goto :error
    echo [3/3] Setup complete.
    echo.
)

echo Starting... raise your hand in front of the camera. Press Q to quit.
echo.
".venv\Scripts\python.exe" -m ironvision %*

if errorlevel 1 (
    echo.
    echo [!] IronVision exited with an error.
    pause
    exit /b 1
)

exit /b 0

:error
echo.
echo [!] Setup failed. Make sure Python 3.10+ is installed and available as "python".
pause
exit /b 1
