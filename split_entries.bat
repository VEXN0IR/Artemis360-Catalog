@echo off
REM ==========================================================================
REM  split_entries.bat - Artemis 360 catalog tools
REM  Created by V£XNØIR
REM
REM  Splits the "my-" items in local_catalog\Artemis360\catalog.json
REM  (or catalog.json) into entries\<id>.json files. Run build.bat after it.
REM
REM  Double-click: every "my-" item; files already in entries\ are left alone.
REM  From a command prompt you can add options, for example:
REM    split_entries.bat --dry-run
REM    split_entries.bat --latest-only
REM    split_entries.bat --latest-only --force
REM    split_entries.bat --input "D:\backup\catalog.json"
REM  Set ARTEMIS_NO_PAUSE=1 to skip the pause at the end.
REM ==========================================================================
setlocal
cd /d "%~dp0"
set "RC=1"
set "SCRIPT=%~dp0tools\split_catalog_to_entries.py"

if not exist "%SCRIPT%" (
  echo Can't find tools\split_catalog_to_entries.py next to this file.
  goto :end
)

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3 wasn't found. Install it from python.org and tick "Add python.exe to PATH".
  goto :end
)

%PY% "%SCRIPT%" %*
set "RC=%ERRORLEVEL%"

:end
echo.
if not defined ARTEMIS_NO_PAUSE pause
endlocal & exit /b %RC%
