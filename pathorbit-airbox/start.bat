@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto run
echo [Airbox] First run: creating local runtime in this folder...
py -3 -V >nul 2>nul
if not errorlevel 1 (
  py -3 -m venv .venv
) else (
  python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
  echo [Airbox] Python 3.9+ not found. Install Python and enable "Add to PATH", then run start.bat again.
  pause
  exit /b 1
)
echo [Airbox] Installing dependencies pystray, Pillow (needs network for this step only)...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
  echo [Airbox] Dependency install failed. Check network and rerun start.bat.
  pause
  exit /b 1
)
:run
start "" ".venv\Scripts\pythonw.exe" -m airbox.main
echo [Airbox] Started. Tray icon should appear and the panel window should open.
echo [Airbox] Hotkey: Ctrl+Shift+Space  ^|  Esc hides  ^|  Right-click tray icon to exit.
