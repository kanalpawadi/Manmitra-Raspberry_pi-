@echo off
title MannMitra
cd /d "%~dp0device"

if not exist "..\.venv\Scripts\python.exe" (
    echo Virtual environment not found at "%~dp0.venv"
    echo Please set up .venv first.
    pause
    exit /b 1
)

"..\.venv\Scripts\python.exe" -m mannmitra
if errorlevel 1 (
    echo.
    echo MannMitra exited with an error.
    pause
)
