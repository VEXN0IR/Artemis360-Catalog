@echo off
rem Artemis360-Catalog: releases\ -> size_bytes + sha256 in entries\*.json, then build.bat,
rem then the readiness checklist. Created by V£XNØIR. Needs Python 3 (and Pillow for build.bat).
chcp 65001 >nul
cd /d "%~dp0"
py sync_releases.py %*
echo.
echo ---- build.bat ----
set ARTEMIS_NO_PAUSE=1
call build.bat
set BUILD=%errorlevel%
set ARTEMIS_NO_PAUSE=
py sync_releases.py --checklist --build-result %BUILD%
echo.
pause
