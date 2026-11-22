# -*- coding: utf-8 -*-
"""24일 통합 패널 — 기존식과 학습모델을 **한 화면에** 놓는다.

    python src/analysis/panel_all.py

출력  data/03_derived/baseline24/<촬영일>/panel_all.png
      data/03_derived/baseline24/전체24일_통합.png

색 규칙 (중요)
--------------
· 기존식·기관실물은 **그날 물 영역의 2~98 분위수**로 정규화한다.
  0~57 같은 고정 범위를 쓰면 그날 Chl-a 가 0~8 인 날은 전부 파랑으로 뭉개져 아무것도 안 보인다.
· 모델 확률만 0~1 고정 — 확률은 그 자체로 의미가 있다.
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

from _paths import DERIVED  # noqa: E402

BASE = os.path.join(DERIVED, "baseline24")

# (파일키, 제목, 0~1 고정인가)
LAYERS = [("ndci", "식② NDCI", False),
          ("honam", "회귀식 회남", False),
          ("chla", "기관 실물 Chl-a", False),
          ("model", "1차 UNet 확률", True),
          ("model_att", "1차 AttUNet 확률", True),
          ("model_new", "새 파이프라인 확률", True)]


def colorize(v, water, fixed01):
    out = np.full(v.shape + (3,), 0.13, np.float32)
    m = water & np.isfinite(v)
    if not m.any():
        return out, "-"
    if fixed01:
        lo, hi = 0.0, 1.0
    else:
        lo, hi = np.percentile(v[m], [2, 98])
        if hi - lo < 1e-9:
            hi = lo + 1e-6
    t = np.clip((v[m] - lo) / (hi - lo), 0, 1)
    out[m] = plt.get_cmap("jet")(t)[:, :3]
    return out, f"{lo:.3g}~{hi:.3g}"


def load(d, key, vh, vw):
    for name in (f"view_{key}.f16", f"{key}.f16"):
        p = os.path.join(d, name)
        if not os.path.isfile(p):
            continue
        a = np.memmap(p, dtype=np.float16, mode="r")
        if a.size == vh * vw:
            return np.asarray(a.reshape(vh, vw), np.float32)
    return None


def run(date, save_small=None):
    d = os.path.join(BASE, date)
    meta = json.load(open(os.path.join(d, "meta.json"), encoding="utf-8"))
    vh, vw = (meta.get("축소본") or {}).get("rgb") or meta["격자"]
    rgb = np.asarray(Image.open(os.path.join(d, "view_rgb.png")).convert("RGB")).astype(np.float32) / 255
    water = np.asarray(Image.open(os.path.join(d, "view_water.png")).convert("L")) > 127

    panels = [("RGB (자연색)", rgb, "")]
    for key, label, fixed in LAYERS:
        v = load(d, key, vh, vw)
        if v is None:
            continue
        img, rng = colorize(v, water, fixed)
        sub = f"  [{rng}]" if not fixed else ""
        panels.append((label + sub, img, key))

    n = len(panels)
    cols = min(n, 4)
    rows = int(np.ceil(n / cols))
    fig, axs = plt.subplots(rows, cols, figsize=(cols * 4.5, rows * 4.9))
    axs = np.atleast_1d(axs).ravel()
    for ax, (t, im, _) in zip(axs, panels):
        ax.imshow(np.clip(im, 0, 1)); ax.set_title(t, size=11)
        ax.set_xticks([]); ax.set_yticks([])
    for ax in axs[n:]:
        ax.axis("off")
    fig.suptitle(f"{date}  ·  물 {meta['물비율%']:.1f}%  ·  {meta['GSD_cm']}cm/px  —  "
                 f"기존식 vs 학습모델  (파랑=낮음 → 빨강=높음, 색 범위는 그날 2~98%)",
                 size=14, weight="bold", y=0.995)
    fig.savefig(os.path.join(d, "panel_all.png"), dpi=105, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    if save_small is not None:
        save_small.append((date, rgb, water, load(d, "model", vh, vw), meta))
    return meta


def main():
    dates = sorted(x for x in os.listdir(BASE) if x.isdigit())
    small = []
    for i, dt in enumerate(dates, 1):
        try:
            run(dt, small)
        except Exception as e:
            print(f"[{i}/{len(dates)}] {dt} 실패: {type(e).__name__}: {e}", flush=True)
            continue
        print(f"[{i}/{len(dates)}] {dt}", flush=True)
    print(f"\n촬영일별 → {BASE}/<촬영일>/panel_all.png")


if __name__ == "__main__":
    main()
