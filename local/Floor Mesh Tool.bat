@echo off
cd /d "%~dp0"
set "MTPY=python"
if exist ".venv\Scripts\python.exe" set "MTPY=.venv\Scripts\python.exe"
"%MTPY%" "server\mt_server.py" %*
if errorlevel 1 (
  echo.
  echo The tool did not start. First time: python -m pip install -r requirements.txt
  pause
)
