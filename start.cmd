@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo [ERROR] 未找到 .venv，请先运行 setup.cmd 或联系维护者。
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" app.py
