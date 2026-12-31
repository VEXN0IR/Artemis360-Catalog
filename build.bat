@echo off
rem Artemis360-Catalog: entries\ + raw_art\ -> catalog.json, art\, shots\, art_pack.zip, version.txt
rem Created by V£XNØIR. Needs Python 3 and Pillow (py -m pip install pillow).
cd /d "%~dp0"
py build_catalog.py live . %*
set RESULT=%errorlevel%
if %RESULT% neq 0 (
  echo.
  echo Nothing was changed - fix the entries named above and run build.bat again.
) else (
  echo.
  echo Done. Commit and push this folder; consoles pick it up at their next start.
)
if not defined ARTEMIS_NO_PAUSE pause
exit /b %RESULT%
