"""분석 스크립트 공용 경로.

맥에서 쓰던 절대경로(`/Users/ljm/...`) 하드코딩을 대체한다.
이 파일 위치를 기준으로 프로젝트 루트를 스스로 찾으므로,
저장소를 어디에 두든(윈도우/맥/서버) 그대로 동작한다.
"""

import os

# src/analysis/_paths.py  →  세 단계 위가 프로젝트 루트
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DERIVED = os.path.join(ROOT, "data", "03_derived")  # 파생 산출물(재생성 가능)
RAW = os.path.join(ROOT, "data", "01_raw")          # 원본 영상·프레임
ASSETS = os.path.join(ROOT, "자료")                  # 실측 csv·인벤토리 등 소용량 자료
