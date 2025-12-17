@echo off
setlocal
pushd %~dp0

chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

echo [demo] 正在使用本地 env\python.exe 运行自动化冒烟测试...
if not exist env\python.exe (
  echo 未找到本地 Python 环境: env\python.exe
  echo 请先确认已按交付包流程解压並首次运行 start_app.bat 完成環境修复。
  pause
  exit /b 1
)

:: 提示管理员权限
whoami /groups | find "S-1-16-12288" >nul
if %ERRORLEVEL% NEQ 0 (
  echo 建议以“管理员身份运行”本脚本，避免自动化受限。
)

REM Default char root if not provided (repo\chars). Change to your production path if needed.
if not defined CHECKCHECK_CHAR_ROOT (
  set "CHECKCHECK_CHAR_ROOT=%~dp0chars"
)

REM Example: match by code strictly (no hardcoded file path)
set "DEMO_MAIN=J11B.5324.B.655.971"
echo [demo] CHAR_ROOT=%CHECKCHECK_CHAR_ROOT%
echo [demo] MAIN_CODE=%DEMO_MAIN%

env\python.exe tools\demo_vendor_automation.py --exe "C:\Users\video jet\Desktop\WH-VJ10001408.exe" --title-re ".*VJ-RT1.1 Pro.*" --main "%DEMO_MAIN%" %*
set ERR=%ERRORLEVEL%
echo [demo] 退出码: %ERR%
popd
pause


