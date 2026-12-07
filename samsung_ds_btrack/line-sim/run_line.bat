@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
title line-sim
where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.10 or later is required. Ask the instructor for help.
  pause
  exit /b 1
)
python server.py
pause
