@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
if errorlevel 1 (pause & exit /b 1)
if not exist "frontend\dist\index.html" (echo Build frontend first & pause & exit /b 1)
".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 0.0.0.0 --port 8765
pause
