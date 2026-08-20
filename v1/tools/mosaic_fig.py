# -*- coding: utf-8 -*-
r"""자체 모자이크 ↔ 외주 정사영상(All.tif) 시각 비교 그림.

    python v1/tools/mosaic_fig.py 20221013
    python v1/tools/mosaic_fig.py 20221011 --zooms 4 --out mosaic/20221011/compare.png

세 장을 같은 격자·같은 화면에 올린다.
    ① 우리 모자이크 (rgb_median.tif)
    ② 외주 All.tif 를 우리 격자로 리샘플
    ③ 체커보드 — 두 영상을 타일 단위로 번갈아 깐다. 정합이 어긋나면 타일 경계에서
       능선·도로·호안선이 계단처럼 끊긴다. 나란히 놓고 보는 것보다 훨씬 민감하다.

그리고 확대 컷을 붙인다. 전체 그림에서는 미터급 어긋남이 안 보이므로, 질감이 강한 곳을
자동으로 골라 확대해야 실제 정합 상태가 드러난다.

※ 밝기는 각자 백분위로 따로 늘린다. All.tif 는 방사보정이 우리와 달라(밴드별 0.29~1.67배)
  값을 직접 비교하면 안 된다 — 이 그림은 **기하만** 보는 용도다. docs/MOSAIC.md §9
"""
import argparse
import math
import os

import numpy as np
import tifffile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
# raw 이사가 끝나 data/raw_kwater/daecheong_hoenam_2022/<촬영일> 에 있다. 옛 위치도 남겨 둔다.
DEFAULT_RAW = next((c for c in (os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022"),
                                os.path.join(ROOT, "data"),
                                os.path.join(ROOT, "(대청회남) 2022년 다중분광영상"))
                    if os.path.isdir(c)), os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022"))


def geokeys(page):
    sx, sy, _ = page.tags[33550].value
    tp = page.tags[33922].value
    return tp[3], tp[4], sx, sy


def utm52n_np(lat, lon):
    a, f = 6378137.0, 1 / 298.257223563
    e2, n = f * (2 - f), f / (2 - f)
    k0, lon0 = 0.9996, math.radians(129.0)
    A = a / (1 + n) * (1 + n ** 2 / 4 + n ** 4 / 64)
    al = [n / 2 - 2 * n ** 2 / 3 + 5 * n ** 3 / 16,
          13 * n ** 2 / 48 - 3 * n ** 3 / 5, 61 * n ** 3 / 240]
    ph, la = np.radians(lat), np.radians(lon)
    t = np.sinh(np.arctanh(np.sin(ph)) -
                math.sqrt(e2) * np.arctanh(math.sqrt(e2) * np.sin(ph)))
    xi = np.arctan(t / np.cos(la - lon0))
    eta = np.arctanh(np.sin(la - lon0) / np.sqrt(1 + t * t))
    E = 500000 + k0 * A * (eta + sum(al[j] * np.cos(2 * (j + 1) * xi) *
                                     np.sinh(2 * (j + 1) * eta) for j in range(3)))
    N = k0 * A * (xi + sum(al[j] * np.sin(2 * (j + 1) * xi) *
                           np.cosh(2 * (j + 1) * eta) for j in range(3)))
    return E, N


def stretch(a, lo=2, hi=98):
    v = a[np.isfinite(a)]
    if v.size == 0:
        return np.zeros_like(a)
    p, q = np.percentile(v, (lo, hi))
    return np.clip((a - p) / max(q - p, 1e-9), 0, 1)


def main():
    ap = argparse.ArgumentParser(description="모자이크 ↔ All.tif 시각 비교")
    ap.add_argument("date")
    ap.add_argument("--raw", default=DEFAULT_RAW)
    ap.add_argument("--mosaic", default="./mosaic")
    ap.add_argument("--stem", default="rgb_median",
                    help="비교할 래스터 이름 (SfM 결과는 rgb_sfm)")
    ap.add_argument("--label", default="OURS", help="첫 패널 제목")
    ap.add_argument("--out", default=None)
    ap.add_argument("--tile", type=int, default=140, help="체커보드 타일 크기 (셀)")
    ap.add_argument("--zooms", type=int, default=3, help="확대 컷 개수")
    ap.add_argument("--zoom-size", type=int, default=260, help="확대 컷 한 변 (m)")
    a = ap.parse_args()

    md = os.path.join(a.mosaic, a.date)
    op = os.path.join(md, f"{a.stem}.tif")
    if not os.path.exists(op):
        raise SystemExit(f"{op} 가 없다.\n  --source rgb 로 렌더를 먼저 돌릴 것.")
    with tifffile.TiffFile(op) as t:
        ours = t.pages[0].asarray()
        x0, y_top, cell, _ = geokeys(t.pages[0])
    Hg, Wg = ours.shape[:2]
    print(f"[우리] {Wg}x{Hg} @ {cell} m")

    # ── All.tif 를 우리 격자로 ──
    apath = os.path.join(a.raw, a.date, "Analysis", "All.tif")
    with tifffile.TiffFile(apath) as t:
        ax0, ay_top, asx, asy = geokeys(t.pages[0])
        pg = min((p for p in t.pages if p.imagewidth >= 4000), key=lambda p: p.imagewidth)
        fx = t.pages[0].imagewidth / pg.imagewidth
        a5 = pg.asarray().astype(np.float32)
    a5[a5 <= -1000] = np.nan
    aH, aW = a5.shape[:2]
    LON, LAT = np.meshgrid(ax0 + (np.arange(aW) + .5) * asx * fx,
                           ay_top - (np.arange(aH) + .5) * asy * fx)
    E, N = utm52n_np(LAT, LON)
    gx = ((E - x0) / cell).astype(np.int32)
    gy = ((y_top - N) / cell).astype(np.int32)
    inb = (gx >= 0) & (gx < Wg) & (gy >= 0) & (gy < Hg)
    theirs = np.full((Hg, Wg, 3), np.nan, np.float32)
    w = np.zeros((Hg, Wg), np.float64)
    acc = np.zeros((Hg, Wg, 3), np.float64)
    for k, b in enumerate((2, 1, 0)):                  # All.tif [B,G,R,RE,NIR] → R,G,B
        v = a5[..., b]
        m = inb & np.isfinite(v)
        np.add.at(acc[..., k], (gy[m], gx[m]), v[m])
        if k == 0:
            np.add.at(w, (gy[m], gx[m]), 1.0)
    for k in range(3):
        theirs[..., k] = np.where(w > 0, acc[..., k] / np.maximum(w, 1e-9), np.nan)
    print(f"[외주] 오버뷰 {aW}x{aH} → 우리 격자로 리샘플 (겹치는 셀 {int((w>0).sum()):,})")

    both = np.isfinite(ours).all(-1) & np.isfinite(theirs).all(-1)
    print(f"[겹침] {both.sum():,} 셀 ({both.sum()*cell*cell/1e6:.2f} km²)")

    A = stretch(np.where(both[..., None], ours, np.nan))
    B = stretch(np.where(both[..., None], theirs, np.nan))
    A[~both] = 1.0
    B[~both] = 1.0

    # ── 체커보드 ──
    ys, xs = np.mgrid[0:Hg, 0:Wg]
    chk = ((ys // a.tile) + (xs // a.tile)) % 2 == 0
    C = np.where(chk[..., None], A, B)

    # ── 수치: 패치별 위상상관으로 국소 어긋남 (눈대중 대신 숫자를 그림에 박는다) ──
    import cv2
    ga = cv2.cvtColor((np.nan_to_num(A) * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)
    gb = cv2.cvtColor((np.nan_to_num(B) * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)
    P, S = 128, 64
    win = cv2.createHanningWindow((P, P), cv2.CV_64F)
    shifts = []
    for yy in range(0, Hg - P + 1, S):
        for xx in range(0, Wg - P + 1, S):
            if both[yy:yy + P, xx:xx + P].mean() < 0.9:
                continue
            pa = ga[yy:yy + P, xx:xx + P].astype(np.float64)
            pb = gb[yy:yy + P, xx:xx + P].astype(np.float64)
            if pa.std() < 1 or pb.std() < 1:
                continue
            pa = (pa - pa.mean()) / pa.std()
            pb = (pb - pb.mean()) / pb.std()
            (dx, dy), resp = cv2.phaseCorrelate(pa, pb, win)
            if resp > 0.05:
                shifts.append((dx * cell, dy * cell))
    if shifts:
        sv = np.array(shifts)
        dist = np.hypot(sv[:, 0], sv[:, 1])
        stat = (f"국소 어긋남  중앙 {np.median(dist):.1f} m · "
                f"p90 {np.percentile(dist,90):.1f} m · "
                f"계통 ({np.median(sv[:,0]):+.1f}, {np.median(sv[:,1]):+.1f}) m  "
                f"[패치 {len(sv)}개]")
    else:
        stat = "국소 어긋남: 비교 가능한 패치 없음"
    print("  " + stat)

    # ── 확대 컷 자동 선택: 겹치는 영역 '안쪽'에서 질감(국소 표준편차)이 강한 곳 ──
    #    주의: 지도 가장자리는 빈 영역과의 대비 때문에 표준편차가 가장 크다. 그대로 뽑으면
    #    확대 컷이 전부 테두리로 간다 → 겹침 마스크를 확대창 크기만큼 침식해서 안쪽만 후보로 둔다.
    half = a.zoom_size // 2
    ker = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * half + 1, 2 * half + 1))
    inner = cv2.erode(both.astype(np.uint8), ker) > 0
    if not inner.any():
        inner = both
    g = cv2.cvtColor((np.nan_to_num(B) * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)
    k = 33
    gf = g.astype(np.float32)
    mu = cv2.blur(gf, (k, k))
    sd = np.sqrt(np.maximum(cv2.blur(gf ** 2, (k, k)) - mu ** 2, 0))
    sd[~inner] = -1
    picks, sdw = [], sd.copy()
    for _ in range(a.zooms):
        i = int(np.argmax(sdw))
        cy, cx = divmod(i, Wg)
        if sdw[cy, cx] <= 0:
            break
        picks.append((cy, cx))
        sdw[max(0, cy - 3 * half):cy + 3 * half,
            max(0, cx - 3 * half):cx + 3 * half] = -1        # 서로 떨어뜨린다

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    # 기본 폰트(DejaVu Sans)에는 한글이 없어 제목이 두부(□)로 나온다. 있는 한글 폰트를 쓴다.
    from matplotlib import font_manager
    have = {f.name for f in font_manager.fontManager.ttflist}
    for cand in ("Malgun Gothic", "NanumGothic", "AppleGothic", "Noto Sans CJK KR"):
        if cand in have:
            plt.rcParams["font.family"] = cand
            plt.rcParams["axes.unicode_minus"] = False
            break
    else:
        print("   [주의] 한글 폰트가 없어 제목을 영문으로 낸다")

    nz = len(picks)
    fig = plt.figure(figsize=(19, 6.5 + 4.6 * math.ceil(nz / 3)))
    gs = fig.add_gridspec(1 + math.ceil(nz / 3), 3, height_ratios=[2.6] +
                          [1.0] * math.ceil(nz / 3), hspace=.12, wspace=.04)

    for j, (img, ttl) in enumerate(((A, f"{a.label}  {a.date}"),
                                    (B, "VENDOR  (Analysis/All.tif, Metashape)"),
                                    (C, f"CHECKERBOARD  {a.tile} m tiles"))):
        ax = fig.add_subplot(gs[0, j])
        ax.imshow(img)
        ax.set_title(ttl, fontsize=11)
        ax.axis("off")
        for n, (cy, cx) in enumerate(picks):
            ax.add_patch(Rectangle((cx - half, cy - half), 2 * half, 2 * half,
                                   fill=False, ec="red", lw=1.4))
            ax.text(cx - half, cy - half - 12, str(n + 1), color="red", fontsize=11)

    for n, (cy, cx) in enumerate(picks):
        ax = fig.add_subplot(gs[1 + n // 3, n % 3])
        sl = (slice(cy - half, cy + half), slice(cx - half, cx + half))
        # 확대 컷은 전체 백분위로 늘리면 뭉개진다 (전경이 좁아서). 컷마다 따로 늘려야 보인다.
        za = stretch(np.where(both[sl][..., None], ours[sl], np.nan))
        zb = stretch(np.where(both[sl][..., None], theirs[sl], np.nan))
        zc = np.where(chk[sl][..., None], za, zb)
        ax.imshow(np.concatenate([za, np.ones((2 * half, 6, 3)), zb,
                                  np.ones((2 * half, 6, 3)), zc], axis=1))
        ax.set_title(f"zoom {n+1}  ({a.zoom_size} m)   ours | vendor | checker",
                     fontsize=9)
        ax.axis("off")

    fig.suptitle(f"{a.date}  자체 모자이크 vs 외주 정사영상 — 기하 비교 "
                 f"(밝기는 각자 백분위로 늘림, 값 비교 아님)\n{stat}", fontsize=12)
    out = a.out or os.path.join(md, f"compare_All_{a.stem}.png")
    plt.savefig(out, dpi=110, bbox_inches="tight")
    print(f"[저장] {out}")


if __name__ == "__main__":
    main()
