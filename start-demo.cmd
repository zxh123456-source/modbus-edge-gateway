@echo off
cd /d "%~dp0"
echo Starting FreeRTOS and the local gateway in WSL Ubuntu
echo Open http://127.0.0.1:8765/ when the URL appears below.
wsl.exe -d Ubuntu -- bash start-demo.sh
pause
