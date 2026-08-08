@echo off
cd /d "%~dp0"
chcp 65001 >nul
title STEP 4 - Apply model to raw
set PY=
py -3 --version >nul 2>&1
if %errorlevel%==0 set PY=py -3
if not defined PY set PY=python
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
echo.
echo ============================================================
echo   STEP 4 - Apply model to raw
echo ============================================================
echo.
set /p DATEDIR=Date folder path : 
if not exist "%DATEDIR%" goto BAD
set OUT=%~dp0RESULT
if not exist "%OUT%" mkdir "%OUT%"
set LOG=%OUT%\STEP4_apply.txt
echo.
echo Running...
echo.
%PY% -m kwater_refl apply --date "%DATEDIR%" --out "%OUT%" > "%LOG%" 2>&1
type "%LOG%"
echo.
echo ============================================================
echo   DONE.  Report : %LOG%
echo ============================================================
start notepad "%LOG%"
pause
exit /b 0
:BAD
echo [ERROR] Folder not found: %DATEDIR%
pause
exit /b 1
