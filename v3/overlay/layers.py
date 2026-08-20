# -*- coding: utf-8 -*-
"""무엇을 지도에 얹나 — 레이어 레지스트리.

파일이 있으면 화면에 뜨고, 없으면 조용히 빠진다. 그리는 법은 `render.py` 가 정한다.

겹침 규칙이 다른 두 합성을 나란히 둔다 — **같은 자세, 같은 프레임, 합치는 법만 다르다.**
"""
from __future__ import annotations

import os

from ..paths import OUT_DIR, SFM_DIR, dates_in

# 출처 — 이름 → 폴더. 변형을 비교하려면 여기에 한 줄 더한다.
#   예)  build.py 20230831 --frames v2 --out v3/out_v2
#        SOURCES["v2"] = os.path.join(paths.HERE, "out_v2")
#        LAYERS += composite("v2", "v2 전처리", "…설명…")
# ★ 2026-08-13 — **map-tool 반사율(v3/out)은 더 쓰지 않는다.** 2022 카메라
#   (DA03-2002389-MS) 밴드계수가 `calib/bands.json` 에 미확정이라 무시돼 그 해 색이
#   깨졌고(Blue 가 벤더 참값의 69%), 판정도 서비스도 전부 v1 반사율로 통일했다.
#   그래서 합성 레이어는 **v5/out(v1 반사율 + 이 합성 코드)** 을 읽는다.
#   합성 규칙·파일 이름은 같으므로 폴더만 바뀐 것이다.
V5_OUT = os.path.join(os.path.dirname(os.path.dirname(OUT_DIR)), "v5", "out")

SOURCES = {
    "maptool": V5_OUT,      # v5/out — v1 반사율 위에서 이 합성 코드로 구운 것
    "v1": SFM_DIR,          # v1/tools/sfm.py 산출
}

MAPTOOL_RULE = ("합성 — 물은 w 가중평균 · 육지는 w 최대 최선뷰 (w = 페더12% × cos⁴) · "
                "반사율은 v1")
V1_RULE = "v1 자체 모자이크 — 화소별 중앙값 (소수 프레임의 태양반사를 지우는 규칙)"


def composite(src, name, rule, prefix=None):
    """`compose/` 가 구운 한 벌 → 레이어 4장 (RGB · NDCI · Chl-a · 겹침 장수).

    산출 파일 이름이 고정이라(`map_rgb.tif` · `score.tif` · `chla.tif`) 변형마다
    이 한 줄이면 된다. **판정이 늘면 여기 한 줄**이다 — 파일이 없으면 조용히 빠진다.
    """
    p = prefix or src
    return [
        {"id": f"{p}_rgb", "src": src, "file": "map_rgb.tif", "kind": "rgba",
         "label": f"드론 RGB · {name}", "opacity": 1.0, "note": rule},
        {"id": f"{p}_ndci", "src": src, "file": "score.tif", "kind": "score",
         "label": f"NDCI · {name}", "ramp": "algae", "opacity": 0.75,
         "note": f"NDCI · {rule} · 물 화소 2~98% 분위수로 색범위"},
        {"id": f"{p}_chla", "src": src, "file": "chla.tif", "kind": "score",
         "label": f"Chl-a 기존식 · {name}", "ramp": "chla", "opacity": 0.75,
         "note": f"K-water 회남 13항 로그회귀(µg/L) · NDCI 와 독립 · {rule} · "
                 "물 화소 2~98% 분위수로 색범위 — **절대값은 못 믿는다**"},
        {"id": f"{p}_count", "src": src, "file": "score.tif", "kind": "count",
         "label": f"겹침 장수 · {name}", "opacity": 0.8,
         "note": "화소마다 몇 장이 겹쳤나 — 겹침이 어디에 몰렸는지"},
    ]


LAYERS = composite("maptool", "v1 반사율", MAPTOOL_RULE, prefix="mt") + [
    # ── v1 자체 모자이크 — 파일 이름이 달라 따로 적는다 ──────────────
    {"id": "v1_rgb", "src": "v1", "file": "rgb_sfm.tif", "kind": "rgb",
     "label": "드론 RGB · v1", "opacity": 1.0, "note": V1_RULE},
    {"id": "v1_ndci", "src": "v1", "file": "ndci_sfm.tif", "kind": "scalar",
     "label": "NDCI · v1", "ramp": "algae", "opacity": 0.75,
     "note": "NDCI · " + V1_RULE},
    {"id": "v1_classes", "src": "v1", "file": "map_ndci_classes_rgb.tif", "kind": "keyed",
     "label": "NDCI 등급 · v1", "opacity": 0.8,
     "note": "이미 색을 입혀 둔 등급도 — 회색조(배경)는 빼고 얹는다"},
]

BY_ID = {ly["id"]: ly for ly in LAYERS}


def path_of(date, ly):
    return os.path.join(SOURCES[ly["src"]], date, ly["file"])


def get(lid):
    return BY_ID.get(lid)


def for_date(date):
    """그 촬영일에 실제로 있는 레이어 (+ 파일 크기)."""
    out = []
    for ly in LAYERS:
        p = path_of(date, ly)
        if os.path.exists(p):
            out.append(dict(ly, size=os.path.getsize(p)))
    return out


def dates():
    """어느 출처든 레이어가 하나라도 있는 촬영일 (최신 먼저)."""
    seen = set()
    for base in SOURCES.values():
        seen.update(dates_in(base))
    return sorted((d for d in seen if for_date(d)), reverse=True)
