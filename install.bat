@echo off
title Install Couch Hub
cd /d "%~dp0"
echo Installing Couch Hub...
python -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo.
  echo Python was not found. Install Python 3.10+ from python.org and tick "Add Python to PATH".
  pause
  exit /b 1
)
python couch_hub.py --install
echo.
echo Done. Search "Couch Hub" in the Start menu, or use the desktop shortcut.
start "" pythonw launch.pyw
timeout /t 4 >nul
