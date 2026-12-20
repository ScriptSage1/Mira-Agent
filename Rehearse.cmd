@echo off
setlocal
cd /d "%~dp0backend" || exit /b 1
".venv\Scripts\python.exe" -B rehearse.py
if errorlevel 1 pause
