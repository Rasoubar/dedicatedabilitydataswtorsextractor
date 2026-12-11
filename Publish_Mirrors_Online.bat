@echo off
setlocal
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\Desktop\SwtorSim\tools\pyclean.exe"

echo ========================================================
echo  SWTOR Mirror Extractor - Extract & Publish Online
echo ========================================================
"%PY%" "%~dp0publish_bundle.py" --if-changed %*
echo.
pause
