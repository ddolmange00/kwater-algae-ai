# -*- coding: utf-8 -*-
"""v5 굽기 — v1 반사율 위에서 v3 매핑을 돌린다.

    python v5/build.py 20230831
    python v5/build.py 20230831 --res 0.5

합성·자세·수면평면·겹침은 **v3 코드 그대로**다. 여기서 바꾸는 것은 프레임 소스 하나뿐이라
`v3/build.py 20230831 --frames v1 --out v5/out` 과 완전히 같은 일을 한다 — 이름만 짧다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import v5.frames  # noqa: F401,E402  — 임포트하는 것만으로 "v1" 소스가 등록된다
from v3.compose import run                              # noqa: E402
from v3.compose.blend import DEFAULT_RULE, RULES        # noqa: E402
from v5.paths import OUT_DIR, SFM_DIR, use_stdout_utf8  # noqa: E402


def main():
    ap = argparse.ArgumentParser(
        description="v1 반사율 + v3 매핑으로 정사영상을 굽는다",
        epilog="v3(map-tool 반사율)와 나란히 보려면 v5/serve.py 를 쓴다.")
    ap.add_argument("date", help="촬영일 YYYYMMDD")
    ap.add_argument("--res", type=float, default=1.0, help="격자 (m, 기본 1.0)")
    ap.add_argument("--water-z", type=float, default=None,
                    help="수면 평면 z. 생략하면 물화소 NCC 로 찾는다")
    ap.add_argument("--sfm-dir", default=SFM_DIR, help="자세 위치 <dir>/<날짜>/poses.npz")
    ap.add_argument("--blend", default=DEFAULT_RULE, choices=RULES,
                    help=f"겹치는 값을 합치는 규칙 (기본 {DEFAULT_RULE})")
    ap.add_argument("--out", default=OUT_DIR, help="산출 위치 <dir>/<날짜>/")
    a = ap.parse_args()

    use_stdout_utf8()
    os.makedirs(a.out, exist_ok=True)
    run(a.date, res=a.res, water_z=a.water_z, out_dir=a.out,
        frames_source="v1", sfm_dir=a.sfm_dir, blend_rule=a.blend)


if __name__ == "__main__":
    main()
