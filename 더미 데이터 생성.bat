@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "ACTION=create"
if /I "%~1"=="clean" set "ACTION=clean"
if /I "%~1"=="remove" set "ACTION=clean"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0web\dummy_data.ps1" -Action %ACTION%
if errorlevel 1 (
  echo.
  echo   [오류] 더미 데이터 작업을 완료하지 못했습니다.
  pause
  exit /b 1
)

echo.
if /I "%ACTION%"=="clean" (
  echo   더미 데이터를 정리했습니다. 앱을 새로고침하면 빈 상태로 표시됩니다.
) else (
  echo   도움말 촬영용 더미 데이터를 만들었습니다.
  echo   앱을 새로고침한 뒤 사용하십시오.
  echo   정리: 더미 데이터 생성.bat clean
)
echo.
pause
