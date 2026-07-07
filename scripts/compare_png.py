#!/usr/bin/env python
# -*- coding: utf-8 -*-
# npz에서 [자연색 RGB 원본 | 녹조지수 라벨] 나란히 비교 PNG 생성
import sys, io, os, glob, numpy as np
import matplotlib, matplotlib.colors as mcolors
from matplotlib import image as mpimg
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

DATE = sys.argv[1] if len(sys.argv) > 1 else "20230814"
OUT = rf"D:\수자원공사_프로젝트\dataset\{DATE}"
CMP = os.path.join(OUT, "_compare"); os.makedirs(CMP, exist_ok=True)
VMIN, VMAX = -0.4, 0.4
cmap = matplotlib.colormaps["RdYlGn"]; norm = mcolors.Normalize(VMIN, VMAX)
LAND = np.array([0.85, 0.85, 0.85])

def stretch(band):  # 2~98 퍼센타일 스트레치 → 0..1
    lo, hi = np.percentile(band, [2, 98])
    return np.clip((band - lo) / max(hi - lo, 1e-6), 0, 1)

files = sorted(glob.glob(os.path.join(OUT, "IMG_*.npz")))
gap = 8
for f in files:
    cid = os.path.basename(f).split("_")[1].split(".")[0]
    d = np.load(f); x = d["x"].astype(np.float32); y = d["y"].astype(np.float32)
    B, G, R = x[0], x[1], x[2]
    rgb = np.stack([stretch(R), stretch(G), stretch(B)], -1)          # 자연색 (H,W,3)
    water = np.isfinite(y)
    lab = cmap(norm(np.nan_to_num(y, nan=VMIN)))[..., :3]
    lab[~water] = LAND                                               # 육지=회색
    H, W, _ = rgb.shape
    canvas = np.ones((H, W*2 + gap, 3), np.float32)
    canvas[:, :W] = rgb; canvas[:, W+gap:] = lab
    mpimg.imsave(os.path.join(CMP, f"IMG_{cid}_compare.png"), np.clip(canvas, 0, 1))
print(f"비교 PNG {len(files)}장 생성 (좌=자연색원본 / 우=녹조지수라벨) → {CMP}")
