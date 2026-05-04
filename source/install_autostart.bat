@echo off
REM Run this once. Installs the silent autostart and starts the server immediately.
REM From now on, the ytdl-kuzalo server starts at every Windows login (no console window).

cd /d "%~dp0"

echo ============================================================
echo  Installing ytdl-kuzalo autostart
echo ============================================================
echo.

python -m ytdl_kuzalo.main install-autostart
if errorlevel 1 (
    echo.
    echo Install failed. See message above.
    pause
    exit /b 1
)

echo.
echo Starting the server now ^(silently^)...
wscript "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ytdl-kuzalo.vbs"

REM Give the server a moment to bind, then probe /health.
timeout /t 2 /nobreak >nul
curl -sf http://127.0.0.1:7531/health >nul 2>&1
if errorlevel 1 (
    echo.
    echo [WARN] Health check failed. Autostart is installed, but the server may
    echo        not have come up. Check Task Manager for pythonw.exe.
) else (
    echo [OK]   Server is up at http://127.0.0.1:7531
)

echo.
echo ============================================================
echo  Done.
echo  - Autostart is now active for every Windows login.
echo  - Stop the server : double-click stop_server.bat
echo  - Remove autostart: double-click uninstall_autostart.bat
echo ============================================================
echo.
pause
