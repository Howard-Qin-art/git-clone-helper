@echo off
setlocal
cd /d "%~dp0"

set "PYTHON=python"

"%PYTHON%" -c "import fastapi, uvicorn, httpx, openai" >nul 2>&1
if errorlevel 1 (
  echo Missing Python dependencies. Run: python -m pip install -r requirements.txt
  exit /b 1
)

echo Git clone helper is starting at http://127.0.0.1:3000
"%PYTHON%" run.py
