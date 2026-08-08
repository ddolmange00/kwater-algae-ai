@echo off
cd /d "%~dp0"
title 녹조 라벨링 웹앱
setlocal enabledelayedexpansion

set "TOOLS=%~dp0apps\algae_labeler\tools"
set "DATA=%~dp0data\이정민_라벨링_5종"
set "PORT=8765"

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY (
  echo [오류] Python 이 설치되어 있지 않습니다.
  echo        README.md 의 "환경 세팅" 항목을 먼저 따라 하세요.
  pause & exit /b 1
)

if not exist "%TOOLS%\webapp.py" (
  echo [오류] 라벨링 도구를 찾을 수 없습니다: %TOOLS%\webapp.py
  pause & exit /b 1
)

if not exist "%DATA%" (
  echo [오류] 데이터 폴더가 없습니다: %DATA%
  echo        구글 드라이브에서 라벨링 데이터를 내려받아 위 경로에 두세요.
  pause & exit /b 1
)

echo ====================================
echo    녹조 라벨링 웹앱
echo ====================================
echo   주소   : http://127.0.0.1:%PORT%
echo   데이터 : %DATA%
echo.
echo   ※ 이 창을 닫으면 저장이 안 됩니다. 종료는 Ctrl + C
echo ====================================
echo.

cd /d "%TOOLS%"
%PY% webapp.py --root "%DATA%" --port %PORT%
pause
