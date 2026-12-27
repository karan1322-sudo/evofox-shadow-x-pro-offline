@echo off
title EvoFox Shadow X Pro (Offline)
cd /d "%~dp0"

where python >nul 2>nul
if %errorlevel%==0 (
    python server.py --open
    goto :end
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 server.py --open
    goto :end
)

echo Python 3 was not found in PATH.
echo Install Python 3 from https://www.python.org/ or run: winget install Python.Python.3.12
pause
:end
