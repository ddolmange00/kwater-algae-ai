@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM ────────────────────────────────────────────────────────────────
REM  녹조누리 — 서버 하나 · 화면 하나 (v9)
REM    녹조누리.bat          AI 판정                   :8014
REM    녹조누리.bat ndci     규칙식 판정 (legacy)      :8015
REM    녹조누리.bat demo     표본을 다시 만든 뒤 띄운다
REM
REM  현장(현황·경보·대응·이력) · 산출 · 모델(라벨링·학습·진단 뷰어) · 설정이
REM  전부 이 하나에 있습니다. 라벨링.bat · 학습.bat · 진단뷰어.bat 은
REM  2026-08-26 에 없어졌습니다 — 이 창을 닫으면 돌던 학습·산출도 멈춥니다.
REM ────────────────────────────────────────────────────────────────

echo.
echo  ============================================================
echo    녹조누리 — 서버 하나 · 화면 하나
echo  ============================================================
echo   현장(현황·경보·대응·이력) · 산출 · 모델(라벨링·학습·뷰어) · 설정
echo   이 창을 닫으면 돌던 학습·산출도 같이 멈춥니다.
echo.

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

set PRIMARY=
set EXTRA=--no-demo
if /I "%~1"=="ndci" set PRIMARY=--primary ndci
if /I "%~1"=="ai"   set PRIMARY=--primary ai
if /I "%~1"=="demo" set EXTRA=--demo

echo.
echo   [1/2] 색인 — 새로 구운 촬영일이 있으면 색인합니다
"%PY%" v8\index.py %PRIMARY%
if errorlevel 1 (
  echo.
  echo   * 색인할 굽기가 없습니다. 빈 상태로 띄웁니다 ^(산출 › 촬영일에서 구우십시오^).
)

echo.
echo   [2/2] 녹조누리
"%PY%" v9\serve.py %PRIMARY% %EXTRA%

if errorlevel 1 (
  echo.
  echo   실행하지 못했습니다. 설치.bat 을 먼저 돌려 보십시오.
  pause
)
