# -*- coding: utf-8 -*-
"""① 굽기 — raw 5밴드 → 좌표 붙은 정사영상 한 벌.

    python greenalgae/build.py 20230831
    python greenalgae/build.py 20230831 --res 0.5

    greenalgae/out/<날짜>/  score.tif   규칙식 (NDWI 로 물 · NDCI 로 녹조)
                    chla.tif    K-water 회남 13항 로그회귀 (참고 · v1 반사율에서는 죽는다)
                    map_rgb.tif 원본 RGB — 판정과 **같은 규칙으로 합친 것**
                    meta.json   무엇으로 구웠나 (frames_source · sfm_dir · blend_rule)

자세는 먼저 풀려 있어야 한다:  python greenalgae/pose/sfm.py <날짜>

반사율은 기본이 **v1**(프레임 XMP 의 BandSensitivity)이다. map-tool 계수는 2022 카메라가
미확정이라 두 해가 다른 눈금을 쓰게 되고, 임계값 −0.03 과 1차 학습모델이 안 통한다 —
근거는 `docs/REFLECT.md`. 다른 반사율로 구워 비교하려면 굽기 폴더를 따로 준다:

    python greenalgae/build.py 20230831 --frames maptool --out greenalgae/out_mt
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import greenalgae.reflect.adapter  # noqa: F401,E402  — 임포트하는 것만으로 "v1" 소스가 등록된다
from greenalgae.compose import run                              # noqa: E402
from greenalgae.compose.blend import DEFAULT_RULE, RULES        # noqa: E402
from greenalgae.compose.source import sources                   # noqa: E402
from greenalgae.paths import OUT_DIR, SFM_DIR  # noqa: E402

from greenalgae.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()



def main():
    ap = argparse.ArgumentParser(
        description="raw 5밴드 → 좌표 붙은 정사영상 (반사율 · 자세 · 수면평면 · 겹침)",
        epilog="구운 뒤:  python greenalgae/index.py  →  python web/serve.py")
    ap.add_argument("date", help="촬영일 YYYYMMDD")
    ap.add_argument("--res", type=float, default=1.0, help="격자 (m, 기본 1.0)")
    ap.add_argument("--water-z", type=float, default=None,
                    help="수면 평면 z. 생략하면 물화소 NCC 로 찾는다")
    ap.add_argument("--sfm-dir", default=SFM_DIR, help="자세 위치 <dir>/<날짜>/poses.npz")
    ap.add_argument("--frames", default="v1", choices=sorted(sources()),
                    help="반사율 (기본 v1 — docs/REFLECT.md)")
    ap.add_argument("--blend", default=DEFAULT_RULE, choices=RULES,
                    help=f"겹치는 값을 합치는 규칙 (기본 {DEFAULT_RULE})")
    ap.add_argument("--out", default=OUT_DIR, help="산출 위치 <dir>/<날짜>/")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    run(a.date, res=a.res, water_z=a.water_z, out_dir=a.out,
        frames_source=a.frames, sfm_dir=a.sfm_dir, blend_rule=a.blend)


if __name__ == "__main__":
    main()
