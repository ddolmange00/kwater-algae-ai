@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 밴드 비교 — raw 5밴드 유사도  (이 창을 닫으면 서버가 꺼집니다)

REM ─────────────────────────────────────────────────────────────
REM  밴드 비교 — 로컬 서버가 뜨고 브라우저가 자동으로 열립니다.
REM    스컴·육지처럼 헷갈리는 두 지점을 클릭하면 raw 5밴드
REM    [Blue·Green·Red·RedEdge·NIR] 스펙트럼과 유사도가 나옵니다.
REM    밴드비교.bat                  기본 (포트 8830)
REM    밴드비교.bat --port 8840      포트를 바꿀 때
REM  재료는 라벨링 앱의 전처리가 만든 dataset*\<날짜>\IMG_*_x.npy 입니다.
REM ─────────────────────────────────────────────────────────────

echo.
echo  ============================================================
echo    밴드 비교 — raw 5밴드 스펙트럼
echo  ============================================================
echo   스컴^·육지처럼 헷갈리는 두 지점을 클릭하면
echo   [Blue^·Green^·Red^·RedEdge^·NIR] 스펙트럼과 유사도가 나옵니다.
echo   
echo     재료는 라벨링 앱의 전처리가 만든 dataset*\^<날짜^>\IMG_*_x.npy 입니다.
echo.

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" tools\band_compare.py %*

echo.
echo 서버가 꺼졌습니다.
pause
