@echo off
setlocal
cd /d "%~dp0"

set "PYTHON=python"
if exist "%USERPROFILE%\miniconda3\envs\llm\python.exe" (
  set "PYTHON=%USERPROFILE%\miniconda3\envs\llm\python.exe"
)

"%PYTHON%" -c "import fastapi, uvicorn, httpx" >nul 2>&1
if errorlevel 1 (
  echo Missing Python dependencies. Run: pip install -r requirements.txt
  exit /b 1
)

echo RepoFit is starting at http://127.0.0.1:3000
"%PYTHON%" -m uvicorn app.main:app --host 127.0.0.1 --port 3000
