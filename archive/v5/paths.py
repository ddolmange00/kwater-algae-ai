# -*- coding: utf-8 -*-
"""v5 경로 — v3 것을 그대로 쓰고 산출 위치만 따로 둔다.

경로 상수를 두 벌 두면 언젠가 갈린다. raw · 자세 · 좌표계는 v3 가 정한 것을 재수출한다.
"""
from __future__ import annotations

import os

from v3.paths import (PORT, RAW_ROOT, SFM_DIR, UTM, WGS84,  # noqa: F401
                      dates_in, date_dir, is_date, use_stdout_utf8)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

OUT_DIR = os.path.join(HERE, "out")        # v5 가 굽는 곳 — 판정·그림이 전부 여기서 나온다
CACHE_DIR = os.path.join(HERE, "cache")    # 밴드정합 워프 (촬영일당 한 번만 푼다)
