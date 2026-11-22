@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 녹조 심각구역 지도

echo ==================================================
echo    녹조 심각구역 지도
echo ==================================================
echo.

rem ── 이미 켜져 있으면 서버를 또 띄우지 않고 화면만 연다 ──────────
rem     두 번 눌렀을 때 "포트가 이미 사용 중" 오류로 죽던 것을 막는다.
set "PORT=8010"
netstat -ano -p tcp | findstr /r /c:"127.0.0.1:%PORT% .*LISTENING" >nul 2>nul
if not errorlevel 1 (
  echo  이미 실행 중입니다 — 화면만 엽니다.
  start "" "http://127.0.0.1:%PORT%/"
  exit /b 0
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

rem ── Docker 안내 (없어도 이미 처리된 촬영일은 볼 수 있다) ──────
where docker >nul 2>nul
if errorlevel 1 (
  echo  [알림] Docker 가 없습니다.
  echo         새 사진의 카메라 자세를 풀 수 없어 처리가 자세 단계에서 멈춥니다.
  echo         이미 처리된 촬영일을 보는 것은 됩니다.
  echo.
)

echo  사진 폴더는 화면의 [폴더 추가] 로 등록하십시오.
echo  이 창을 닫으면 서버가 꺼집니다.
echo.

rem 서버가 뜨면 스스로 브라우저를 연다 (run.py 가 1초 뒤 webbrowser.open).
rem 혹시 안 열리면 위에 찍힌 주소를 직접 여십시오.
if "%PY%"=="uv" (
  pushd ..\..
  uv run python apps\algae_map\run.py --port %PORT%
  popd
) else (
  "%PY%" run.py --port %PORT%
)

echo.
echo  서버가 멈췄습니다.
pause
