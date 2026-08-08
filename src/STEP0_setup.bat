@echo off
cd /d "%~dp0"
chcp 65001 >nul
title STEP 0 - Setup
set PY=
py -3 --version >nul 2>&1
if %errorlevel%==0 set PY=py -3
if not defined PY set PY=python
echo Installing dependencies...
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt
echo.
%PY% -c "import numpy,rasterio,tifffile,cv2;print('OK  numpy',numpy.__version__,'rasterio',rasterio.__version__,'cv2',cv2.__version__)"
echo.
pause
