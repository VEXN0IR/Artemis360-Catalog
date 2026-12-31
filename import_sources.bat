@echo off
rem Artemis 360: paste up to 12 of your own links -> user_sources.json (sha256 optional)
rem Created by V£XNØIR. Needs Python 3 (nothing else to install).
cd /d "%~dp0"
py import_sources.py %*
set RESULT=%errorlevel%
if %RESULT% neq 0 (
  echo.
  echo Nothing was written.
) else (
  echo.
  echo Done. Next: build.bat if your catalog changed, then build_local.bat
)
if not defined ARTEMIS_NO_PAUSE pause
exit /b %RESULT%
