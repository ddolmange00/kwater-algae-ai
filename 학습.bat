@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 녹조 학습 — 웹앱  (이 창을 닫으면 서버가 꺼집니다)

REM ─────────────────────────────────────────────────────────────
REM  학습 (웹) — 칠한 라벨로 이 PC 의 GPU 에서 모델을 다시 만듭니다.
REM    학습.bat                                기본
REM    학습.bat --root .\data\dataset_v3       폴더를 지정할 때
REM
REM  라벨링.bat 으로 칠하고 → 여기서 「학습 시작」 → 끝나면 「판정에 적용」.
REM  적용은 runs\active.txt 한 줄입니다 — 다음 녹조대응.bat 부터 그 모델이 판정합니다.
REM
REM  학습은 이 컴퓨터 안에서만 돕니다. 연구실 서버도, 자료 전송도 필요 없습니다.
REM ─────────────────────────────────────────────────────────────

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

"%PY%" v8\learn\trainapp.py %*

echo.
echo 서버가 꺼졌습니다.  (학습이 돌고 있었다면 같이 멈춥니다)
pause
