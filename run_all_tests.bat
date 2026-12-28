@echo off
setlocal
REM ===========================================================================
REM  run_all_tests.bat  -  runs all three test suites. Double-click it.
REM
REM  A PASS looks like these three lines, in this order:
REM    backend  :  Tests:       17 passed, 17 total
REM    engine   :  19 passed
REM    frontend :  Tests  34 passed (34)
REM
REM  The backend tests need PostgreSQL running and create their own database,
REM  floor_mesh_tool_test, next to the real one. The real data is not touched.
REM ===========================================================================
cd /d "%~dp0"
for /f "usebackq tokens=1,* delims==" %%a in ("backend\.env") do if "%%a"=="DATABASE_URL" set "DBURL=%%b"
set "TEST_DATABASE_URL=%DBURL:/floor_mesh_tool=/floor_mesh_tool_test%"

echo === backend (Jest + Supertest) ===
pushd backend
REM create_db.js reads DATABASE_URL; the tests read TEST_DATABASE_URL.
set "DATABASE_URL=%TEST_DATABASE_URL%"
call node scripts\create_db.js >nul
call npm test
popd

echo.
echo === mesh engine (pytest) ===
pushd mesh-service
.venv\Scripts\python.exe -m pytest -q -n 16 --dist loadgroup
popd

echo.
echo === frontend (Vitest) ===
pushd frontend
call npm test
popd
pause
