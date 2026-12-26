@echo off
REM Blanc - terminal personal AI agent. Double-click to start.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 blanc.py %*
  goto done
)
where python >nul 2>nul
if %errorlevel%==0 (
  python blanc.py %*
  goto done
)
echo Python was not found on this laptop.
echo Install Python 3.11 or newer from https://www.python.org/downloads/
echo During install, tick "Add python.exe to PATH", then double-click START.bat again.
pause
exit /b 1
:done
if %errorlevel% neq 0 pause
