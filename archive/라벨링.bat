@echo off
REM ─────────────────────────────────────────────────────────────
REM  녹조 라벨링 (웹) — 더블클릭으로 실행
REM  로컬 서버가 뜨고 브라우저가 자동으로 열린다.
REM  이 창을 닫으면 서버가 꺼진다.
REM ─────────────────────────────────────────────────────────────
cd /d "%~dp0"
chcp 65001 >nul
title 녹조 라벨링 서버  (이 창을 닫으면 종료)

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" v1\tools\webapp.py %*

echo.
echo 서버가 종료됐다.
pause
