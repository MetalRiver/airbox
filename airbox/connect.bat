@echo off
setlocal
cd /d "%~dp0"
if exist "airbox.local.json" goto probe
if not exist ".venv\Scripts\python.exe" if exist "start.bat" call start.bat
:probe
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -B -c "import tkinter" >nul 2>nul
  if not errorlevel 1 (
    start "" ".venv\Scripts\pythonw.exe" -B connect.py
    exit /b 0
  )
)
python -B -c "import tkinter" >nul 2>nul
if not errorlevel 1 (
  python -B connect.py --detach
  exit /b 0
)
py -3 -B -c "import tkinter" >nul 2>nul
if not errorlevel 1 (
  py -3 -B connect.py --detach
  exit /b 0
)
echo Install Python 3.9+ with Tcl/Tk and run connect.bat again.
pause
exit /b 1
