# -*- coding: utf-8 -*-
"""BL(MCI 계열) vs NDCI — 24일 분포도 비교 + 스컴에서의 거동 확인.

    python src/analysis/bl_vs_ndci_maps.py

왜 스컴을 따로 보나
-------------------
과거 MCI 기각 근거가 *"스컴은 NIR 이 튀어 MCI 가 낮아진다"* 였다. 물리적으로 타당하다.
실측점(2,489)은 배에서 뜬 물이라 **표면 스컴 위가 아닐 가능성이 높으므로**,
실측 AUC 우세만으로 스컴 거동을 판단할 수 없다. 눈으로 확인해야 한다.

    BL = RedEdge − [Red + 0.285×(NIR − Red)]     (717·668·840 nm 기저선)

출력  data/03_derived/bl_compare/<촬영일>_비교.png · 요약.json
"""

import json
import os
import sys

import numpy as np
from PIL import Image

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

for _c in ("Malgun Gothic", "NanumGothic", "Gulim"):
    if any(_c in f.name for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams["font.family"] = _c
        break
matplotlib.rcParams["axes.unicode_minus"] = False
Image.MAX_IMAGE_PIXELS = None

import rasterio
from rasterio.enums import Resampling

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW  # noqa: E402

BASE = os.path.join(DERIVED, "baseline24")
OUT = os.path.join(DERIVED, "bl_compare")
K = (717 - 668) / (840 - 668)          # 0.285
SIDE = 1800


def stretch(v, m=None, lo=2, hi=98):
    f = np.isfinite(v) & (m if m is not None else True)
    if not np.any(f):
        return np.zeros_like(v)
    a, b = np.percentile(v[f], [lo, hi])
    return np.clip((v - a) / (b - a + 1e-9), 0, 1)


def colorize(v, water, lo=2, hi=98):
    out = np.full(v.shape + (3,), 0.13, np.float32)
    m = water & np.isfinite(v)
    if m.any():
        a, b = np.percentile(v[m], [lo, hi])
        t = np.clip((v[m] - a) / (b - a + 1e-9), 0, 1)
        out[m] = plt.get_cmap("jet")(t)[:, :3]
    return out


def run(date):
    p = os.path.join(RAW, date, "Analysis", "All.tif")
    if not os.path.isfile(p):
        return None
    with rasterio.open(p) as s:
        sc = min(1.0, SIDE / max(s.width, s.height))
        h, w = int(s.height * sc), int(s.width * sc)
        a = s.read(out_shape=(5, h, w), resampling=Resampling.average).astype(np.float32)
        if s.nodata is not None:
            a[a == s.nodata] = np.nan
    b, g, r, re_, n = a
    with np.errstate(all="ignore"):
        water = ((g - n) / (g + n) > 0) & np.all(np.isfinite(a), 0)
        ndci = (re_ - r) / (re_ + r)
        bl = re_ - (r + K * (n - r))
        # 스컴 후보 = 물인데 NIR 이 물 중앙값의 2배 이상 (표면 집적)
        nmed = float(np.nanmedian(n[water])) if water.any() else np.nan
        scum = water & (n > nmed * 2)

    st = {}
    if water.sum() > 1000:
        wn, wb = ndci[water], bl[water]
        ok = np.isfinite(wn) & np.isfinite(wb)
        from scipy.stats import spearmanr
        st["Spearman(BL,NDCI)"] = round(float(spearmanr(wn[ok], wb[ok]).statistic), 4)
        st["물화소"] = int(water.sum())
        st["스컴후보"] = int(scum.sum())
        st["스컴비율%"] = round(float(scum.sum() / water.sum() * 100), 3)
        if scum.sum() > 200:
            # 스컴에서 두 지수가 상위로 잡히는가 — 물 전체 대비 분위수
            qn = float((wn[ok] < np.nanmedian(ndci[scum])).mean() * 100)
            qb = float((wb[ok] < np.nanmedian(bl[scum])).mean() * 100)
            st["스컴 NDCI 분위%"] = round(qn, 1)
            st["스컴 BL 분위%"] = round(qb, 1)

    rgb = np.dstack([stretch(a[2], water), stretch(a[1], water), stretch(a[0], water)])
    panels = [("RGB", rgb), ("식② NDCI", colorize(ndci, water)),
              ("BL (MCI 계열)", colorize(bl, water))]
    if scum.sum() > 200:
        ov = rgb.copy()
        ov[scum] = 0.3 * ov[scum] + 0.7 * np.array([1, 0.2, 0.2], np.float32)
        panels.append((f"스컴 후보 (NIR>2×중앙) {st['스컴비율%']:.2f}%", ov))

    fig, axs = plt.subplots(1, len(panels), figsize=(len(panels) * 4.6, 5.0))
    axs = np.atleast_1d(axs)
    for ax, (t, im) in zip(axs, panels):
        ax.imshow(np.clip(im, 0, 1)); ax.set_title(t, size=11)
        ax.set_xticks([]); ax.set_yticks([])
    sub = f"Spearman(BL,NDCI) {st.get('Spearman(BL,NDCI)','-')}"
    if "스컴 BL 분위%" in st:
        sub += f"   ·   스컴에서 분위 — NDCI {st['스컴 NDCI 분위%']:.0f}% · BL {st['스컴 BL 분위%']:.0f}%"
    fig.suptitle(f"{date}   {sub}", size=13, weight="bold", y=0.99)
    os.makedirs(OUT, exist_ok=True)
    fig.savefig(os.path.join(OUT, f"{date}_비교.png"), dpi=110,
                bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return st


def main():
    dates = sys.argv[1:] or sorted(
        d for d in os.listdir(RAW)
        if os.path.isfile(os.path.join(RAW, d, "Analysis", "All.tif")))
    allr = {}
    print(f"{'촬영일':>10}{'Spearman':>10}{'스컴%':>8}{'NDCI분위':>10}{'BL분위':>9}")
    for d in dates:
        try:
            st = run(d)
        except Exception as e:
            print(f"{d:>10}  실패 {type(e).__name__}: {e}"); continue
        if not st:
            continue
        allr[d] = st
        print(f"{d:>10}{st.get('Spearman(BL,NDCI)',float('nan')):10.4f}"
              f"{st.get('스컴비율%',float('nan')):8.2f}"
              f"{st.get('스컴 NDCI 분위%',float('nan')):10.1f}"
              f"{st.get('스컴 BL 분위%',float('nan')):9.1f}", flush=True)
    json.dump(allr, open(os.path.join(OUT, "요약.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    v = [s.get("스컴 BL 분위%") for s in allr.values() if s.get("스컴 BL 분위%") is not None]
    w = [s.get("스컴 NDCI 분위%") for s in allr.values() if s.get("스컴 NDCI 분위%") is not None]
    if v:
        print(f"\n스컴에서 지수가 앉는 분위 (100 에 가까울수록 '상위로 잡음')")
        print(f"  NDCI 중앙 {np.median(w):.1f}%  ·  BL 중앙 {np.median(v):.1f}%")
        print("  → BL 이 크게 낮으면 과거 기각 근거(스컴에서 역방향)가 맞다")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
