@echo off
REM ============================================================
REM  Blanc setup - Windows par pehli baar chalane ke liye.
REM  Is file par double-click karo, baaki ye khud sambhal legi.
REM  Tumhari .env file kabhi overwrite nahi hogi.
REM ============================================================
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title Blanc Setup

echo.
echo Radhe Radhe bro, Blanc ka setup shuru kar raha hu.
echo.

REM ---- 1. Python hai ya nahi ----
where python >nul 2>nul
if errorlevel 1 (
    echo [X] Bro, Python nahi mila.
    echo     https://www.python.org/downloads/ se Python install karo.
    echo     Install karte time "Add python.exe to PATH" wala tick zaroor lagana.
    echo     Phir ye setup dobara chalana.
    echo.
    pause
    exit /b 1
)
for /f "delims=" %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo [OK] %PYVER% mil gaya.

REM ---- 2. .env file banao (sirf tab jab pehle se na ho) ----
if exist ".env" (
    echo [OK] .env file pehle se hai bro, use haath nahi laga raha.
) else (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [OK] .env file ban gayi. Usme apni API key khud daalna hai.
        echo      Key kisi ko mat bhejna, chat me bhi nahi.
    ) else (
        echo [X] .env.example nahi mili bro. Blanc ka poora folder sahi se copy karo.
    )
)

REM ---- 3. Workspace folder ----
if not exist "workspace" mkdir "workspace"
echo [OK] workspace folder ready hai.

REM ---- 4. Optional cheezein (browser, voice note, PDF) ----
echo.
echo Kuch optional cheezein hain bro:
echo   playwright = browser automation, edge-tts = voice note, reportlab = PDF
echo Bina inke bhi Blanc ka core kaam chalega.
set /p INSTALL_OPT=Ye teeno abhi install karu? (y/n):
if /i "%INSTALL_OPT%"=="y" (
    echo Install kar raha hu, internet lagega, thoda time lagega...
    python -m pip install playwright edge-tts reportlab
    if errorlevel 1 (
        echo [X] Install me gadbad hui bro. Internet check karke dobara try karna.
        echo     Blanc bina inke bhi chalega, ghabrana mat.
    ) else (
        echo [OK] Optional cheezein install ho gayi.
        set /p INSTALL_BROWSER=Playwright ka browser bhi download karu? Lagbhag 150 MB hai. (y/n):
        if /i "!INSTALL_BROWSER!"=="y" python -m playwright install chromium
    )
) else (
    echo Theek hai bro, optional cheezein chhod di. Baad me chahiye ho to setup dobara chalana.
)

REM ---- 5. Desktop shortcut (.bat) ----
echo.
set "SHORTCUT=%USERPROFILE%\Desktop\Blanc.bat"
set "MAKE_SHORTCUT=y"
if exist "%SHORTCUT%" (
    set /p OVERWRITE=Desktop par Blanc.bat pehle se hai. Use badal du? (y/n):
    if /i not "!OVERWRITE!"=="y" set "MAKE_SHORTCUT=n"
)
if /i "%MAKE_SHORTCUT%"=="y" (
    > "%SHORTCUT%" echo @echo off
    >> "%SHORTCUT%" echo cd /d "%CD%"
    >> "%SHORTCUT%" echo python blanc.py --ui
    >> "%SHORTCUT%" echo pause
    echo [OK] Desktop par Blanc.bat shortcut ban gaya. Double-click karte hi Blanc khulega.
) else (
    echo Theek hai bro, purana shortcut waisa hi rehne diya.
)

REM ---- 6. Aakhri baatein ----
echo.
echo ============================================================
echo Setup ho gaya bro. Ab bas ye karo:
echo   1. .env file Notepad me kholo aur apni API key daalo.
echo      Gemini ya Groq ki free key chalegi. Key sirf .env me rakho.
echo   2. Sab sahi hai ya nahi dekhne ke liye chalao: python blanc_doctor.py
echo   3. Blanc chalane ke liye Desktop wale Blanc.bat par double-click karo,
echo      ya yahan likho: python blanc.py --ui
echo ============================================================
echo.
pause
endlocal
