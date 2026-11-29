@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" goto run_ui
if exist ".venv\Scripts\python.exe" goto run_console
echo BiliKB: .venv not found. Run the installation steps in README.md first.
pause
exit /b 2

:run_ui
start "" ".venv\Scripts\pythonw.exe" "run_ui.py"
exit /b 0

:run_console
".venv\Scripts\python.exe" "run_ui.py"
exit /b %errorlevel%