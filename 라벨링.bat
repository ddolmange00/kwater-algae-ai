@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 녹조 라벨링 — 웹앱  (이 창을 닫으면 서버가 꺼집니다)

REM ─────────────────────────────────────────────────────────────
REM  라벨링 (웹) — 로컬 서버가 뜨고 브라우저가 자동으로 열립니다.
REM    라벨링.bat                       기본 (dataset/)
REM    라벨링.bat --root .\dataset      폴더를 지정할 때
REM  칠할 재료는 전처리.bat 이 만듭니다.
REM ─────────────────────────────────────────────────────────────

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" v8\learn\webapp.py %*

echo.
echo 서버가 꺼졌습니다.
pause
