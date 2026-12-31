@echo off
rem Artemis360-Catalog: ia_uploads.txt -> ia\catalog.json + ia\manifests\ (the Internet Archive catalog)
rem Created by V£XNØIR. Needs Python 3 (nothing else). Run it after build.bat: it adds ia_sha256 to version.txt.
rem Private (signed-in) uploads: export your archive.org cookies to %USERPROFILE%\Artemis360\cookies.txt
rem (outside this folder, so they never get pushed). They're sent to archive.org only and never written.
cd /d "%~dp0"
set COOK=
if exist "%USERPROFILE%\Artemis360\cookies.txt" set COOK=--cookies "%USERPROFILE%\Artemis360\cookies.txt"
py build_ia_catalog.py -o ia --list ia_uploads.txt --version-file version.txt %COOK% %*
set RESULT=%errorlevel%
if %RESULT% neq 0 (
  echo.
  echo Nothing was changed - fix what's named above and run build_ia.bat again.
) else (
  echo.
  echo Done. Commit and push this folder; consoles pick it up at their next start.
)
if not defined ARTEMIS_NO_PAUSE pause
exit /b %RESULT%
