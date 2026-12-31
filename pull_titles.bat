@echo off
rem Artemis360-Catalog: XboxUnity's Xbox 360 / XBLA game list -> games_index.json (no download links) + covers in raw_art\titles
rem Created by V£XNØIR. Needs Python 3 and Pillow (py -m pip install pillow). Run build.bat after it.
cd /d "%~dp0"
py build_catalog.py pull-titles . %*
set RESULT=%errorlevel%
if %RESULT% neq 0 (
  echo.
  echo Stopped - see above. Covers fetched so far are kept; run pull_titles.bat again to carry on.
) else (
  echo.
  echo Done. Next: build.bat, then push.
)
if not defined ARTEMIS_NO_PAUSE pause
exit /b %RESULT%
