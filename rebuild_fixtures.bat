@echo off
REM ===========================================================================
REM  rebuild_fixtures.bat  -  regenerate the test fixtures from the two ETABS
REM  Access exports in ..\ETABS, with the SAME parser the upload route uses.
REM
REM    fixtures\gravity\   the tool's INPUT    (218243_20260515_Model_Main_{Gravity}_QA)
REM    fixtures\target\    the EXPECTED OUTPUT (218243_20260915_Model_P3D Main_QA)
REM
REM  Run it after re-exporting either model from ETABS.
REM ===========================================================================
cd /d "%~dp0backend"
if not exist node_modules call npm install
call node scripts\make_fixtures.js "..\..\ETABS\218243_20260515_Model_Main_{Gravity}_QA.accdb" "..\fixtures\gravity" || (pause & exit /b 1)
call node scripts\make_fixtures.js "..\..\ETABS\218243_20260915_Model_P3D Main_QA.accdb" "..\fixtures\target" || (pause & exit /b 1)
for %%s in (p03 l02 l06_t3) do (
  copy /Y "..\fixtures\gravity\floor_%%s.json" "..\frontend\public\fixtures\gravity_%%s.json" >nul
  copy /Y "..\fixtures\target\floor_%%s.json"  "..\frontend\public\fixtures\target_%%s.json" >nul
)
echo Done.
pause
