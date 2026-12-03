@echo off
setlocal
echo AI Stock Engine 4.0.8 updater
echo Close the running dashboard before continuing.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_update_windows.ps1" -Target "C:\AI-Stock-Engine"
if errorlevel 1 (
  echo.
  echo Update stopped. Read the error above; your saved data was not deleted.
  pause
  exit /b 1
)
echo.
echo Update and verification completed successfully.
pause
