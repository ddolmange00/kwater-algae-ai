@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 녹조누리 — 시연 FULL OPEN 공개 관문

REM ─────────────────────────────────────────────────────────────
REM  임시 공개 링크의 관문. 녹조누리 본체(8014) 앞에 서서
REM  **GET 만 통과**시키고 나머지는 403 으로 끊는다.
REM
REM    바깥 18014  →(공유기)→  이 PC 8090  →  본체 127.0.0.1:8014
REM
REM  왜 필요한가 — 본체에는 인증이 없고, POST 중에 PC 를 조작하는 것들이 있다
REM  (/api/setup/install · /api/restart · /api/run · /api/browse).
REM  링크를 아는 누구나 그걸 부를 수 있으므로 앞에 관문을 세운다.
REM
REM  이 창을 닫으면 링크가 죽는다. PC 를 꺼도 죽는다 —
REM  24시간 살리려면 서버에 올려야 한다 (읽어보기.md).
REM ─────────────────────────────────────────────────────────────

set PY=..\.worktrees\team-final\.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

set GATE_HOST=0.0.0.0
set GATE_PORT=8090
set GATE_UPSTREAM=http://127.0.0.1:8014
set GATE_FULL_OPEN=1

echo.
echo  ============================================================
echo    시연 FULL OPEN 공개 관문
echo  ============================================================
echo    바깥 주소 : http://222.109.182.119:18014
echo    본체      : %GATE_UPSTREAM%
echo    웹앱 기능 전체 통과 · AI 사전라벨/학습/산출/설정 포함
echo.
echo    ※ 본체(녹조누리.bat)가 먼저 떠 있어야 합니다.
echo    ※ 이 창을 닫으면 링크가 끊깁니다.
echo.

"%PY%" readonly_gate.py
echo.
echo   관문이 멈췄습니다.
pause
