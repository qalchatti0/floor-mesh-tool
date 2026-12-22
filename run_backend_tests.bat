@echo off
setlocal
REM Runs only the backend tests, the same way run_all_tests.bat does. They use their own
REM database, floor_mesh_tool_test; the real data is not touched. The login comes from
REM backend\.env and is never shown. A pass ends with:  Tests: ... passed
cd /d "%~dp0"
for /f "usebackq tokens=1,* delims==" %%a in ("backend\.env") do if "%%a"=="DATABASE_URL" set "DBURL=%%b"
set "TEST_DATABASE_URL=%DBURL:/floor_mesh_tool=/floor_mesh_tool_test%"
cd backend
REM create_db.js reads DATABASE_URL; the tests read TEST_DATABASE_URL.
set "DATABASE_URL=%TEST_DATABASE_URL%"
call node scripts\create_db.js >nul
call npm test
if not "%1"=="nopause" pause
