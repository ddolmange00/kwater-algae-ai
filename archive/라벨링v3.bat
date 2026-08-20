@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   녹조 라벨링 v3 — v3 방사보정 데이터 확인/수정
echo ================================================
echo.
echo  data\dataset_v3 를 엽니다.
echo  임계값은 12일 전체가 하나를 씁니다 (v1 은 촬영일별이었습니다).
echo  아직 안 만들었으면:  python v3\learn\build.py
echo  창을 닫으면 서버가 꺼집니다.
echo.

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" v3\label\server.py
pause
