@echo off
REM Stop the ytdl-kuzalo local server (graceful shutdown via /shutdown endpoint).
REM Default port: 7531. Pass a different port as argument: stop_server.bat 8080

setlocal
set "PORT=%~1"
if "%PORT%"=="" set "PORT=7531"

curl -s -X POST "http://127.0.0.1:%PORT%/shutdown" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo ytdl-kuzalo server stopped on port %PORT%.
) else (
    echo Could not reach ytdl-kuzalo server on port %PORT% ^(maybe it was not running^).
)

endlocal
