@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONPATH=%CD%"
if not exist ".petservice\Scripts\python.exe" (
  echo Missing Rust service Python environment .petservice.
  echo See README.md for the service environment setup.
  pause
  exit /b 1
)
".petservice\Scripts\python.exe" -u -m pet_voice.server --stop %*
if errorlevel 1 (
  echo Failed to stop pet voice service.
  pause
  exit /b 1
)
taskkill /F /IM irodori.exe >nul 2>nul
ver >nul
endlocal
