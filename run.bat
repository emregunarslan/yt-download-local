@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Setup needed: create the virtual environment and install requirements.
    echo See README.md for the two setup commands.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" main.py
