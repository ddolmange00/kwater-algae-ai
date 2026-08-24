@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   녹조 대응 - 놓친 스컴 후처리 (AI 판정에 심는다)
echo ================================================
echo.
echo  가장 짙은 흰 스컴은 NIR 이 튀어 물마스크가 육지로 밀어냅니다 -
echo  지수도 AI 도 체계적으로 놓칩니다. 그 흰 구멍만 되찾아 채웁니다.
echo  기존 히트맵은 건드리지 않습니다 (되돌리기: 아래 --restore).
echo.
echo  전제: 그 촬영일이 구워져 있고 AI 판정까지 나와 있어야 합니다.
echo        python v8\build.py ^<날짜^>  ·  python v8\detect\infer.py ^<날짜^>
echo.

set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python.exe

if "%~1"=="" (
  "%PY%" v8\scum\apply.py --all
) else (
  "%PY%" v8\scum\apply.py %*
)

echo.
echo  되돌리려면:  녹조스컴.bat --all --restore
echo  화면에서 보려면:  녹조대응AI.bat
echo.
pause
