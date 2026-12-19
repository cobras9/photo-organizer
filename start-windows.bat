@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
 echo Python launcher not found. Install Python 3.11+ and retry.
 pause
 exit /b 1
)
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
if not exist "frontend\dist\index.html" (
 echo Frontend not built. See README: run npm install and npm run build in frontend.
 pause
 exit /b 1
)
echo Starting on port 8765. Only use on a trusted home network.
".venv\Scripts\python.exe" -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8765
pause
