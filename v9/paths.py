# -*- coding: utf-8 -*-
"""v9 경로 — **v8 것을 그대로 쓰고 두 가지만 바꾼다** (화면 폴더 · 포트).

경로 상수를 두 벌 두면 언젠가 갈린다. v7 이 그 실수를 정리한 기록이 `v8/paths.py`
머리말에 있고, v9 는 그 교훈을 그대로 따른다 — 여기서 새로 정하는 것은
`APP_DIR`(v9 화면이 어디 있나) 와 `PORT`(어느 포트에 뜨나) 뿐이다.
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

if ROOT not in sys.path:                      # `python v9/serve.py` 로 직접 실행할 때
    sys.path.insert(0, ROOT)

# v8 의 경로·손잡이를 통째로 가져온다 (재수출 — 부르는 쪽이 v8 을 몰라도 되게)
from v8.paths import (                        # noqa: E402,F401
    ALERT_DIR, CONFIG_DIR, DATA, INDEX_DIR, KST, OPS_DIR, OUT_DIR, PRIMARY,
    REGION, REGION_CENTER, REGION_NAME, REGION_ZOOM,
    ROOT as V8_ROOT, SRC, UTM, WGS84,
    alert_json, ensure, index_json, index_png, indexed_dates, is_date,
)
from v8.console import use_stdout_utf8        # noqa: E402,F401


# ── v9 가 새로 정하는 것 ─────────────────────────────────────────────
APP_DIR = os.path.join(HERE, "app")
"""녹조누리 화면. 이 프로젝트의 **유일한 대응 화면**이다
(옛 `v8/service/app` 은 archive/v8-service-screen/ 으로 물러났다)."""

DEMO_DIR = os.path.join(HERE, "demo", "data")
"""색인이 하나도 없을 때 보여 줄 자료. 화면이 비어 있으면 만든 사람도 못 고친다.

전부 `"demo": true` 가 박혀 있고 화면에 **표본** 배지로 그려진다 — 지어낸 값이
진짜처럼 보이지 않게 하기 위해서다(`v8/service/ops/seed.py` 와 같은 태도).
"""

_DEFAULT_PORT = {"ai": "8014", "ndci": "8015"}   # 2026-08-26 AI 가 기본 · 규칙식은 legacy
PORT = int(os.environ.get("ALGAE_NURI_PORT", _DEFAULT_PORT.get(PRIMARY, "8014")))
"""옛 화면이 8012·8013 을 쓰던 자리를 피해 잡았다. 그 화면은 2026-08-25 에
archive/v8-service-screen/ 으로 물러났고, 포트는 그대로 둔다 — 되살렸을 때 안 부딪힌다."""

TITLE = "녹조누리"                       # 지역 이름은 붙이지 않는다 — 지역은 프로필이 정한다
SUBTITLE = "드론 다중분광 녹조 대응 시스템"
REGION_LABEL = REGION_NAME                 # 활성 지역 (config/regions.json)


def demo_index_json(date):
    return os.path.join(DEMO_DIR, date + ".json")


def demo_dates():
    if not os.path.isdir(DEMO_DIR):
        return []
    return sorted((f[:-5] for f in os.listdir(DEMO_DIR)
                   if f.endswith(".json") and is_date(f[:-5])), reverse=True)
