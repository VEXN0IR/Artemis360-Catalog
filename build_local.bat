@echo off
rem Artemis 360: catalog.json + user_sources.json -> local_catalog\Artemis360\catalog.json for a USB drive
rem 2.12: dlc.json + user_dlc_sources.json (import_dlc.bat) -> local_catalog\Artemis360\dlc.json; the folder's own dlc.json is never changed
rem Created by V£XNØIR. Run build.bat first. build_local.bat --out . writes the folder's own catalog.json + version.txt instead.
cd /d "%~dp0"
py build_catalog.py local . %*
set RESULT=%errorlevel%
if %RESULT% neq 0 (
  echo.
  echo Nothing was written - fix the entries named above in user_sources.json and run build_local.bat again.
)
if not defined ARTEMIS_NO_PAUSE pause
exit /b %RESULT%
