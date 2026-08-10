# -*- coding: utf-8 -*-
"""정사영상 품질 검사 — 학습에 넣기 전 촬영일을 거른다.

    python src/scripts/check_ortho.py            # 빠른 검사 (메타데이터만)
    python src/scripts/check_ortho.py --align    # 정합 IoU 까지 (느림, 촬영일당 ~20초)

왜 필요한가 (2026-08-10 실측)
----------------------------
20221015 는 **재구성률 98.98% 로 정상이었는데 위치가 75.9m 어긋났다.**
원인 = 일부 프레임이 엉뚱한 위치로 재구성돼 정사영상이 북쪽으로 7.2km 늘어남
(산출 9095x30984, 다른 날은 ~7500x6800).

**재구성률만으로는 이 실패를 못 잡는다.** 그래서 게이트를 3중으로 둔다:

| 게이트 | 잡는 것 | 비용 |
|---|---|---|
| ① 종횡비 | 재구성 왜곡 (늘어남) | 공짜 — 메타만 |
| ② 재구성률 | 매칭 실패 | 공짜 |
| ③ 정합 IoU | 절대 위치 어긋남 | 촬영일당 ~20초 |

학습에 어긋난 촬영일을 넣으면 **라벨이 통째로 어긋난다** — 모델이 아니라 데이터가 틀린다.
"""
import argparse
import glob
import json
import os

import numpy as np

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ODM = os.path.join(PROJ, "data", "03_derived", "ortho_odm")
RAW = os.path.join(PROJ, "data", "01_raw")

AR_MAX = 1.6        # 종횡비 상한 (정상 0.9~1.2 · 20221015 는 3.41)
REC_MIN = 0.90      # 재구성률 하한
IOU_MIN = 0.60      # 정합 IoU 하한 (정상 0.75~0.91 · 20221015 는 0.394)
RES = 2.0           # 정합 검사 격자 (m)
SPAN = 40           # 정합 탐색 ±m


def align_iou(date):
    """우리 ODM ↔ K-water 물마스크의 최대 IoU 와 그때의 이동량(m)."""
    import rasterio
    from rasterio.warp import reproject, Resampling, calculate_default_transform

    op = os.path.join(ODM, f"{date}_odm.tif")
    kp = os.path.join(RAW, date, "Analysis", "ndwi_b.tif")
    if not (os.path.exists(op) and os.path.exists(kp)):
        return None

    def grid(path, fn, bounds=None):
        with rasterio.open(path) as s:
            a = fn(s)
            t, w, h = calculate_default_transform(s.crs, "EPSG:32652", s.width, s.height,
                                                  *s.bounds, resolution=RES)
            if bounds:
                l, b, r, tp = bounds
                w = int(round((r - l) / RES)); h = int(round((tp - b) / RES))
                t = rasterio.transform.from_origin(l, tp, RES, RES)
            out = np.zeros((h, w), np.uint8)
            reproject(a.astype(np.uint8), out, src_transform=s.transform, src_crs=s.crs,
                      dst_transform=t, dst_crs="EPSG:32652", resampling=Resampling.nearest)
            return out

    with rasterio.open(kp) as s:
        t, w, h = calculate_default_transform(s.crs, "EPSG:32652", s.width, s.height,
                                              *s.bounds, resolution=RES)
        bb = (t.c, t.f - h * RES, t.c + w * RES, t.f)

    mk = grid(kp, lambda s: s.read(1) > 30000, bb)

    def water(s):
        # ODM 밴드순 = Red,Green,Blue,NIR,Rededge (+alpha) → Green=2, NIR=4
        g = s.read(2).astype(np.float32); n = s.read(4).astype(np.float32)
        den = g + n
        nd = np.where(np.abs(den) > 1e-9, (g - n) / np.where(den == 0, 1, den), -1.0)
        m = nd > 0
        if s.count >= 6:
            m &= s.read(s.count) > 0
        return m

    mo = grid(op, water, bb)
    if mk.sum() < 1000 or mo.sum() < 1000:
        return None
    k = int(SPAN / RES)
    best = (-1.0, 0, 0)
    for dy in range(-k, k + 1):
        for dx in range(-k, k + 1):
            b = np.roll(np.roll(mo, dy, 0), dx, 1)
            u = np.logical_or(mk, b).sum()
            iou = np.logical_and(mk, b).sum() / max(u, 1)
            if iou > best[0]:
                best = (iou, dy, dx)
    iou, dy, dx = best
    return iou, dx * RES, -dy * RES


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--align", action="store_true", help="정합 IoU 까지 검사 (느림)")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(ODM, "*_odm.json")))
    if not files:
        print(f"[없음] {ODM} 에 매니페스트가 없다. build_ortho.py 를 먼저 돌릴 것.")
        return

    hdr = f'{"촬영일":<10}{"크기":>14}{"종횡비":>7}{"재구성":>8}{"km²":>7}{"분":>6}'
    if a.align:
        hdr += f'{"정합IoU":>9}{"이동(m)":>12}'
    print(hdr + "   판정")
    print("-" * (len(hdr) + 24))

    bad = []
    for f in files:
        j = json.load(open(f, encoding="utf-8"))
        d = j["date"]
        r = j["raster"]
        w, h = r["width"], r["height"]
        ar = max(w, h) / min(w, h)
        # 재구성률·소요시간은 **없을 수 있다** — 수동으로 만든 산출물은 ODM 로그가 없어
        # 매니페스트에 null 로 들어간다. 없는 것을 0 으로 읽어 "실패" 로 만들면 안 된다.
        rec = j.get("sfm", {}).get("reconstructed_ratio")
        el = (j.get("elapsed_sec") or {}).get("total")
        why = []
        if ar > AR_MAX:
            why.append(f"종횡비 {ar:.2f}")
        if rec is not None and rec < REC_MIN:
            why.append(f"재구성 {rec:.1%}")
        line = (f'{d:<10}{w:>7}x{h:<6}{ar:>7.2f}'
                f'{(f"{rec:.1%}" if rec is not None else "—"):>8}'
                f'{r["valid_km2"]:>7.2f}{(f"{el/60:.1f}" if el else "—"):>6}')
        if a.align:
            g = align_iou(d)
            if g is None:
                line += f'{"—":>9}{"—":>12}'
            else:
                iou, de, dn = g
                line += f'{iou:>9.3f}{f"{de:+.0f},{dn:+.0f}":>12}'
                if iou < IOU_MIN:
                    why.append(f"정합 {iou:.3f}")
        print(line + "   " + ("OK" if not why else "✗ " + " · ".join(why)))
        if why:
            bad.append((d, why))

    print("-" * (len(hdr) + 24))
    print(f"검사 {len(files)}일 · 통과 {len(files)-len(bad)}일 · 실패 {len(bad)}일")
    if bad:
        print("\n[학습에서 빼야 할 촬영일]")
        for d, why in bad:
            print(f"  {d}  {' · '.join(why)}")
        print("\n  ※ ODM 은 재현되지 않으므로 다시 돌리면 결과가 다를 수 있다:")
        print(f"     python src/scripts/build_ortho.py --dates {','.join(d for d, _ in bad)} --force")


if __name__ == "__main__":
    main()
