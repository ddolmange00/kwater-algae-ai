# -*- coding: utf-8 -*-
"""검증 — 겹침 규칙이 다른 두 합성을 대조한다.

    python v3/compare.py 20230831

v5 굽기(물 가중평균 / 육지 최선뷰)  vs  v1 자체 모자이크(화소별 중앙값).
    — 반사율은 양쪽 다 v1 이다. 다른 것은 **합치는 법** 하나뿐이다.

✅ 이제 **겹침 규칙만**의 차이다 (2026-08-13)
    예전에는 이쪽이 map-tool 반사율이라 반사율 교정 차이가 섞여 있었다. v3 굽기가
    물러나고 양쪽 다 v1 반사율(v5 굽기 · v1 자체 모자이크)이 되면서 그 교란이 사라졌다.
    남은 차이는 합치는 법 하나다 — w 가중평균 대 화소별 중앙값.

브랜치 문서(Docker제거_계획.md §6 기준 4)가 "최종 산출물이 안 바뀌어야 한다"며
심각구역 IoU ≥ 0.9 를 요구하므로 그 지표를 같이 낸다.
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v7.paths import HERE, SFM_DIR   # noqa: E402

from v7.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()


# v3(map-tool 반사율) 굽기는 물러났다 — 두 쪽 다 **v1 반사율**이라
# 이제 이 숫자가 정말 "겹침 규칙만"의 차이다 (아래 ⚠ 가 풀렸다).
OUT_DIR = os.path.join(os.path.dirname(HERE), "v5", "out")


def _on_grid(path, band, ref):
    """ref(rasterio dataset) 격자에 맞춰 읽는다."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    with rasterio.open(path) as s:
        with WarpedVRT(s, crs=ref.crs, transform=ref.transform,
                       width=ref.width, height=ref.height,
                       resampling=Resampling.bilinear) as v:
            return v.read(band).astype(np.float32)


def compare(date, log=print):
    import rasterio

    mt = os.path.join(OUT_DIR, date, "score.tif")
    v1 = os.path.join(SFM_DIR, date, "ndci_sfm.tif")
    for p in (mt, v1):
        if not os.path.exists(p):
            raise SystemExit(f"없다: {p}")

    with rasterio.open(mt) as ref:
        a, cnt, water, alpha = ref.read(1), ref.read(3), ref.read(4) > 0.5, ref.read(5) > 0
        b = _on_grid(v1, 1, ref)

    ma, mb = np.isfinite(a) & alpha, np.isfinite(b)
    both = ma & mb
    log(f"[{date}]  격자 {a.shape[1]}x{a.shape[0]} @ v5(w가중평균) 기준")
    log(f"  피복       map-tool {100*ma.mean():5.1f}%   v1 {100*mb.mean():5.1f}%   "
        f"공통 {100*both.mean():5.1f}%")
    if not both.any():
        raise SystemExit("겹치는 유효 화소가 없다 — 좌표가 어긋났는지 확인할 것")

    w = both & water
    log(f"  겹침 장수  중앙 {np.median(cnt[ma]):.0f}장 · p90 {np.percentile(cnt[ma],90):.0f}장")

    for nm, m in (("공통 전체", both), ("물만", w)):
        if m.sum() < 100:
            continue
        x, y = a[m], b[m]
        log(f"\n  ── {nm} (n={m.sum():,}) ──")
        log(f"    map-tool  중앙 {np.median(x):+.4f}  p10 {np.percentile(x,10):+.4f}  "
            f"p90 {np.percentile(x,90):+.4f}")
        log(f"    v1        중앙 {np.median(y):+.4f}  p10 {np.percentile(y,10):+.4f}  "
            f"p90 {np.percentile(y,90):+.4f}")
        log(f"    차이      중앙 {np.median(x-y):+.4f}  상관 {np.corrcoef(x, y)[0,1]:.4f}")

    # 심각구역 — 상위 N% 가 같은 곳을 가리키나 (각자 분위수라 눈금 차이에 안 흔들린다)
    if w.sum() > 1000:
        log("\n  ── 심각구역 (물 화소 상위 N%) ──")
        for q in (10, 20, 30):
            sa = (a >= np.percentile(a[w], 100 - q)) & w
            sb = (b >= np.percentile(b[w], 100 - q)) & w
            log(f"    상위 {q:2d}%   IoU {(sa & sb).sum()/(sa | sb).sum():.3f}")


def main():
    ap = argparse.ArgumentParser(description="겹침 규칙 대조")
    ap.add_argument("date", nargs="?", default="20230831")
    a = ap.parse_args()
    compare(a.date)


if __name__ == "__main__":
    main()
