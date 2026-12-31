@echo off
REM ==========================================================================
REM  import_and_split.bat - Artemis 360 catalog tools
REM  Created by V£XNØIR
REM
REM  Double-click: paste 1 to 12 links (archive.org /details/ or /metadata/
REM  item links, folder pages, or direct .zip/.7z/.rar links), press Enter on
REM  an empty line, pick a section for each link (or press Enter to keep the
REM  guess) and confirm. It writes:
REM    local_catalog\Artemis360\imported_catalog.json   (all items, "my-" ids)
REM    entries\<id>.json                                 (one file per item)
REM  Files already in entries\ are left alone. Run build.bat after it.
REM
REM  From a command prompt you can add options, for example:
REM    import_and_split.bat --dry-run
REM    import_and_split.bat --latest-only --dedupe-sha1
REM    import_and_split.bat --links my_links.txt --yes
REM    import_and_split.bat --url "https://archive.org/details/ITEM" --group arcade
REM    import_and_split.bat --force          (refresh files of the same links)
REM    import_and_split.bat --help           (every option)
REM  Set ARTEMIS_NO_PAUSE=1 to skip the pause at the end.
REM ==========================================================================
setlocal
cd /d "%~dp0"
set "RC=1"
set "SCRIPT=%~dp0tools\import_and_split.py"

if not exist "%SCRIPT%" (
  echo Can't find tools\import_and_split.py next to this file.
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
