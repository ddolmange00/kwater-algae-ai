@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 녹조누리

rem ------------------------------------------------------------------
rem  녹조누리 - 단추 하나로 시작
rem
rem  받은 사람은 압축을 풀고 이것만 누르면 된다. 설치가 안 돼 있으면 먼저
rem  설치하고, 돼 있으면 바로 띄운다. "설치 먼저, 그 다음 실행"을 사람이
rem  기억하게 하면 반드시 순서를 건너뛰고 "안 켜진다"가 된다.
rem
rem  .venv 는 있는 것만으로 부족하다. 판이 맞아야 하고 꾸러미가 실제로 들어
rem  있어야 한다. 다른 PC 에서 만든 .venv 가 딸려 오거나 설치가 도중에 끊겨
rem  껍데기만 남는 일이 있다 - 그때 그냥 띄우면 알 수 없는 오류로 죽는다.
rem
rem  주석에도 ASCII 만 쓴다. cmd 는 chcp 이전에 파일을 읽으므로, 3바이트
rem  기호(U+2550 같은 것)를 넣으면 그 줄부터 해석이 어긋나 배치가 통째로
rem  깨진다 - 실측으로 set 줄까지 밀려 나갔다.
rem ------------------------------------------------------------------

set "VENV=.venv\Scripts\python.exe"
set "NEED=3.11"
set "VER=none"
set "WHY=처음 실행입니다 - 설치부터 합니다"

if not exist "%VENV%" goto install

for /f "tokens=2" %%v in ('"%VENV%" --version 2^>^&1') do set "VER=%%v"
echo %VER%| findstr /b /c:"%NEED%" >nul
if errorlevel 1 goto badver

"%VENV%" -c "import numpy, rasterio" >nul 2>&1
if errorlevel 1 goto halfway

goto run

:badver
echo.
echo   설치된 파이썬이 %VER% 입니다 - 이 꾸러미는 %NEED% 이 필요합니다.
echo.
set "WHY=파이썬 판이 맞지 않아 다시 설치합니다"
goto install

:halfway
echo.
echo   설치가 덜 끝난 것 같습니다 ^(꾸러미 없음^).
echo.
set "WHY=설치가 덜 끝나 다시 설치합니다"
goto install

:install
echo ============================================================
echo   %WHY% ^(5~15분, 인터넷 필요 없음^)
echo   창을 닫지 마십시오. 끝나면 화면이 저절로 열립니다.
echo ============================================================
echo.
call "%~dp0setup.bat" /auto
if errorlevel 1 (
  echo.
  echo   설치에 실패했습니다. 위의 메시지를 그대로 알려 주십시오.
  pause
  exit /b 1
)

:run
echo.
echo   녹조누리를 띄웁니다 - 브라우저가 열립니다.
echo   끄실 때는 이 창을 닫으십시오.
echo.
call "%~dp0run.bat" %*
