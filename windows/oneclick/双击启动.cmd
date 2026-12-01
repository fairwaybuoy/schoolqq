@echo off
setlocal
cd /d "%~dp0"
for /d %%D in ("%~dp0*") do if exist "%%~fD\python\python.exe" (
  set "QQ_PACKAGE_DIR=%%~fD"
  goto launch
)
chcp 65001 >nul
echo 请先完整解压压缩包，再双击启动。
pause
exit /b 1

:launch
"%QQ_PACKAGE_DIR%\python\python.exe" -X utf8 -B "%QQ_PACKAGE_DIR%\school-qq-schedule-windows\windows\oneclick\launcher.py"
if not errorlevel 1 exit /b 0
pause
exit /b 1
