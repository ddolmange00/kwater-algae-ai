@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
title 녹조 라벨링

echo ==========================================
echo    녹조 라벨링 도구
echo ==========================================
echo.

rem ---- Python 확인 ----
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY (
  echo [!] Python 이 설치돼 있지 않습니다.
  echo.
  echo     1^) https://www.python.org/downloads/ 접속
  echo     2^) 노란 Download 버튼으로 설치
  echo     3^) 설치 첫 화면에서 "Add python.exe to PATH" 를 꼭 체크
  echo     4^) 설치가 끝나면 이 파일을 다시 더블클릭
  echo.
  pause
  exit /b 1
)

rem ---- 필요한 패키지 확인 / 설치 ----
%PY% -c "import numpy, tifffile, cv2, PIL" >nul 2>nul
if errorlevel 1 (
  echo [설치] 처음 실행이라 필요한 프로그램을 받습니다. 몇 분 걸립니다...
  echo.
  %PY% -m pip install --upgrade pip
  %PY% -m pip install numpy tifffile opencv-python pillow
  %PY% -c "import numpy, tifffile, cv2, PIL" >nul 2>nul
  if errorlevel 1 (
    echo.
    echo [!] 설치에 실패했습니다. 인터넷 연결을 확인하고 다시 실행하세요.
    pause
    exit /b 1
  )
  echo.
  echo [설치 완료]
  echo.
)

rem ---- 원본 사진 폴더 찾기 ----
set "RAW="
for /d %%D in ("*다중분광영상*") do set "RAW=%cd%\%%D"
if not defined RAW for /d %%D in ("..\*다중분광영상*") do set "RAW=%%~fD"
if not defined RAW if exist "원본" set "RAW=%cd%\원본"

if not defined RAW (
  echo 원본 사진 폴더를 찾지 못했습니다.
  echo.
  echo   20220812 같은 '날짜 폴더'들이 들어있는 폴더를
  echo   탐색기에서 끌어다 이 창에 놓고 Enter 를 누르세요.
  echo.
  set /p "RAW=원본 폴더: "
)
set "RAW=!RAW:"=!"

if not exist "!RAW!" (
  echo.
  echo [!] 폴더를 찾을 수 없습니다: !RAW!
  pause
  exit /b 1
)

echo  원본 폴더 : !RAW!
echo  결과 폴더 : %cd%\dataset
echo.
echo  잠시 뒤 브라우저에 라벨링 화면이 열립니다.
echo  ** 라벨링하는 동안 이 검은 창을 끄지 마세요 **
echo.

%PY% tools\webapp.py --root "%cd%\dataset" --raw "!RAW!"
echo.
pause
