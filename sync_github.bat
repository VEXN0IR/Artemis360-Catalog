@echo off
rem Artemis360-Catalog: releases\ and VEXN0IR's latest GitHub releases -> archive_url, size_bytes,
rem sha256 in entries\*.json, then build.bat, then the readiness checklist. Created by V£XNØIR.
rem Without a token GitHub allows 60 requests an hour; for more: set GITHUB_TOKEN=... first.
chcp 65001 >nul
cd /d "%~dp0"
py sync_releases.py --github %*
echo.
echo ---- build.bat ----
set ARTEMIS_NO_PAUSE=1
call build.bat
set BUILD=%errorlevel%
set ARTEMIS_NO_PAUSE=
py sync_releases.py --checklist --build-result %BUILD%
echo.
pause
