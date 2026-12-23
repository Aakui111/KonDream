@echo off
setlocal
cd /d "%~dp0app"
title KonDream - Monitor
"..\runtime\python.exe" -E -s -B -X utf8 -u portable_monitor.py
if errorlevel 1 pause
