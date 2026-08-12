# -*- coding: utf-8 -*-
r"""팀원 전달용 압축파일 만들기 — 도구만 (원본은 팀원이 이미 갖고 있는 경우).

    python v1/tools/make_handoff.py                 # ./녹조라벨링_도구.zip
    python v1/tools/make_handoff.py --out D:\보낼것.zip

담기는 것 (약 150KB) — ※ 아래는 zip 내부 구조라 v1/ 접두가 없다:
    라벨링_시작.bat   더블클릭 실행 — Python·패키지 확인/설치 후 웹앱 실행
    읽어보세요.txt    팀원용 안내 (전처리 → 라벨링 → 결과 보내기)
    tools/            webapp.py · preprocess.py · make_algae_labels.py · web/

팀원은 원본 촬영일 폴더만 있으면 앱 첫 화면에서 전처리까지 직접 돌린다.
"""
import argparse
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))      # 리포 루트 (v1/tools → v1 → 리포)
PKG = "녹조라벨링_도구"

TOOL_FILES = ["webapp.py", "preprocess.py", "make_algae_labels.py"]
WEB_FILES = ["index.html", "app.js", "gl.js", "style.css"]

# ── 실행용 배치파일 ──────────────────────────────────────────────
# 한국어 Windows 콘솔(cp949)에서 글자가 깨지지 않도록 cp949 로 저장한다.
BAT = r"""@echo off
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
"""

# ── 팀원용 안내문 ────────────────────────────────────────────────
README = """녹조 라벨링 도구 — 사용 방법
================================================

[ 준비물 ]
  - 이 폴더 (압축을 풀어둔 것)
  - 원본 사진 폴더 : 안에 20220812 처럼 '날짜 폴더'들이 들어있는 폴더

  ※ 이 폴더를 원본 폴더와 같은 위치에 두면 자동으로 찾습니다.
     못 찾으면 실행할 때 폴더를 끌어다 놓으라고 물어봅니다.


[ 실행 ]
  1. '라벨링_시작.bat' 을 더블클릭합니다.
     - 처음 한 번은 필요한 프로그램을 자동으로 설치합니다 (몇 분 걸림).
     - Python 이 없다면 설치 방법을 안내해 줍니다.
  2. 검은 창이 뜨고, 잠시 뒤 브라우저에 라벨링 화면이 열립니다.

  ※ 라벨링하는 동안 검은 창은 끄지 마세요. 끄면 저장이 안 됩니다.


[ 처음 한 번 : 전처리 ]
  첫 화면 아래쪽 '원본 촬영일' 목록에서 본인이 맡은 날짜를 찾아
  [전처리 시작] 을 누릅니다.

  - 진행률이 표시됩니다. 촬영일 하나에 보통 1~3분 걸립니다.
  - 끝나면 위쪽 '라벨링 가능' 으로 올라옵니다. 그 카드를 누르면 시작.
  - 창을 닫았다 다시 켜도 이미 전처리한 날짜는 그대로 남아 있습니다.


[ 라벨링 화면 ]
  화면이 좌우로 나뉩니다.
    왼쪽  = 원본 사진 (참고용, 편집되지 않음)
    오른쪽 = 사진 위에 라벨. 여기서 칠합니다.

  색의 뜻
    초록  = 녹조 있음
    파랑  = 녹조 없음
    흰색  = 학습에서 제외 (애매한 경계)

  '원본 보기' 버튼을 누르면 라벨을 잠깐 끄고 원본만 볼 수 있습니다.


[ 칠하는 순서 (권장) ]
  1) X 키(학습 제외) 로 땅과 물의 경계를 두껍게 칠합니다.
  2) K 키(페인트통) 로 육지 안쪽을 '녹조 없음' 으로 한 번에 채웁니다.
  3) 오른쪽 '녹조 임계값' 슬라이더를 좌우로 움직여
     초록이 실제 녹조에만 남도록 맞춥니다.
  4) 자동이 놓친 녹조는 A 키(녹조 있음) 로 덧칠합니다.


[ 자주 쓰는 키 ]
    A / N / X      녹조 있음 / 녹조 없음 / 학습 제외
    B / K / L      붓 / 페인트통 / 올가미
    [  ]           붓 크기 줄이기 / 키우기
    화살표 ← →     이전 / 다음 사진 (자동 저장됨)
    Ctrl + Z       되돌리기
    Ctrl + S       저장
    \\ (꾹 누름)    잠깐 원본만 보기
    F              전체 보기
    ?              도움말


[ 결과 보내주기 ]
  라벨링이 끝나면, 이 폴더 안의 'dataset' 폴더에서
  이름이 '_label.npy' 와 '_edit.npy' 로 끝나는 파일만 압축해서
  보내주시면 됩니다.

  ※ 용량이 큰 '_x.npy' '_draft.npy' '_valid.npy' 는 보내지 않아도 됩니다.


[ 문제가 생기면 ]
  검은 창에 빨간 글씨나 영어 메시지가 나오면
  그 화면을 캡처해서 그대로 보내주세요.
"""


def build(out_zip):
    missing = [p for p in
               [os.path.join(HERE, f) for f in TOOL_FILES] +
               [os.path.join(HERE, "web", f) for f in WEB_FILES]
               if not os.path.exists(p)]
    if missing:
        raise SystemExit("!! 빠진 파일:\n  " + "\n  ".join(missing))

    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for f in TOOL_FILES:
            z.write(os.path.join(HERE, f), f"{PKG}/tools/{f}")
        for f in WEB_FILES:
            z.write(os.path.join(HERE, "web", f), f"{PKG}/tools/web/{f}")
        z.writestr(f"{PKG}/라벨링_시작.bat", BAT.replace("\n", "\r\n").encode("cp949"))
        z.writestr(f"{PKG}/읽어보세요.txt", README.replace("\n", "\r\n").encode("utf-8-sig"))

    n = len(TOOL_FILES) + len(WEB_FILES) + 2
    print(f"[완료] {out_zip}")
    print(f"  파일 {n}개 · {os.path.getsize(out_zip)/1024:.0f}KB")
    print(f"  압축을 풀면 '{PKG}' 폴더가 나오고, 안의 '라벨링_시작.bat' 을 더블클릭하면 된다.")


def main():
    ap = argparse.ArgumentParser(description="팀원 전달용 도구 압축파일 만들기")
    ap.add_argument("--out", default=os.path.join(ROOT, f"{PKG}.zip"))
    build(ap.parse_args().out)


if __name__ == "__main__":
    main()
