@echo off
chcp 65001 >nul
cd /d %~dp0
setlocal

echo ============================================================
echo   라벨링 도구만 쓰기 위한 최소 설치 (numpy 만, 빠름)
echo   * AI 프리필/굽기/서비스가 필요하면 대신 설치.bat 을 쓰세요.
echo ============================================================
echo.

set "PY=py -3"
%PY% --version >nul 2>&1
if errorlevel 1 set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 (
  echo [오류] 파이썬을 찾을 수 없습니다. python.org 에서 3.10+ 설치 후 다시 실행.
  pause & exit /b 1
)

if exist ".venv\Scripts\python.exe" (
  echo [1/2] .venv 재사용
) else (
  echo [1/2] 가상환경 생성 .venv ...
  %PY% -m venv .venv
  if errorlevel 1 ( echo [오류] venv 생성 실패 & pause & exit /b 1 )
)

echo [2/2] numpy 설치 ...
.venv\Scripts\python.exe -m pip install --upgrade pip numpy
if errorlevel 1 ( echo [오류] 설치 실패 & pause & exit /b 1 )

echo.
echo 완료. 이제 라벨링.bat 을 더블클릭하세요.
echo.
pause
