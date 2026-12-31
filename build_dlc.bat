@echo off
rem Artemis360-Catalog: dlc_staging\ (+ entries_dlc\) -> dlc.json (and dlc_sha256 in version.txt)
rem Created by V£XNØIR. Needs Python 3. Run build.bat first when you changed entries: dlc.json is matched to catalog.json.
cd /d "%~dp0"
if not exist dlc_staging mkdir dlc_staging
rem entries_dlc\TITLEID\*.json (import_dlc.bat --to-entries-dlc) are read too when the folder is there
set "ENTRIES="
if exist entries_dlc set "ENTRIES=--entries entries_dlc"
py build_dlc_catalog.py --base-catalog catalog.json --source dlc_staging %ENTRIES% --output dlc.json --base-url https://github.com/VEXN0IR/Artemis360-Catalog/releases/download/dlc --flat %*
set RESULT=%errorlevel%
if %RESULT% neq 0 (
  echo.
  echo dlc.json was not written - fix what is named above and run build_dlc.bat again.
) else (
  echo.
  echo Done. Upload the files in dlc_staging to the release "dlc", then commit and push dlc.json and version.txt.
)
if not defined ARTEMIS_NO_PAUSE pause
exit /b %RESULT%
