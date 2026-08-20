@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   녹조 대응 — AI 판정 (v1 1차 학습모델)
echo ================================================
echo.
echo  v6 가 판정한 촬영일을 색인한 뒤 서비스를 엽니다.
echo  규칙식으로 보는 화면은 녹조대응.bat 입니다 (같이 띄울 수 있습니다).
echo  창을 닫으면 서버가 꺼집니다.
echo.

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" v6\build.py
"%PY%" v6\serve.py
pause
