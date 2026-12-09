@echo off
REM ===========================================================================
REM  run_frontend.bat  -  DEVELOPMENT ONLY: the web pages with live reload.
REM
REM  Use this while changing React code. It serves the pages on
REM  http://localhost:5173 and forwards every /api call to the API on 3001,
REM  so start_all.bat (or at least its API window) must be running too.
REM  For normal use, start_all.bat alone is enough.
REM ===========================================================================
cd /d "%~dp0frontend"
where node >nul 2>&1 || (echo Node.js is not installed. Get it from https://nodejs.org/ & pause & exit /b 1)
if not exist node_modules call npm install
call npm run dev
pause
