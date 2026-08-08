@echo off
cd /d "%~dp0"
title 대청호 회남 녹조 뷰어

set "VIEWER=%~dp0data\03_derived\뷰어"
set "PORT=8900"

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY (
  echo [오류] Python 이 설치되어 있지 않습니다.
  echo        README.md 의 "환경 세팅" 항목을 먼저 따라 하세요.
  pause & exit /b 1
)

if not exist "%VIEWER%\index.html" (
  echo [오류] 뷰어 폴더를 찾을 수 없습니다: %VIEWER%
  echo        뷰어는 파생 산출물입니다. 아래 명령으로 먼저 생성하세요.
  echo          python src\analysis\process_alltif.py
  pause & exit /b 1
)

echo ====================================
echo    대청호 회남 녹조 뷰어
echo ====================================
echo   주소 : http://localhost:%PORT%
echo   잠시 후 브라우저가 자동으로 열립니다.
echo.
echo   ※ 이 창을 닫으면 서버가 꺼집니다. 종료는 Ctrl + C
echo ====================================
echo.

start "" http://localhost:%PORT%
cd /d "%VIEWER%"
%PY% -m http.server %PORT%
pause
