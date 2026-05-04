@echo off
REM Stops the running server and removes the silent autostart entry.

cd /d "%~dp0"

echo ============================================================
echo  Removing ytdl-kuzalo autostart
echo ============================================================
echo.

echo Stopping the server ^(if running^)...
curl -s -X POST http://127.0.0.1:7531/shutdown >nul 2>&1
if errorlevel 1 (
    echo [-]    No running server detected on port 7531.
) else (
    echo [OK]   Server stopped.
)

echo.
echo Removing autostart entry...
python -m ytdl_kuzalo.main uninstall-autostart

echo.
echo ============================================================
echo  Done.
echo ============================================================
echo.
pause
