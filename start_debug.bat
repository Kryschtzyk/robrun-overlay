@echo off
cd /d "%~dp0"
title RobRun Inventar-Overlay
set "PYTHONHOME="
set "PYTHONPATH="
set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python"
if exist "python\python.exe" set "PY=python\python"
if not defined PY goto fehlt
if not exist "starter.py" goto fehlt
if not exist data mkdir data

echo Startet mit sichtbarer Konsole. Fehlermeldungen erscheinen hier.
"%PY%.exe" -E -s "starter.py"
pause
exit /b 0

:fehlt
echo.
echo Hier fehlt etwas. Am einfachsten neu installieren: PowerShell oeffnen und
echo diese Zeile einfuegen. Deine Daten bleiben dabei erhalten.
echo.
echo   irm https://raw.githubusercontent.com/Kryschtzyk/robrun-overlay/main/install.ps1 ^| iex
echo.
pause
exit /b 1
