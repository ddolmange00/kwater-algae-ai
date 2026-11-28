@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 녹조누리 시연 초기화
rem 시연용 촬영일의 산출물을 _시연백업\ 으로 옮겨 「산출 전」으로 만든다. 원본·전처리 캡처는 그대로.
rem   인자 없음 = 20220831 과 20230904 둘 다.   특정 날짜만: 시연_초기화.bat 20230904
rem   되돌리기 = 시연_복원.bat
if "%~1"=="" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\demo_reset.ps1" -Date 20220831
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\demo_reset.ps1" -Date 20230904
) else (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\demo_reset.ps1" -Date %~1
)
echo.
pause
