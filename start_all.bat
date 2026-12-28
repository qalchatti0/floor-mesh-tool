@echo off
REM ===========================================================================
REM  start_all.bat  -  starts the tool. Double-click it.
REM
REM  Opens two windows - leave both open while you use the tool:
REM    "Mesh service"  the Python meshing engine on http://localhost:8000
REM    "API"           the Express server on http://localhost:3001, which also
REM                    serves the web pages
REM  Then opens the tool in your browser. Close the two windows to stop it.
REM
REM  Run setup_first_time.bat once before the first use.
REM ===========================================================================
cd /d "%~dp0"
if not exist mesh-service\.venv\Scripts\python.exe (echo Run setup_first_time.bat first. & pause & exit /b 1)
if not exist backend\.env (echo Run setup_first_time.bat first. & pause & exit /b 1)

REM The API serves frontend\dist. Rebuild it every start, so a change to the
REM web pages is never hidden behind an old build (12-10: the opening field
REM was missing because dist was from 12-08).
echo Building the web pages...
pushd frontend
if not exist node_modules call npm install
call npm run build
popd

start "Mesh service" cmd /k "cd /d %~dp0mesh-service && .venv\Scripts\python.exe -m uvicorn app.main:app --port 8000"
start "API" cmd /k "cd /d %~dp0backend && npm start"
echo Waiting for the servers to start...
timeout /t 6 /nobreak >nul
start "" http://localhost:3001
