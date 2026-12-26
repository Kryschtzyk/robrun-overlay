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

"%PY%.exe" -E -s -c "import numpy, cv2, PySide6.QtWidgets" >nul 2>data\startfehler.txt <nul
if errorlevel 1 goto kaputt

start "" "%PY%w.exe" -E -s "%~dp0starter.py"
echo Gestartet. Das Symbol erscheint unten rechts neben der Uhr. Dieses Fenster schliesst sich gleich.
timeout /t 4 >nul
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

:kaputt
echo.
echo Das Overlay konnte nicht starten. Der Grund:
echo.
type data\startfehler.txt
echo.
echo Bitte ein Foto davon machen und weiterschicken.
pause
exit /b 1
