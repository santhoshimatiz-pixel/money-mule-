@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul || (echo Python 3.10+ is needed: https://www.python.org/downloads/ & pause & exit /b 1)
if not exist .venv\installed.txt (
  echo Setting up (first run only)...
  python -m venv .venv || (pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt || (echo Install failed. & pause & exit /b 1)
  echo ok> .venv\installed.txt
)
start "" http://127.0.0.1:8010
.venv\Scripts\python backend\app.py
pause
