@echo off
REM Instalasi sekali jalan: virtualenv Python + dependensi + build helper capture.
cd /d "%~dp0"
if not exist .venv (
  py -3.12 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
call build_helper.bat
if not exist .env copy .env.example .env >nul
echo.
echo Selesai. Isi ANTHROPIC_API_KEY di file .env, lalu jalankan run.bat
pause
