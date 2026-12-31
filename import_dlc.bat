@echo off
rem Artemis 360: paste up to 12 links to Xbox 360 add-ons (DLC) -> user_dlc_sources.json (stays on your PC)
rem Created by V£XNØIR. Needs Python 3 and import_sources.py next to it. --to-entries-dlc writes entries_dlc\ for build_dlc.bat instead.
cd /d "%~dp0"
py import_dlc.py %*
set RESULT=%errorlevel%
if %RESULT% neq 0 (
  echo.
  echo Nothing was written.
) else (
  echo.
  echo Done. Next: build_local.bat puts your add-ons in local_catalog\Artemis360\dlc.json
)
if not defined ARTEMIS_NO_PAUSE pause
exit /b %RESULT%
