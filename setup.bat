@echo off
REM Blanc first-run setup: provider + key (saved only to .env) + model pick.
cd /d "%~dp0"
where py >nul 2>nul && (py -3 blanc.py --setup & goto done)
where python >nul 2>nul && (python blanc.py --setup & goto done)
echo Python was not found. Install Python 3.11+ from https://www.python.org/downloads/
echo Tick "Add python.exe to PATH" during install, then run setup.bat again.
pause
exit /b 1
:done
pause
