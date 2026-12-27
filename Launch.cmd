@echo off
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" launch.py
if errorlevel 1 pause
