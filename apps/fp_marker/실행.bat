@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 오탐 표시 도구

echo ==================================================
echo    오탐 표시 도구
echo ==================================================
echo.

rem ── 이미 켜져 있으면 서버를 또 띄우지 않고 화면만 연다 ──────────
set "PORT=8009"
netstat -ano -p tcp | findstr /r /c:"127.0.0.1:%PORT% .*LISTENING" >nul 2>nul
if not errorlevel 1 (
  echo  이미 실행 중입니다 — 화면만 엽니다.
  start "" "http://127.0.0.1:%PORT%/"
  exit /b 0
)

rem ── 기준 산출물이 있어야 띄울 수 있다 ────────────────────────
if not exist "..\..\data\03_derived\baseline24" (
  echo  [!] 기준 산출물이 없습니다.
  echo      먼저 프로젝트 루트에서 아래를 실행하십시오.
  echo.
  echo        uv run python src\analysis\build_baseline24.py
  echo.
  pause
  exit /b 1
)

rem ── 파이썬 고르기 — 프로젝트 가상환경이 1순위 ────────────────
set "PY=..\..\.venv\Scripts\python.exe"
if not exist "%PY%" (
  set "PY="
  where uv >nul 2>nul && set "PY=uv"
)
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  where py >nul 2>nul && set "PY=py"
)
if not defined PY (
  echo  [!] Python 을 찾지 못했습니다.
  echo      프로젝트 루트에서  uv sync  를 먼저 실행하십시오.
  echo.
  pause
  exit /b 1
)

echo  물 영역 안인데 녹조가 아닌 곳을 칠하는 도구입니다.
echo  칠한 결과는 data\03_derived\fp_marks\ 에 저장됩니다.
echo  이 창을 닫으면 서버가 꺼집니다.
echo.

rem 서버가 뜨면 스스로 브라우저를 연다 (run.py 가 0.8초 뒤 webbrowser.open).
rem 혹시 안 열리면 위에 찍힌 주소를 직접 여십시오.
if "%PY%"=="uv" (
  pushd ..\..
  uv run python apps\fp_marker\run.py
  popd
) else (
  "%PY%" -u run.py
)

echo.
echo  서버가 멈췄습니다.
pause
