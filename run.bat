@echo off
cd /d "%~dp0"
if not exist bin\ProcLoopback.exe call build_helper.bat
.venv\Scripts\python app.py
pause
