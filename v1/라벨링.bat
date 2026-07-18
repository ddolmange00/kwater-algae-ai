@echo off
REM ─────────────────────────────────────────────────────────────
REM  녹조 라벨링 (v1 · 팀 전처리 데이터)
REM  두 화면 라벨러 — 왼쪽 참조 / 오른쪽 클로로필 지수
REM  데이터는 v1\dataset (build_dataset.py 로 미리 생성)
REM ─────────────────────────────────────────────────────────────
cd /d "%~dp0"
chcp 65001 >nul
title 녹조 라벨링 v1  ·  이 창을 닫으면 종료

set PY=..\.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" webapp.py --root "%~dp0dataset" %1 %2

echo.
echo 서버 종료.
pause
