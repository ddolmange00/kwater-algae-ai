@echo off
REM ─────────────────────────────────────────────────────────────
REM  전처리 — raw TIFF → 라벨링 재료
REM  사용:  전처리.bat 20220920        (기본 stride 4)
REM         전처리.bat 20220920 1      (전 캡처)
REM ─────────────────────────────────────────────────────────────
cd /d "%~dp0"
chcp 65001 >nul

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

set DATE=%1
set STRIDE=%2
if "%STRIDE%"=="" set STRIDE=4

if "%DATE%"=="" (
  echo.
  echo   촬영일을 지정할 것.  예:  전처리.bat 20220920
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

"%PY%" v1\tools\preprocess.py %DATE% --out .\dataset --stride %STRIDE%
echo.
pause
