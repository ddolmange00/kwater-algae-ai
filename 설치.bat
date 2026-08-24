@echo off
chcp 65001 >nul
cd /d %~dp0
setlocal

echo ============================================================
echo   kwater 드론 녹조탐지 - 설치 (가상환경 + 의존성)
echo ============================================================
echo.
echo 이 스크립트는 이 폴더 안에 .venv 를 만들고 필요한 패키지를
echo 설치합니다. venv 는 압축에 넣지 않는 것이 정석이라, 각 PC 에서
echo 이렇게 한 번 만들어 씁니다. (인터넷 필요 / 수 분 소요)
echo.

REM ── 파이썬 찾기: py 런처 우선, 없으면 python ──────────────
set "PY=py -3"
%PY% --version >nul 2>&1
if errorlevel 1 set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 (
  echo [오류] 파이썬을 찾을 수 없습니다. python.org 에서 3.10+ 설치 후
  echo        "Add python to PATH" 체크하고 다시 실행하세요.
  pause & exit /b 1
)

REM ── 가상환경 생성(이미 있으면 재사용) ─────────────────────
if exist ".venv\Scripts\python.exe" (
  echo [1/4] .venv 이미 있음 - 재사용
) else (
  echo [1/4] 가상환경 생성 .venv ...
  %PY% -m venv .venv
  if errorlevel 1 ( echo [오류] venv 생성 실패 & pause & exit /b 1 )
)
set "VPY=.venv\Scripts\python.exe"

echo [2/4] pip 업그레이드 ...
"%VPY%" -m pip install --upgrade pip

echo [3/4] 코어 + 지도(map) 의존성 설치 (torch numpy rasterio opencv pyproj tifffile) ...
"%VPY%" -m pip install -e ".[map]"
if errorlevel 1 ( echo [오류] 의존성 설치 실패 - 위 메시지 확인 & pause & exit /b 1 )

echo [4/4] 후처리(scum)/시각화 의존성 설치 (scipy matplotlib pillow) ...
"%VPY%" -m pip install scipy matplotlib pillow

echo.
echo ============================================================
echo   완료. 이제 아래 .bat 을 더블클릭해서 쓰면 됩니다.
echo     - 라벨링.bat        (라벨링 도구, numpy 만 있어도 동작)
echo     - 전처리.bat        (원본 - dataset)
echo     - 녹조대응.bat      (색인 + 대응서비스, 규칙식 판정)
echo     - 녹조대응AI.bat    (같은 화면을 AI 판정으로, torch 필요)
echo     - 녹조스컴.bat      (놓친 흰 스컴 후처리, scipy/rasterio 필요)
echo     - 녹조오버레이.bat  (진단 뷰어)
echo ============================================================
echo.
echo (참고) 라벨링만 쓸 거면 위 전체 설치가 무겁습니다.
echo        최소 설치는:  .venv\Scripts\python.exe -m pip install numpy
echo.
pause
