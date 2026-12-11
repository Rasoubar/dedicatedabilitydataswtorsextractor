@echo off
setlocal
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\Desktop\SwtorSim\tools\pyclean.exe"

echo ========================================================
echo  SWTOR Mirror Extractor - Local Sync (Live + PTS)
echo ========================================================
"%PY%" "%~dp0publish_bundle.py" --if-changed --local-only %*
echo.
pause
