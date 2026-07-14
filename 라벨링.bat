@echo off
REM ─────────────────────────────────────────────────────────────
REM  녹조 라벨링 앱 — 더블클릭으로 실행
REM  촬영일 고르는 화면이 먼저 뜬다 (녹조 강한 순으로 정렬됨).
REM ─────────────────────────────────────────────────────────────
cd /d "%~dp0"

set PY=.venv\Scripts\pythonw.exe
if not exist "%PY%" set PY=pythonw.exe

REM 콘솔 없이 실행 (pythonw)
start "" "%PY%" tools\label_gui.py %*
exit
