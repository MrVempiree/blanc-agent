@echo off
REM Blanc ko start karne ke liye is file par double-click karo.
REM Login par auto-start chahiye to:
REM   1. Win+R dabao, shell:startup likho, Enter karo.
REM   2. Is file ka shortcut us folder me daal do.
REM   Ya Task Scheduler me "At log on" trigger ke saath ye file lagao.
cd /d "%~dp0"
python blanc.py --ui
pause
