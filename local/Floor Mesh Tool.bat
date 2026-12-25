@echo off
cd /d "%~dp0"
python "server\mt_server.py" %*
if errorlevel 1 (
  echo.
  echo The tool did not start. First time: python -m pip install -r requirements.txt
  pause
)
