@echo off
rem Artemis360-Catalog: official title updates for the games in tu_titles.txt, from XboxUnity,
rem as entries\tu_<title ID>_*.json; then build.bat and the readiness checklist.
rem Created by V£XNØIR. Needs Python 3 (and Pillow for build.bat).
chcp 65001 >nul
cd /d "%~dp0"
py build_catalog.py pull-tus . %*
echo.
echo ---- build.bat ----
set ARTEMIS_NO_PAUSE=1
call build.bat
set BUILD=%errorlevel%
set ARTEMIS_NO_PAUSE=
py sync_releases.py --checklist --build-result %BUILD%
echo.
pause
