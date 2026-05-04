@echo off
REM Starts the ytdl-kuzalo server silently.
REM Uses the autostart VBS if installed (perfect silence), else falls back to pythonw.

cd /d "%~dp0"

set "VBS=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ytdl-kuzalo.vbs"

REM First, check whether the server is already running.
curl -sf http://127.0.0.1:7531/health >nul 2>&1
if not errorlevel 1 (
    echo [OK]   Server is already running at http://127.0.0.1:7531
    echo.
    pause
    exit /b 0
)

if exist "%VBS%" (
    echo Starting server via autostart VBS ^(silent^)...
    wscript "%VBS%"
) else (
    echo Autostart not installed. Starting server via pythonw...
    where pythonw >nul 2>&1
    if errorlevel 1 (
        echo [ERR]  pythonw.exe not found in PATH.
        echo        Run install_autostart.bat first, or: ytdlk serve
        pause
        exit /b 1
    )
    start "" /B pythonw -m ytdl_kuzalo.main serve ^
        --output-dir "%USERPROFILE%\Downloads" ^
        --port 7531
)

REM Probe /health to confirm.
timeout /t 2 /nobreak >nul
curl -sf http://127.0.0.1:7531/health >nul 2>&1
if errorlevel 1 (
    echo [WARN] Server did not respond. Check Task Manager for pythonw.exe.
) else (
    echo [OK]   Server is up at http://127.0.0.1:7531
)

echo.
pause
