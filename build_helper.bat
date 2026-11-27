@echo off
REM Build helper capture per-aplikasi (butuh .NET SDK 8/9: https://dotnet.microsoft.com/download)
cd /d "%~dp0native\ProcLoopback"
dotnet publish -c Release -o ..\..\bin --nologo
