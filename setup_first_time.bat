@echo off
setlocal EnableDelayedExpansion
REM ===========================================================================
REM  setup_first_time.bat  -  run ONCE on a new machine. Double-click it.
REM
REM  What it does, in order:
REM    1. checks Node.js and Python are installed
REM    2. writes backend\.env (asks for your PostgreSQL password once,
REM       makes a random login-signing secret for you)
REM    3. installs the Node packages for the backend and the frontend
REM    4. makes a private Python environment for the mesh service and installs
REM       FastAPI, shapely and friends into it (nothing touches your main Python)
REM    5. creates the database and its tables
REM    6. builds the web pages
REM
REM  Safe to run again: every step skips what is already done.
REM ===========================================================================
cd /d "%~dp0"

where node >nul 2>&1 || (echo Node.js is not installed. Get the LTS version from https://nodejs.org/ & pause & exit /b 1)

set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY ( python --version >nul 2>&1 && set "PY=python" )
if not defined PY (
  echo Python is not installed. Get it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during setup. Then run this again.
  pause & exit /b 1
)
echo Using Python: %PY%

REM ---- 2. backend\.env ----------------------------------------------------
if not exist backend\.env (
  echo.
  set /p PGUSER=PostgreSQL user name [postgres]:
  if "!PGUSER!"=="" set "PGUSER=postgres"
  set /p PGPASS=PostgreSQL password for !PGUSER!:
  for /f %%s in ('node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"') do set "SECRET=%%s"
  (
    echo PORT=3001
    echo DATABASE_URL=postgres://!PGUSER!:!PGPASS!@localhost:5432/floor_mesh_tool
    echo JWT_SECRET=!SECRET!
    echo MESH_SERVICE_URL=http://localhost:8000
    echo CORS_ORIGIN=http://localhost:5173
    echo ANTHROPIC_API_KEY=
    echo OPENAI_API_KEY=
    echo AI_MODEL_ANTHROPIC=claude-haiku-5-5
    echo AI_MODEL_OPENAI=gpt-4o-mini
    echo AI_TIMEOUT_MS=10000
  ) > backend\.env
  echo Wrote backend\.env  ^(never commit this file^)
) else (
  echo backend\.env already exists - kept as is.
)

REM ---- 3. Node packages ---------------------------------------------------
echo.
echo Installing backend packages...
pushd backend & call npm install || (popd & echo npm install FAILED in backend & pause & exit /b 1)
popd
echo Installing frontend packages...
pushd frontend & call npm install || (popd & echo npm install FAILED in frontend & pause & exit /b 1)
popd

REM ---- 4. Python environment for the mesh service --------------------------
echo.
if not exist mesh-service\.venv\Scripts\python.exe (
  echo Creating the mesh service's private Python environment...
  %PY% -m venv mesh-service\.venv || (echo Could not create the Python environment & pause & exit /b 1)
)
mesh-service\.venv\Scripts\python.exe -m pip install --upgrade pip >nul
mesh-service\.venv\Scripts\python.exe -m pip install -r mesh-service\requirements-dev.txt || (echo pip install FAILED & pause & exit /b 1)

REM ---- 5. database ---------------------------------------------------------
echo.
pushd backend & call node scripts\create_db.js || (popd & echo Database setup FAILED - read the message above. & pause & exit /b 1)
popd

REM ---- 6. build the web pages ------------------------------------------------
echo.
pushd frontend & call npm run build || (popd & echo Frontend build FAILED & pause & exit /b 1)
popd

echo.
echo ============================================================
echo  Setup done. Next: double-click start_all.bat
echo ============================================================
pause
