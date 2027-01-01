@echo off
rem Artemis 360 Builder - the one launcher for every Artemis360-Catalog tool. Created by V£XNØIR.
rem Double-click it for the menu. Drag a game folder / GOD package / title update onto it for its title ID.
rem From a command prompt:  "Artemis360 Builder.bat" build --keep-going   (see: "Artemis360 Builder.bat" --list)
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title Artemis 360 Builder

if not exist "%~dp0artemis_builder.py" (
  echo Can't find artemis_builder.py next to this file - keep both in the Artemis360-Catalog folder.
  pause
  exit /b 1
)

rem Python: the py launcher first, then python - but only if it really runs
rem (Windows' own "python" can be the Microsoft Store placeholder).
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3 wasn't found.
  echo Install it from python.org ^(tick "Add python.exe to PATH"^), then double-click this file again.
  pause
  exit /b 1
)

%PY% "%~dp0artemis_builder.py" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  pause
)
endlocal & exit /b %RC%
