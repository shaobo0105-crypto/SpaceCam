@echo off
cd /d "%~dp0.."
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "scripts\install.ps1" -EngineOnly
if errorlevel 1 echo CUDA installation failed. You can continue using Brush.
pause
