@echo off
rem Artemis360-Catalog: official title updates for EVERY Xbox 360 game on XboxUnity, with covers,
rem as entries\title_updates\tu_*.json; then build.bat and the readiness checklist.
rem The first run takes a while (thousands of small requests, paced gently); later runs only ask
rem about games whose updates changed. Ctrl+C stops it safely - run it again to carry on.
rem Created by V£XNØIR. Needs Python 3 and Pillow.
chcp 65001 >nul
cd /d "%~dp0"
py build_catalog.py pull-tus . --all %*
echo.
echo ---- build.bat ----
set ARTEMIS_NO_PAUSE=1
call build.bat
set BUILD=%errorlevel%
set ARTEMIS_NO_PAUSE=
py sync_releases.py --checklist --build-result %BUILD%
echo.
pause
