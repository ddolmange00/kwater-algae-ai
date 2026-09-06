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

if exist "%PYEXE%" goto haspy

if not exist "%PYINSTALL%" (
  echo [오류] Python 오프라인 설치 파일이 없습니다: %PYINSTALL%
  pause & exit /b 1
)
echo [1/4] 패키지 폴더 안에 Python 3.11 설치 중...
if not exist "runtime\python" mkdir "runtime\python"
"%PYINSTALL%" /quiet InstallAllUsers=0 Include_launcher=0 Include_test=0 Include_doc=0 Include_pip=1 Include_tcltk=1 PrependPath=0 Shortcuts=0 TargetDir="%CD%\runtime\python"
if exist "%PYEXE%" goto haspy

rem 설치 프로그램이 조용히 아무 일도 안 하고 끝나는 경우가 있다 - 이 PC 에 같은 판
rem (Python 3.11.9 64-bit)이 이미 「설치됨」으로 등록돼 있으면 새 자리에 다시 깔지
rem 않는다. 종료 코드도 0 이라 성공처럼 보인다 (실측 2026-09-06). 그때는 이 PC 에
rem 이미 있는 3.11 을 찾아 그것으로 가상환경을 만든다 - 필요한 것은 3.11 하나다.
echo       꾸러미 안에 깔리지 않았습니다 - 이 PC 의 Python 3.11 을 찾습니다...
for /f "delims=" %%p in ('py -3.11 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%p"
if exist "%PYEXE%" (
  echo       찾았습니다: %PYEXE%
  goto haspy
)

echo.
echo [오류] Python 3.11 을 준비하지 못했습니다.
echo        이 PC 에 「Python 3.11.9 (64-bit)」가 등록돼 있으나 파일이 없는 상태로
echo        보입니다. 설정 › 앱 › 설치된 앱 에서 그것을 제거하신 뒤 이 파일을
echo        다시 실행하십시오.
pause & exit /b 1

:haspy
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
rem 바탕화면 바로가기는 **시작 단추**를 가리킨다 (녹조누리.bat 은 설치를 안 챙긴다)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "web\create_shortcut.ps1" -Launcher "%CD%\녹조누리 시작.bat" >nul 2>&1
".venv\Scripts\python.exe" "packaging\verify_package.py" --installed
if errorlevel 1 ( echo [오류] 설치 검증 실패 & pause & exit /b 1 )

echo.
echo   설치 완료.
rem 「녹조누리 시작.bat」이 부를 때(/auto)는 여기서 멈추지 않는다 — 바로 이어서 띄운다.
if /i "%~1"=="/auto" exit /b 0
echo   「녹조누리 시작.bat」을 더블클릭하십시오.
echo.
pause
