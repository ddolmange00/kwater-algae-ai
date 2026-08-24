@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM ─────────────────────────────────────────────────────────────
REM  녹조 대응 — 색인·경보를 굽고 화면을 연다.
REM    녹조대응.bat          규칙식 판정 (NDWI+NDCI)   :8012
REM    녹조대응.bat ai       AI 판정 (v1 1차 학습모델) :8013
REM    녹조대응.bat 뷰어     진단 뷰어 (그날 분위수)   :8011
REM
REM  코드는 한 벌이다. 규칙식과 AI 는 화면도 눈금도 경보 규칙도 같고,
REM  다른 것은 --primary 손잡이 하나 — 무엇을 믿느냐뿐이다.
REM  둘을 같이 띄워 어디가 갈리는지 보는 것이 본래 쓰임이다 (창을 둘 열면 된다).
REM ─────────────────────────────────────────────────────────────

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

if /i "%~1"=="뷰어" goto view
if /i "%~1"=="view" goto view
if /i "%~1"=="ai" goto ai
goto ndci

:ndci
title 녹조 대응 — 규칙식 :8012  (이 창을 닫으면 서버가 꺼집니다)
echo ================================================
echo   녹조 대응 — 실시간 모니터링 (규칙식 판정)
echo ================================================
echo.
echo  휴대폰 화면으로 보면 좋습니다 (브라우저 F12 → 기기 모드).
echo  구워 둔 촬영일을 색인한 뒤 서비스를 엽니다.
echo  AI 판정으로 보려면:  녹조대응.bat ai
echo  창을 닫으면 서버가 꺼집니다.
echo.
"%PY%" v8\index.py
"%PY%" v8\serve.py
goto done

:ai
title 녹조 대응 — AI :8013  (이 창을 닫으면 서버가 꺼집니다)
echo ================================================
echo   녹조 대응 — AI 판정 (v1 1차 학습모델)
echo ================================================
echo.
echo  같은 화면·같은 눈금·같은 경보 규칙입니다. 다른 것은 무엇을 믿느냐 하나입니다.
echo  규칙식 화면은 녹조대응.bat (인자 없이) 입니다 — 같이 띄울 수 있습니다.
echo  판정이 아직 없으면:  python v8\detect\infer.py --all
echo  놓친 흰 스컴까지 심으려면 먼저:  녹조스컴.bat
echo  창을 닫으면 서버가 꺼집니다.
echo.
"%PY%" v8\index.py --primary ai
"%PY%" v8\serve.py --primary ai
goto done

:view
title 녹조 오버레이 — 진단 뷰어 :8011  (이 창을 닫으면 서버가 꺼집니다)
echo ================================================
echo   녹조 오버레이 — 위성지도 위에 정사영상 (진단용)
echo ================================================
echo.
echo  v8\out\^<촬영일^>\ 에 구워 둔 GeoTIFF 를 지도에 얹습니다.
echo  색범위를 그날 분위수로 잡으므로 날짜 간 비교는 안 됩니다 —
echo  그건 녹조대응.bat 쪽입니다.
echo  아직 안 구웠으면:  python v8\build.py 20230831
echo  창을 닫으면 서버가 꺼집니다.
echo.
"%PY%" v8\view.py
goto done

:done
echo.
pause
