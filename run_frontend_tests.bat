@echo off
setlocal
REM Runs only the frontend unit tests. A pass looks like:  Tests  34 passed (34)
REM (run_all_tests.bat runs every suite.)
cd /d "%~dp0frontend"
where node >nul 2>&1 || (echo Node.js is not installed. Get it from https://nodejs.org/ & pause & exit /b 1)
if not exist node_modules call npm install
call npm test
pause
