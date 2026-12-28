@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
python -m pixelmail --demo serve --port 8766
pause
