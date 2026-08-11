@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   녹조 심각구역 지도
echo ================================================
echo.

where docker >nul 2>nul
if errorlevel 1 (
  echo  [알림] Docker 가 없습니다.
  echo         새 사진의 카메라 자세를 풀 수 없어 처리가 자세 단계에서 멈춥니다.
  echo         이미 처리된 촬영일을 보는 것은 됩니다.
  echo.
)

echo  사진 폴더는 화면의 [폴더 추가] 로 등록하십시오.
echo  창을 닫으면 서버가 꺼집니다.
echo.
uv run python apps\algae_map\run.py
pause
