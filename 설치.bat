@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "greenalgae\data\ai\members" mkdir "greenalgae\data\ai\members"
setlocal
title 녹조누리 — 설치

REM ─────────────────────────────────────────────────────────────
REM  설치 — 이 폴더 안에 .venv 를 만들고 화면이 뜨는 최소(numpy·pillow)만 넣은 뒤
REM  녹조누리를 띄운다. 나머지(rasterio · torch · opencv …)는 화면의
REM  「정보 › 설치 마법사」 가 GPU 를 보고 알맞은 판을 고른다.
REM    설치.bat            .venv + numpy·pillow → 녹조누리 실행 (마법사가 이어받음)
REM    설치.bat 전부       화면 없이 전부 (인터넷 필요 / 수 분)
REM    설치.bat 라벨링     numpy 하나만 (라벨링 도구만 쓸 때)
REM  venv 는 압축에 넣지 않는 것이 정석이라 각 PC 에서 한 번 만들어 쓴다.
REM ─────────────────────────────────────────────────────────────

set "MODE=%~1"

echo ============================================================
echo   녹조누리 설치
echo ============================================================
echo.

REM ── 파이썬 찾기: py 런처 우선, 없으면 python ──
set "PY=py -3"
%PY% --version >nul 2>&1
if errorlevel 1 set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 (
  echo [오류] 파이썬을 찾을 수 없습니다. python.org 에서 3.10 이상을 설치하고
  echo        "Add python to PATH" 를 체크한 뒤 다시 실행하십시오.
  pause & exit /b 1
)
for /f "tokens=2" %%v in ('%PY% --version 2^>^&1') do set "PYVER=%%v"
echo   파이썬 %PYVER%

REM ── 가상환경 (이미 있으면 재사용) ──
if exist ".venv\Scripts\python.exe" (
  echo [1/3] .venv 이미 있음 — 재사용
) else (
  echo [1/3] 가상환경 만드는 중 .venv ...
  %PY% -m venv .venv
  if errorlevel 1 ( echo [오류] venv 생성 실패 & pause & exit /b 1 )
)
set "VPY=.venv\Scripts\python.exe"

echo [2/3] pip 올리는 중 ...
"%VPY%" -m pip install --upgrade pip --quiet

if /i "%MODE%"=="전부" goto full
if /i "%MODE%"=="all" goto full

echo [3/3] numpy · pillow 설치 (화면이 뜨는 최소) ...
REM pillow 가 빠지면 서버는 뜨지만 구역 사진과 이력 썸네일이 「—」로 빈다
REM (api/preview 가 색인 PNG 를 잘라 만드는데 그 일을 pillow 가 한다).
"%VPY%" -m pip install numpy pillow --quiet
if errorlevel 1 ( echo [오류] 설치 실패 — 인터넷 연결을 확인하십시오 & pause & exit /b 1 )

if /i "%MODE%"=="라벨링" goto minimal
if /i "%MODE%"=="label" goto minimal

echo.
echo   됐습니다. 녹조누리를 띄웁니다 — 화면의 「정보 › 설치 마법사」 에서
echo   판정·산출(rasterio 등) · 학습(torch) 을 GPU 에 맞춰 마저 설치하십시오.
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0web\create_shortcut.ps1" -Launcher "%~dp0녹조누리.bat" >nul 2>&1
"%VPY%" greenalgae\index.py >nul 2>&1
"%VPY%" web\serve.py
exit /b

:minimal
echo.
echo   됐습니다 — 녹조누리.bat 을 더블클릭하고 모델 › 라벨링 으로 가십시오.
echo   나중에 산출·판정·학습까지 쓰려면 화면의 「정보 › 설치 마법사」 를 여십시오.
echo   바탕화면의 「녹조누리」 아이콘으로도 실행할 수 있습니다.
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0web\create_shortcut.ps1" -Launcher "%~dp0녹조누리.bat" >nul 2>&1
pause & exit /b 0

:full
echo [3/3] 의존성 전부 (torch numpy rasterio opencv pyproj tifffile scipy matplotlib pillow) ...
"%VPY%" -m pip install -e ".[map,tools,viz]"
if errorlevel 1 ( echo [오류] 설치 실패 — 위 메시지를 확인하십시오 ^(화면의 설치 마법사가 사유를 짚어 줍니다^) & pause & exit /b 1 )
echo.
echo ============================================================
echo   됐습니다. 녹조누리.bat 을 더블클릭하십시오.
echo     녹조누리.bat        AI 판정      :8014
echo     녹조누리.bat ndci   규칙식       :8015
echo     바탕화면 녹조누리 아이콘도 생성했습니다.
echo   GPU 용 torch(CUDA) 는 화면의 「정보 › 설치 마법사」 에서 판을 골라 다시 설치할 수 있습니다.
echo ============================================================
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0web\create_shortcut.ps1" -Launcher "%~dp0녹조누리.bat" >nul 2>&1
pause
