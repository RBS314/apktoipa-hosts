@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo First start: setting up...
  py -3 -m venv .venv || goto :fail
)
.venv\Scripts\python -c "import PIL" 2>nul || .venv\Scripts\python -m pip install -q pillow || goto :fail
if "%~1"=="" (start "" .venv\Scripts\pythonw -m apktoipa) else (.venv\Scripts\python -m apktoipa %* & pause)
exit /b 0
:fail
echo Setup failed. Python 3.10 or newer and an internet connection are needed.
pause
exit /b 1
