@echo off
title Couch Hub
cd /d "%~dp0"
python -m pip install -q -r requirements.txt
python couch_hub.py %*
pause
