#!/usr/bin/env python
# -*- coding: utf-8 -*-
# npz의 y(라벨)로 미리보기 재생성: 물=지수색, 육지=밝은회색(명확 구분)
import sys, io, os, glob, numpy as np
import matplotlib, matplotlib.colors as mcolors
from matplotlib import image as mpimg
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

DATE = sys.argv[1] if len(sys.argv) > 1 else "20230814"
OUT = rf"D:\수자원공사_프로젝트\dataset\{DATE}"
PREV = os.path.join(OUT, "_preview")
VMIN, VMAX = -0.4, 0.4
cmap = matplotlib.colormaps["RdYlGn"]; norm = mcolors.Normalize(VMIN, VMAX)
LAND = np.array([0.85, 0.85, 0.85, 1.0])  # 밝은 회색

files = sorted(glob.glob(os.path.join(OUT, "IMG_*.npz")))
for f in files:
    cid = os.path.basename(f).split("_")[1].split(".")[0]
    y = np.load(f)["y"].astype(np.float32)
    water = np.isfinite(y)
    rgba = cmap(norm(np.nan_to_num(y, nan=VMIN)))
    rgba[~water] = LAND                 # 육지=회색 불투명
    mpimg.imsave(os.path.join(PREV, f"IMG_{cid}_label.png"), rgba)
print(f"미리보기 {len(files)}장 재생성 (물=지수색, 육지=회색) → {PREV}")
