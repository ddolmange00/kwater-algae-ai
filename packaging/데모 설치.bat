@echo off
chcp 65001 >nul
cd /d "%~dp0"
setlocal
title 녹조누리 오프라인 설치

REM 2026-09-05 fix. See notes at the end of this file.
REM  - verify .venv is Python 3.11 (rebuild if not)  <= root cause of "torch==2.5.1+cpu (from versions: none)"
REM  - check the torch wheel really exists before pip
REM  - final check = real import + model load, not verify_package.py

set "PYEXE=%CD%\runtime\python\python.exe"
set "PYINSTALL=%CD%\offline\python-3.11.9-amd64.exe"
set "LOCK=%CD%\offline\requirements-windows-cpu.lock"
set "WHEELS=%CD%\offline\wheels"
set "VPY=%CD%\.venv\Scripts\python.exe"

echo ============================================================
echo   녹조누리 Windows 오프라인 설치
echo ============================================================
echo.

if exist "%PYEXE%" goto check_python
if not exist "%PYINSTALL%" (
  echo [오류] Python 오프라인 설치 파일이 없습니다: %PYINSTALL%
  pause & exit /b 1
)
echo [1/5] 패키지 폴더 안에 Python 3.11 설치 중...
if not exist "runtime\python" mkdir "runtime\python"
"%PYINSTALL%" /quiet InstallAllUsers=0 Include_launcher=0 Include_test=0 Include_doc=0 Include_pip=1 Include_tcltk=1 PrependPath=0 Shortcuts=0 TargetDir="%CD%\runtime\python"
if errorlevel 1 ( echo [오류] Python 설치 실패 & pause & exit /b 1 )

if exist "%PYEXE%" goto check_python
for /f "delims=" %%p in ('py -3.11 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%p"
if not exist "%PYEXE%" (
  echo [오류] Python 3.11 을 찾지 못했습니다.
  echo        offline 폴더의 python-3.11.9-amd64.exe 를 직접 실행해 설치하신 뒤
  echo        이 파일을 다시 실행하십시오.
  pause & exit /b 1
)

:check_python
echo [2/5] Python 확인...
"%PYEXE%" --version
if errorlevel 1 ( echo [오류] Python 실행 실패 & pause & exit /b 1 )

"%PYEXE%" -c "import os,sys; sys.exit(1 if len(os.getcwd())>120 else 0)"
if errorlevel 1 (
  echo.
  echo   [주의] 이 폴더의 경로가 깁니다. 윈도우 260자 제한 때문에 설치가 깨질 수 있습니다.
  echo          설치가 실패하면 폴더를 C:\녹조누리 처럼 짧은 경로로 옮기신 뒤 다시 실행하십시오.
  echo.
)

echo [3/5] 오프라인 꾸러미 확인...
if not exist "%LOCK%" (
  echo [오류] 목록 파일이 없습니다: %LOCK%
  pause & exit /b 1
)
if not exist "%WHEELS%\torch-*.whl" (
  echo [오류] torch 꾸러미 파일이 없습니다: %WHEELS%
  echo        압축이 덜 풀렸거나 백신이 지웠을 수 있습니다. 195 MB 짜리 파일입니다.
  echo        Nokjonuri-Windows-x64.zip 을 다시 풀어 주십시오.
  pause & exit /b 1
)

echo [4/5] 전용 가상환경 준비...
if not exist "%VPY%" goto make_venv
"%VPY%" -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,11) else 1)" >nul 2>&1
if errorlevel 1 goto rebuild_venv
echo       기존 .venv 재사용 - Python 3.11 확인
goto install_pkgs

:rebuild_venv
echo       기존 .venv 가 Python 3.11 이 아닙니다. 지우고 다시 만듭니다.
rmdir /s /q ".venv"
if exist "%VPY%" (
  echo [오류] .venv 를 지우지 못했습니다.
  echo        녹조누리 창과 브라우저를 닫으신 뒤 이 파일을 다시 실행하십시오.
  pause & exit /b 1
)

:make_venv
echo       가상환경 생성 중...
"%PYEXE%" -m venv ".venv"
if errorlevel 1 ( echo [오류] 가상환경 생성 실패 & pause & exit /b 1 )

:install_pkgs
echo [5/5] 오프라인 패키지 설치 중... CPU 기본판, 5~15분 걸립니다.
"%VPY%" -m pip install --no-index --find-links "%WHEELS%" -r "%LOCK%"
if errorlevel 1 (
  echo [오류] 오프라인 패키지 설치 실패
  pause & exit /b 1
)

if not exist "greenalgae\data\ai\members" mkdir "greenalgae\data\ai\members"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "web\create_shortcut.ps1" -Launcher "%CD%\녹조누리.bat" >nul 2>&1

echo.
echo   설치 확인 중...
"%VPY%" -c "import sys,torch,numpy,PIL,rasterio,cv2,pyproj,tifffile,imagecodecs,scipy,matplotlib; print('  Python', sys.version.split()[0], '/ torch', torch.__version__)"
if errorlevel 1 (
  echo [오류] 꾸러미를 불러오지 못했습니다. 위 메시지를 확인하십시오.
  pause & exit /b 1
)
"%VPY%" -c "import pathlib, torch; m = pathlib.Path('runs/active.txt').read_text(encoding='utf-8').strip(); torch.load(m, map_location='cpu', weights_only=False); print('  model load OK :', m)"
if errorlevel 1 (
  echo [오류] 판정 모델을 불러오지 못했습니다.
  pause & exit /b 1
)

echo.
echo   설치 완료. 바탕화면의 「녹조누리 실행」 아이콘을 더블클릭하십시오.
echo   아이콘이 없으면 이 폴더의 녹조누리.bat 을 실행하십시오.
echo.
pause
exit /b 0

REM ────────────────────────────────────────────────────────────────
REM  2026-09-05 수정 내용
REM
REM  「설치.bat」 은 시스템에 깔린 파이썬(3.12·3.13 등)으로 .venv 를 만든다.
REM  그 .venv 가 남아 있으면 이 설치본이 그대로 재사용해 버렸고,
REM  오프라인 휠은 cp311(파이썬 3.11) 전용이라 하나도 맞지 않아
REM      ERROR: Could not find a version that satisfies the requirement torch==2.5.1+cpu
REM  로 죽었다. 그래서 .venv 의 파이썬 버전을 검사해 3.11 이 아니면 다시 만든다.
REM
REM  마지막 확인도 verify_package.py 에서 실제 import·모델 적재로 바꿨다.
REM  verify_package.py 는 배포본을 만들 때 하는 감사라, 앱을 한 번 띄운 PC 에서는
REM  greenalgae\data 에 남은 실행 흔적 때문에 헛되이 「검증 실패」 로 죽었다.
REM ────────────────────────────────────────────────────────────────
