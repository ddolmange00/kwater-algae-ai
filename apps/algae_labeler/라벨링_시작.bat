@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 녹조 라벨링

echo ==========================================
echo    녹조 라벨링
echo ==========================================
echo.

rem 프로젝트 가상환경을 먼저 쓴다. 없으면 시스템 python.
set "PY=..\..\.venv\Scripts\python.exe"
if not exist "%PY%" (
  set "PY="
  where python >nul 2>nul && set "PY=python"
  if not defined PY where py >nul 2>nul && set "PY=py"
)
if not defined PY (
  echo [!] Python 을 찾지 못했습니다.
  echo     프로젝트 루트에서  uv sync  를 먼저 실행하세요.
  pause
  exit /b 1
)

rem 원본 폴더와 결과 폴더는 tools\webapp.py 가 프로젝트 구조에서 자동으로 잡는다.
rem   원본 = data\01_raw      결과 = data\02_interim
"%PY%" tools\webapp.py
echo.
pause
