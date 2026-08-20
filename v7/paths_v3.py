# -*- coding: utf-8 -*-
"""경로와 좌표계 — 여기서만 정한다.

다른 모듈이 `os.path.join(ROOT, ...)` 를 각자 짜면 폴더를 옮길 때 전부 찾아 고쳐야 한다.
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# 입력
RAW_ROOT = os.environ.get(
    "ALGAE_RAW", os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022"))
SFM_DIR = os.path.join(ROOT, "sfm")                 # v1/tools/sfm.py 산출 (자세 + 자체 모자이크)

LABEL_DIR = os.path.join(ROOT, "data", "labels_reviewed")   # HF 에서 받은 사람 판단 (edit·valid·label)

# 출력
OUT_DIR = os.path.join(HERE, "out")                 # compose/ 산출
WEB_DIR = os.path.join(HERE, "web")
DATASET_DIR = os.path.join(ROOT, "data", "dataset_v3")      # learn/build.py 산출 (x·valid·label)

# 재검수 완료 촬영일 — 학습은 이것만 쓴다 (`_label_provenance.json` 의 reviewed 그룹).
# 2,673 캡처. val·test 는 넷 다 이 안에 있어 그룹을 바꿔도 고정이다.
REVIEWED_DATES = ("20220831", "20220916", "20220920", "20221005", "20221017", "20221019",
                  "20230904", "20230907", "20230910", "20230914", "20230919", "20230922")
VAL_DATES = ("20220920", "20230910")
TEST_DATES = ("20220831", "20230919")

UTM = "EPSG:32652"                                  # 합성 격자의 좌표계
WGS84 = "EPSG:4326"                                 # 지도에 얹을 때의 좌표계

PORT = int(os.environ.get("ALGAE_VIEW_PORT", "8011"))


def date_dir(base, date):
    return os.path.join(base, date)


def is_date(x):
    return len(x) == 8 and x.isdigit()


def dates_in(base):
    """`<base>/YYYYMMDD/` 목록 (최신 먼저)."""
    if not os.path.isdir(base):
        return []
    return sorted((x for x in os.listdir(base)
                   if is_date(x) and os.path.isdir(os.path.join(base, x))), reverse=True)


def use_stdout_utf8():
    """cp949 콘솔에서 한글·기호 출력에 죽지 않게."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
