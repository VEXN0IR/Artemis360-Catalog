@echo off
rem Artemis360-Catalog: drag a game folder (default.xex / default.xbe), a GOD package or a title update
rem onto this file to see its title ID - the "title_id" / "needs_title_id" for an entry, and what
rem build.bat asks XboxUnity for its cover. Original Xbox games give the XBE title ID (e.g. 5454000E).
rem Created by V£XNØIR. Needs Python 3.
chcp 65001 >nul
cd /d "%~dp0"
py build_catalog.py title-id %*
echo.
pause
