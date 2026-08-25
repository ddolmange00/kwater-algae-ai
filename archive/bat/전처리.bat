@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 녹조 전처리 — 원본 → dataset

REM ─────────────────────────────────────────────────────────────
REM  전처리 — raw 5밴드 TIFF → 라벨링 재료 (dataset/<촬영일>/)
REM    전처리.bat 20220920        기본 stride 4
REM    전처리.bat 20220920 1      전 캡처
REM  다 되면 라벨링.bat 으로 칠합니다.
REM
REM  ※ 촬영일을 DATE 라는 변수에 담지 말 것 — cmd 내장 변수(오늘 날짜)라
REM    비어 있어도 %DATE% 가 오늘로 채워져 "인자 없음" 검사가 통과해 버린다.
REM ─────────────────────────────────────────────────────────────

if "%~1"=="" (
  echo.
  echo   촬영일을 지정하십시오.  예:  전처리.bat 20220920
  echo.
  echo   녹조 강한 순:
  echo     20220920  37.8%%  ★ 심함
  echo     20220916  36.3%%  ★ 심함
  echo     20220831  26.3%%    보통
  echo     20221013  12.0%%    보통
  echo     20221011  11.3%%    보통
  echo.
  pause
  exit /b 1
)

set "STRIDE=%~2"
if "%STRIDE%"=="" set "STRIDE=4"

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" v8\learn\preprocess.py %~1 --out .\dataset --stride %STRIDE%
echo.
pause
