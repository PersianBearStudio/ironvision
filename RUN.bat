@echo off
chcp 65001 >nul
title IronVision - Hand Control Interface
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo   IronVision is not installed yet. Starting the installer...
    echo.
    python install.py
    if errorlevel 1 goto :error
    echo.
)

".venv\Scripts\python.exe" -m ironvision %*

if errorlevel 1 (
    echo.
    echo [!] IronVision exited with an error. Run "python install.py --doctor" to diagnose.
    pause
    exit /b 1
)

exit /b 0

:error
echo.
echo [!] Installation failed.
echo     Make sure Python 3.10+ is installed and available as "python".
echo     Then run:  python install.py
pause
exit /b 1