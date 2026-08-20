# -*- coding: utf-8 -*-
"""굽기 진입점 — map-tool 의 합성 방식으로 정사영상을 만든다 (Docker/ODM 없이).

    python v3/build.py 20230831
    python v3/build.py 20230831 --res 0.5 --water-z -21.5

단계와 근거는 `v3/compose/` 안에 파일별로 있다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v3.compose import run                    # noqa: E402
from v3.compose.blend import DEFAULT_RULE, RULES        # noqa: E402
from v3.compose.source import DEFAULT_SOURCE, sources   # noqa: E402
from v3.paths import OUT_DIR, SFM_DIR, use_stdout_utf8  # noqa: E402


def main():
    ap = argparse.ArgumentParser(
        description="map-tool 합성으로 굽는다",
        epilog="변형을 나란히 굽고 비교하려면 --out 을 달리한 뒤 "
               "overlay/layers.py 에 출처를 한 줄 더하고 compare.py 로 대조한다.")
    ap.add_argument("date", help="촬영일 YYYYMMDD")
    ap.add_argument("--res", type=float, default=1.0, help="격자 (m, 기본 1.0)")
    ap.add_argument("--water-z", type=float, default=None,
                    help="수면 평면 z. 생략하면 물화소 NCC 로 찾는다")
    ap.add_argument("--frames", default=DEFAULT_SOURCE, choices=sources(),
                    help=f"전처리 소스 (기본 {DEFAULT_SOURCE})")
    ap.add_argument("--sfm-dir", default=SFM_DIR,
                    help="자세 위치 <dir>/<날짜>/poses.npz — 정합 방식 비교용")
    ap.add_argument("--blend", default=DEFAULT_RULE, choices=RULES,
                    help=f"겹치는 값을 합치는 규칙 (기본 {DEFAULT_RULE})")
    ap.add_argument("--out", default=OUT_DIR, help="산출 위치 <dir>/<날짜>/")
    a = ap.parse_args()

    use_stdout_utf8()
    run(a.date, res=a.res, water_z=a.water_z, out_dir=a.out,
        frames_source=a.frames, sfm_dir=a.sfm_dir, blend_rule=a.blend)


if __name__ == "__main__":
    main()
