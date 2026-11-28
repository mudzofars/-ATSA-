@echo off
title ATSA
cd /d "%~dp0"
echo ATSA berjalan. Tutup jendela ini untuk menghentikan aplikasi.
echo.
python\python.exe app.py
if errorlevel 1 pause
