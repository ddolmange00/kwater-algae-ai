@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 녹조누리 시연 복원
rem 시연_초기화.bat 가 옮겨 둔 산출물을 되돌리고 색인을 다시 굽는다.
rem   인자 없음 = 20220831 과 20230904 둘 다.   특정 날짜만: 시연_복원.bat 20230904
if "%~1"=="" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\demo_reset.ps1" -Date 20220831 -Restore
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\demo_reset.ps1" -Date 20230904 -Restore
) else (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\demo_reset.ps1" -Date %~1 -Restore
)
echo.
pause
