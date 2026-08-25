@echo off
chcp 65001 >nul
cd /d "%~dp0"
setlocal
title kwater 드론 녹조 — 설치

REM ─────────────────────────────────────────────────────────────
REM  설치 — 이 폴더 안에 .venv 를 만들고 의존성을 넣는다.
REM    설치.bat            전부 (굽기·판정·후처리·서비스)
REM    설치.bat 라벨링     numpy 하나만 (라벨링 도구만 쓸 때, 빠름)
REM  venv 는 압축에 넣지 않는 것이 정석이라 각 PC 에서 한 번 만들어 쓴다.
REM ─────────────────────────────────────────────────────────────

set "MIN="
if /i "%~1"=="라벨링" set "MIN=1"
if /i "%~1"=="label" set "MIN=1"

echo ============================================================
if defined MIN (
  echo   설치 — 라벨링 도구만 ^(numpy 하나, 빠름^)
) else (
  echo   설치 — 전부 ^(가상환경 + 의존성^) · 인터넷 필요 / 수 분
)
echo ============================================================
echo.

REM ── 파이썬 찾기: py 런처 우선, 없으면 python ──
set "PY=py -3"
%PY% --version >nul 2>&1
if errorlevel 1 set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 (
  echo [오류] 파이썬을 찾을 수 없습니다. python.org 에서 3.10+ 를 설치하고
  echo        "Add python to PATH" 를 체크한 뒤 다시 실행하십시오.
  pause & exit /b 1
)

REM ── 가상환경 (이미 있으면 재사용) ──
if exist ".venv\Scripts\python.exe" (
  echo [1/3] .venv 이미 있습니다 — 재사용
) else (
  echo [1/3] 가상환경 만드는 중 .venv ...
  %PY% -m venv .venv
  if errorlevel 1 ( echo [오류] venv 생성 실패 & pause & exit /b 1 )
)
set "VPY=.venv\Scripts\python.exe"

echo [2/3] pip 올리는 중 ...
"%VPY%" -m pip install --upgrade pip

if defined MIN (
  echo [3/3] numpy 설치 ...
  "%VPY%" -m pip install numpy
  if errorlevel 1 ( echo [오류] 설치 실패 & pause & exit /b 1 )
  echo.
  echo   됐습니다 — 라벨링.bat 을 더블클릭하십시오.
  echo   나중에 굽기·판정·서비스까지 쓰려면 설치.bat 을 인자 없이 다시 실행하면 됩니다.
  echo.
  pause & exit /b 0
)

echo [3/3] 의존성 설치 (torch numpy rasterio opencv pyproj tifffile scipy matplotlib pillow) ...
"%VPY%" -m pip install -e ".[map,tools,viz]"
if errorlevel 1 ( echo [오류] 설치 실패 — 위 메시지를 확인하십시오 & pause & exit /b 1 )

echo.
echo ============================================================
echo   됐습니다. 이제 아래를 더블클릭해서 쓰면 됩니다.
echo.
echo     라벨링.bat      라벨링 웹앱 — 전처리도 여기서 (간격 1~8, 기본 4)
echo     학습.bat        칠한 라벨로 이 PC 에서 모델을 다시 만든다
echo.
echo     녹조누리.bat    상황실 화면  :8014     ^(대응^·경보^·지시^·스컴 후처리^)
echo       녹조누리.bat ai      AI 판정      :8015
echo     진단뷰어.bat    구워 둔 정사영상을 뜯어본다  :8011
echo     밴드비교.bat    두 지점 raw 5밴드 스펙트럼   :8830
echo.
echo   굽기와 AI 판정은 명령으로 돕니다 (GPU·촬영일 인자가 필요합니다):
echo     python v8\build.py ^<날짜^>  ·  python v8\detect\infer.py ^<날짜^>
echo ============================================================
echo.
pause
