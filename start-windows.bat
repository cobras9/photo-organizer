@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (echo Install Python 3.11+ first & pause & exit /b 1)
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
if errorlevel 1 (pause & exit /b 1)
if not exist "frontend\dist\index.html" (echo Run npm install and npm run build in frontend & pause & exit /b 1)
echo Dashboard: http://localhost:8765 - trusted private LAN only
".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 0.0.0.0 --port 8765
pause
