@echo off
setlocal
cd /d "%~dp0"
title KonDream - Desktop Manager
if not exist ".petservice\Scripts\python.exe" (
  echo Missing .petservice. See PET_VOICE.md.
  pause
  exit /b 1
)
".petservice\Scripts\python.exe" -X utf8 -u tools\desktop_menu.py %*
set "result=%errorlevel%"
if not "%result%"=="0" if "%~1"=="" pause
exit /b %result%
