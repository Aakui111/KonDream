@echo off
setlocal
cd /d "%~dp0"
title KonDream - Voice TUI
".petservice\Scripts\python.exe" -X utf8 -u tools\desktop_menu.py tui
if errorlevel 1 pause
endlocal
