@echo off
chcp 65001 >nul
cd /d "%~dp0"
setlocal
title 녹조누리 — 오프라인 설치

set "PYEXE=%CD%\runtime\python\python.exe"
set "PYINSTALL=%CD%\offline\python-3.11.9-amd64.exe"
set "LOCK=%CD%\offline\requirements-windows-cpu.lock"
set "WHEELS=%CD%\offline\wheels"

echo ============================================================
echo   녹조누리 Windows 오프라인 설치
echo ============================================================
echo.

if not exist "%PYEXE%" (
  if not exist "%PYINSTALL%" (
    echo [오류] Python 오프라인 설치 파일이 없습니다: %PYINSTALL%
    pause & exit /b 1
  )
  echo [1/4] 패키지 폴더 안에 Python 3.11 설치 중...
  if not exist "runtime\python" mkdir "runtime\python"
  "%PYINSTALL%" /quiet InstallAllUsers=0 Include_launcher=0 Include_test=0 Include_doc=0 Include_pip=1 Include_tcltk=1 PrependPath=0 Shortcuts=0 TargetDir="%CD%\runtime\python"
  if errorlevel 1 ( echo [오류] Python 설치 실패 & pause & exit /b 1 )
)

echo [2/4] Python 확인...
"%PYEXE%" --version
if errorlevel 1 ( echo [오류] Python 실행 실패 & pause & exit /b 1 )

if not exist ".venv\Scripts\python.exe" (
  echo [3/4] 전용 가상환경 생성 중...
  "%PYEXE%" -m venv .venv
  if errorlevel 1 ( echo [오류] 가상환경 생성 실패 & pause & exit /b 1 )
) else (
  echo [3/4] 기존 가상환경 재사용
)

echo [4/4] 오프라인 패키지 설치 중... ^(CPU 기본판^)
".venv\Scripts\python.exe" -m pip install --no-index --find-links "%WHEELS%" -r "%LOCK%"
if errorlevel 1 ( echo [오류] 오프라인 패키지 설치 실패 & pause & exit /b 1 )

if not exist "greenalgae\data\ai\members" mkdir "greenalgae\data\ai\members"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "web\create_shortcut.ps1" -Launcher "%CD%\녹조누리.bat" >nul 2>&1
".venv\Scripts\python.exe" "packaging\verify_package.py" --installed
if errorlevel 1 ( echo [오류] 설치 검증 실패 & pause & exit /b 1 )

echo.
echo   설치 완료. 「녹조누리 실행.lnk」를 더블클릭하십시오.
echo.
pause
