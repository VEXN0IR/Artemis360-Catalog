@echo off
REM ==========================================================================
REM  import_missing.bat - Artemis 360 catalog tools
REM  Created by V£XNØIR
REM
REM  Hunts up to 20 of your storage links for the titles your missing
REM  downloads report lists (missing_downloads.csv here) and adds only those
REM  to user_sources.json. Needs Python 3 and import_sources.py next to it.
REM  Then build_local.bat puts them in local_catalog\Artemis360\catalog.json.
REM
REM  Double-click: paste the links, a blank line starts. Type  again  to hunt
REM  through the links your entries came from. From a command prompt:
REM    import_missing.bat --links links.txt
REM    import_missing.bat --include-aliases
REM    import_missing.bat --probe-unknown --still-missing
REM    import_missing.bat --missing still_missing.txt
REM    import_missing.bat --dry-run
REM  Set ARTEMIS_NO_PAUSE=1 to skip the pause at the end.
REM ==========================================================================
setlocal
cd /d "%~dp0"
set "RC=1"
set "SCRIPT=%~dp0import_missing.py"

if not exist "%SCRIPT%" (
  echo Can't find import_missing.py next to this file.
  goto :end
)
if not exist "%~dp0import_sources.py" (
  echo Can't find import_sources.py next to this file - import_missing.py uses it.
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
echo.
if "%RC%"=="0" (
  echo Done. Next: build_local.bat puts the new entries in local_catalog\Artemis360\catalog.json
) else (
  echo Nothing was added to user_sources.json.
)

:end
echo.
if not defined ARTEMIS_NO_PAUSE pause
endlocal & exit /b %RC%
