@echo off
cd /d "%~dp0"

rem Launch the portable build; assemble + extract it on first run.
rem (Keep this file ASCII-only so it works under any codepage.)

if exist "DesktopDock\DesktopDock.exe" (
    start "" "DesktopDock\DesktopDock.exe"
    exit /b
)

if not exist "parts\desktopDock-portable.zip.001" (
    echo parts\desktopDock-portable.zip.001 is missing. Please re-download the full repository.
    pause
    exit /b 1
)

echo First run: assembling portable package, please wait...
copy /b "parts\desktopDock-portable.zip.001"+"parts\desktopDock-portable.zip.002"+"parts\desktopDock-portable.zip.003" "desktopDock-portable.zip" >nul

if exist "%SystemRoot%\System32\tar.exe" (
    "%SystemRoot%\System32\tar.exe" -xf desktopDock-portable.zip
)
if not exist "DesktopDock\DesktopDock.exe" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath 'desktopDock-portable.zip' -DestinationPath '.' -Force"
)

if exist "DesktopDock\DesktopDock.exe" (
    start "" "DesktopDock\DesktopDock.exe"
    exit /b
)

echo Extraction failed. Please re-download the full repository.
pause
exit /b 1
