@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   녹조 대응 — 실시간 모니터링 (규칙식 판정)
echo ================================================
echo.
echo  휴대폰 화면으로 보면 좋습니다 (브라우저 F12 → 기기 모드).
echo  구워 둔 촬영일을 색인한 뒤 서비스를 엽니다.
echo  창을 닫으면 서버가 꺼집니다.
echo.

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" v7\index.py
"%PY%" v7\serve.py
pause
