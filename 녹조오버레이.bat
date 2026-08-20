@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   녹조 오버레이 — 위성지도 위에 정사영상 (진단용)
echo ================================================
echo.
echo  v7\out\^<촬영일^>\ 에 구워 둔 GeoTIFF 를 지도에 얹습니다.
echo  색범위를 그날 분위수로 잡으므로 날짜 간 비교는 안 됩니다 —
echo  그건 녹조대응.bat 쪽입니다.
echo  아직 안 구웠으면:  python v7\build.py 20230831
echo  창을 닫으면 서버가 꺼집니다.
echo.

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" v7\view.py
pause
