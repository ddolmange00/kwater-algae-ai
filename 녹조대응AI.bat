@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   녹조 대응 — AI 판정 (v1 1차 학습모델)
echo ================================================
echo.
echo  같은 화면·같은 눈금·같은 경보 규칙입니다. 다른 것은 무엇을 믿느냐 하나입니다.
echo  규칙식으로 보는 화면은 녹조대응.bat 입니다 (같이 띄울 수 있습니다).
echo  판정이 아직 없으면:  python v8\detect\infer.py --all
echo  창을 닫으면 서버가 꺼집니다.
echo.

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" v8\index.py --primary ai
"%PY%" v8\serve.py --primary ai
pause
