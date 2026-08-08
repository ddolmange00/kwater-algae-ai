@echo off
cd /d "%~dp0"
chcp 65001 >nul
title CHECK files
set /p DATEDIR=Date folder path : 
echo.
for %%B in (Blue Green Red Rededge Nir) do (
  if exist "%DATEDIR%\%%B" (
    dir /b "%DATEDIR%\%%B\*.tif" 2>nul | find /c ".tif" > "%TEMP%\c.txt"
    set /p N=<"%TEMP%\c.txt"
    call echo   %%B : %%N%% files
  ) else (
    echo   %%B : [MISSING]
  )
)
if exist "%DATEDIR%\Analysis\All.tif" (echo   Analysis\All.tif : OK) else (echo   Analysis\All.tif : [MISSING])
echo.
pause
