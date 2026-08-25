@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM ────────────────────────────────────────────────────────────────
REM  녹조누리 — 기상청 날씨누리 짜임의 대응 화면 (v9)
REM    녹조누리.bat          규칙식 판정 (NDWI+NDCI)   :8014
REM    녹조누리.bat ai       AI 판정 (v1 1차 학습모델) :8015
REM    녹조누리.bat demo     표본을 다시 만든 뒤 띄운다
REM
REM  옛 화면(v8/serve.py :8012)은 archive/ 로 물러났습니다. 이제
REM  **둘을 나란히 띄워 견줄 수 있습니다.**
REM ────────────────────────────────────────────────────────────────

echo.
echo  ============================================================
echo    녹조누리 — 상황실 화면 (기상청 날씨누리 짜임)
echo  ============================================================
echo   큰 숫자 하나(대응 대상 면적) → 지도 → 비행 이력 → 판정 신뢰도.
echo   이 화면 하나가 대응·경보·지시·스컴 후처리를 다 맡습니다.
echo.

set PRIMARY=
set EXTRA=
if /I "%~1"=="ai"   set PRIMARY=--primary ai
if /I "%~1"=="demo" set EXTRA=--demo

echo.
echo   [1/2] 색인 — 새로 구운 촬영일이 있으면 색인합니다
python v8\index.py %PRIMARY%
if errorlevel 1 (
  echo.
  echo   * 색인할 굽기가 없습니다. 표본으로 띄웁니다.
)

echo.
echo   [2/2] 녹조누리
python v9\serve.py %PRIMARY% %EXTRA%

if errorlevel 1 (
  echo.
  echo   실행하지 못했습니다. 설치.bat 을 먼저 돌려 보십시오.
  pause
)
