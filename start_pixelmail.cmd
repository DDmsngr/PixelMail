@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
python -m pixelmail serve --port 8765
pause
