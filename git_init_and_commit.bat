@echo off
setlocal
REM ===========================================================================
REM  git_init_and_commit.bat  -  creates the repo's first history, one commit
REM  per phase, with messages that say WHY. Nothing is pushed anywhere.
REM
REM  Stops without touching anything if the repo already has commits.
REM  Before pushing to a PUBLIC GitHub repo, read the README's "Data" note:
REM  the fixtures are real project geometry.
REM ===========================================================================
cd /d "%~dp0"
where git >nul 2>&1 || (echo Git is not installed. Get it from https://git-scm.com/download/win & pause & exit /b 1)
if exist .git (
  git rev-parse HEAD >nul 2>&1 && (echo This repo already has commits - stopping so nothing is rewritten. & pause & exit /b 1)
) else (
  git init -b main
)
git config user.name >nul 2>&1 || (echo Set your name first:  git config --global user.name "Your Name" & pause & exit /b 1)

git add .gitignore README.md
git commit -m "chore: repo skeleton - one repo, three service folders"

git add frontend/package.json frontend/package-lock.json frontend/index.html frontend/vite.config.js frontend/src/lib/viewTransform.js frontend/src/lib/useElementSize.js frontend/src/lib/__tests__/viewTransform.test.js frontend/src/main.jsx frontend/src/index.css frontend/src/components/LayerTogglePanel.jsx frontend/src/components/ShellInfoPanel.jsx frontend/src/components/IssuePanel.jsx frontend/src/components/FloorPicker.jsx frontend/src/components/PlanCanvas.jsx frontend/src/lib/floorGeometry.js frontend/src/lib/__tests__/floorGeometry.test.js frontend/src/pages/DemoPage.jsx frontend/public run_frontend.bat run_frontend_tests.bat
git commit -m "feat(frontend): plan canvas - world-to-screen transform, pan, zoom, hover" -m "The transform is pure functions so it is tested without rendering. y is flipped once, in one place."

git add backend/package.json backend/package-lock.json backend/src/parser backend/scripts/make_fixtures.js backend/tests/parser.test.js fixtures rebuild_fixtures.bat
git commit -m "feat(parser): read the ETABS Access export directly, N-sided slabs" -m "A floor object spreads over several rows (Order 1, 2, ...). Reassembling them fixes the August blocker: 83 of 165 slabs have more than four vertices. Plan reduction: column -> 1 point, wall/beam -> 2, every rejection named."

git add mesh-service
git commit -m "feat(engine): deterministic bent-grid mesher with parameter search" -m "Harvest forced coordinates, interval stabbing (min line count, brute-force checked), fill to h, then bend nodes onto columns and wall-line ends instead of adding lines. Walls are chained: their LINE must lie on mesh edges, not every piece end. Measured: 2,502 elements vs 1,759 hand-made on P03-L06 (T3), every column on a node."

git add backend
git commit -m "feat(backend): Express API - JWT cookie auth, projects, upload, runs, export, AI explain" -m "app.js builds, server.js listens after the DB answers. 404 not 403 for other users' data. Floor round-trip (parse -> store -> read) proven identical in a test."

git add frontend setup_first_time.bat start_all.bat run_all_tests.bat render.yaml git_init_and_commit.bat
git commit -m "feat(app): login, projects, upload, mesh review, line edits, run history, compare" -m "The re-run inherits the selected run's line edits and records it as parent, so every run is reproducible from its stored inputs."

git add -A
git commit -m "chore: remaining files"
git log --oneline
pause
