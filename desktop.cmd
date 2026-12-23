@echo off
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
  echo Centrale is not installed. Run start.ps1 to install dependencies and build first.
  pause
  exit /b 1
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0desktop\launcher.py"
