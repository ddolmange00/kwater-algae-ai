# -*- coding: utf-8 -*-
"""경로 — v4 는 **v5 가 구운 파일만** 읽는다.

굽는 쪽(v5)과 서비스(v4)는 **파일로만 만난다.** v4 는 v3 코드를 임포트하되
`raster`(GeoTIFF 입출력)·`render.png_bytes`(PNG 인코딩)처럼 이미 한 곳에만 있는 것만
가져다 쓴다 — 같은 지식을 두 벌 두지 않기 위해서다.

    v5/out/<날짜>/score.tif ──index──▶ v4/data/index/<날짜>.json + _grade.png
                             ──alert──▶ v4/data/alerts/<날짜>.json
    현장 상태(인력·장비·티켓)          v4/data/ops/*.json
    현장 자료(감시지점 등)             v4/data/config/*.json
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

if ROOT not in sys.path:                      # v3 를 임포트하기 위해
    sys.path.insert(0, ROOT)

from v3.paths import RAW_ROOT, dates_in, is_date, use_stdout_utf8  # noqa: E402,F401

# ── 어느 굽기를 읽나 — **v5 하나다** ────────────────────────────────
# v5 = v1 반사율 위에서 v3 매핑 코드를 돌린 것. 판정도 그림도 여기서 온다.
#
# map-tool 반사율 굽기(v3/out)는 2026-08-13 에 물러났다 — 2022 카메라
# (DA03-2002389-MS) 밴드계수가 `calib/bands.json` 에 **미확정**이라 무시돼 그 해 색이
# 깨졌고(Blue 가 벤더 All.tif 참값의 69% · 도로가 노랗게), 임계값 −0.03 과 1차 학습모델이
# 그대로 통하는 쪽도 v1 반사율이다. 굽기가 하나면 촬영일마다 어느 쪽이 맞는지 따질 일이
# 없다. 다시 보고 싶으면 `python v3/build.py <날짜>` 로 언제든 구울 수 있다.
V5_OUT = os.path.join(ROOT, "v5", "out")
OUTS = {"v5": V5_OUT}

SRC = os.environ.get("ALGAE_SRC", "v5")
SRC_OUT = OUTS.get(SRC, V5_OUT)

# 원본 RGB 도 **같은 굽기**에서 가져온다. 판정과 그림의 출처가 갈리지 않는다.
# v1 반사율은 밴드 이득이 서로 안 맞지만(물 G/R 9.8배) 밴드마다 따로 늘이면 이득이
# 지워지고 탁수 띠·녹조 무늬가 명암으로 드러난다 (v4/index/raster.py:rgb_png).
RGB_SRC = os.environ.get("ALGAE_RGB_SRC", "v5")
RGB_OUT = OUTS.get(RGB_SRC, V5_OUT)

# 그 굽기의 **어느 판**을 그리나. 기본은 **평균**이다 — 판정과 같은 규칙으로 합친 그림이라
# 화면이 매끈하고, 태양반사도 이음매도 없다.
#   avg   map_rgb.tif       물은 겹침 평균 — 판정과 같은 규칙 (기본)
#   best  map_rgb_best.tif  물까지 최선 뷰 한 장 — 수면 무늬가 2.3배 살지만 태양반사·
#                           프레임 이음매가 남고 화소마다 촬영 시각이 다르다
#                           (경위·실측은 v3/compose/rgbbest.py)
# best 파일이 없으면 조용히 avg 로 내려간다.
RGB_VIEW = os.environ.get("ALGAE_RGB_VIEW", "avg")

# 산출·상태가 사는 곳. v6(주 판정을 AI 로 바꾼 판)은 같은 코드로 자기 폴더를 쓴다.
DATA = os.environ.get("ALGAE_OPS_DATA", os.path.join(HERE, "data"))
INDEX_DIR = os.path.join(DATA, "index")       # index/build.py 산출
ALERT_DIR = os.path.join(DATA, "alerts")      # alert/rules.py 산출
OPS_DIR = os.path.join(DATA, "ops")           # 인력·장비·티켓 (사람이 바꾼다)
CONFIG_DIR = os.path.join(DATA, "config")     # 감시지점 등 현장 자료
APP_DIR = os.path.join(HERE, "app")

PORT = int(os.environ.get("ALGAE_OPS_PORT", "8012"))   # v3 뷰어(8011)와 같이 띄울 수 있게

KST = "+09:00"


def ensure(*dirs):
    for d in dirs:
        os.makedirs(d, exist_ok=True)


def index_json(date):
    return os.path.join(INDEX_DIR, date + ".json")


def index_png(date, name):
    """화면에 얹을 PNG — `<날짜>_<이름>.png` (이름: rgb · ndci · ndci_s10 · chla …)."""
    return os.path.join(INDEX_DIR, "%s_%s.png" % (date, name))


def alert_json(date):
    return os.path.join(ALERT_DIR, date + ".json")


def indexed_dates():
    """index 가 만들어진 촬영일 (최신 먼저)."""
    if not os.path.isdir(INDEX_DIR):
        return []
    return sorted((f[:-5] for f in os.listdir(INDEX_DIR)
                   if f.endswith(".json") and is_date(f[:-5])), reverse=True)


def bakeable_dates():
    """굽기가 끝난 촬영일 — **주 판정 파일이 있는 것**.

    주 판정이 AI(v6)면 `ai.tif` 가 있어야 색인할 수 있다. score.tif 로 고정해 두면
    v6 가 아직 안 구운 날을 색인하려다 죽는다.
    """
    from v4 import methods
    f = methods.get(methods.PRIMARY)["file"]
    return [d for d in dates_in(SRC_OUT)
            if os.path.exists(os.path.join(SRC_OUT, d, f))]
