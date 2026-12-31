@echo off
REM ==========================================================================
REM  split_dlc_entries.bat - Artemis 360 catalog tools
REM  Created by V£XNØIR
REM
REM  Splits user_dlc_sources.json (or local_catalog\Artemis360\dlc.json) into
REM  entries_dlc\TITLEID\id.json files. Run build_dlc.bat after it.
REM
REM  Double-click: every add-on; files already in entries_dlc\ are left alone.
REM  From a command prompt you can add options, for example:
REM    split_dlc_entries.bat --dry-run
REM    split_dlc_entries.bat --only-my
REM    split_dlc_entries.bat --force
REM    split_dlc_entries.bat --input local_catalog\Artemis360\dlc.json
REM  Set ARTEMIS_NO_PAUSE=1 to skip the pause at the end.
REM ==========================================================================
setlocal
cd /d "%~dp0"
set "RC=1"
set "SCRIPT=%~dp0tools\split_dlc_to_entries.py"

if not exist "%SCRIPT%" (
  echo Can't find tools\split_dlc_to_entries.py next to this file.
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
