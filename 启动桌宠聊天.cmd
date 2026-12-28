@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONPATH=%CD%"
set "UV_CACHE_DIR=%CD%\.uv-cache"
if not exist ".petservice\Scripts\python.exe" (
  echo Missing Rust service Python environment .petservice.
  echo See README.md for the service environment setup.
  pause
  exit /b 1
)
".petservice\Scripts\python.exe" -u -m pet_voice.server --chat --open %*
if errorlevel 1 (
  echo Rust voice service command failed. See README.md.
  pause
  exit /b 1
)
endlocal