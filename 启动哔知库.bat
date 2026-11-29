@echo off
rem BiliKB PC 端 UI 启动器：双击即可，不弹出 PowerShell 窗口。
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "run_ui.py"
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "run_ui.py"
) else (
    echo 未找到 .venv，请先按 README 安装依赖。
    pause
)
