@echo off
setlocal
cd /d "%~dp0"
echo 正在准备本地 Python 环境（本工具没有第三方依赖）...
if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3 -m venv .venv
  ) else (
    python -m venv .venv
  )
)
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] 无法创建 .venv，请安装 Python 3.10+ 后重试。
  pause
  exit /b 1
)
echo.
echo 准备完成。双击 start.cmd 启动。
pause
