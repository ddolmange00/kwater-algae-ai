# -*- coding: utf-8 -*-
"""오탐 후보 추출 — 기존식(NDCI>0.10, 물마스크 안)이 '녹조'라 한 것 중
   '확실히 녹조가 아닐 수 있는' 객체를 골라 육안 판정용 몽타주로 만든다.

    python src/analysis/fp_candidates.py 20220831 --n 24

오탐 정의(대표 확정 2026-08-10, 안 A)
------------------------------------
물 영역 **안**에서 배·부표·구조물·돌·바위·섬·정반사(glint)를 녹조라 한 것.
물결은 제외(판정 불가). 수초는 별도 이슈로 분리(분광으로 스컴과 구분 불가 —
프로젝트가 이미 '과제의 급소'로 식별).

여기서는 판정하지 않는다. **후보를 뽑아 사람이 볼 수 있게 만드는 것까지**가 이 스크립트의 몫이다.
"""

import argparse
import json
import os
import sys

import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

for _c in ("Malgun Gothic", "NanumGothic", "Gulim"):
    if any(_c in f.name for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams["font.family"] = _c
        break
matplotlib.rcParams["axes.unicode_minus"] = False

from _paths import DERIVED, ROOT  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_three_methods as C  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "apps", "algae_labeler", "tools"))
import algae_rule  # noqa: E402

OUT = os.path.join(DERIVED, "fp_review")


def stretch(v, lo=2, hi=98):
    f = np.isfinite(v)
    if not f.any():
        return np.zeros_like(v)
    a, b = np.percentile(v[f], [lo, hi])
    return np.clip((v - a) / (b - a + 1e-9), 0, 1)


def rgb_of(a):
    return np.dstack([stretch(a[2]), stretch(a[1]), stretch(a[0])])


def extract(date, max_obj=200, min_px=40, max_px=20000):
    """기존식 양성 덩어리 중 '작고 고립된' 것을 후보로 뽑는다.

    큰 덩어리는 진짜 녹조일 가능성이 높다. 배·돌·부표·구조물은 작고 경계가 뚜렷하다.
    """
    import cv2
    a, gsd = C.load_alltif(date)
    ga, ow = C.load_official(date, a.shape[1:])
    fin = np.all(np.isfinite(a), axis=0)
    water = (ow & fin) if ow is not None else ((C.ndwi_of(a) > 0) & fin)
    nd = np.nan_to_num(C.ndci_of(a), nan=-1.0)
    pos = algae_rule.algae_mask(nd, water, C.NDCI_THR)

    n, lab, st, cen = cv2.connectedComponentsWithStats(pos.astype(np.uint8), 8)
    b, g, r, re_, nir = a
    bright = (b + g + r) / 3.0
    nir_med = float(np.median(nir[water][np.isfinite(nir[water])]))
    br_med = float(np.median(bright[water][np.isfinite(bright[water])]))

    cand = []
    for i in range(1, n):
        area = int(st[i, cv2.CC_STAT_AREA])
        if not (min_px <= area <= max_px):
            continue
        x0, y0 = int(st[i, cv2.CC_STAT_LEFT]), int(st[i, cv2.CC_STAT_TOP])
        w, h = int(st[i, cv2.CC_STAT_WIDTH]), int(st[i, cv2.CC_STAT_HEIGHT])
        m = lab[y0:y0 + h, x0:x0 + w] == i
        # 이 덩어리가 물에 둘러싸여 있는가(고립도) — 주변이 물이면 배·돌 후보
        pad = 12
        yy0, xx0 = max(0, y0 - pad), max(0, x0 - pad)
        yy1, xx1 = min(pos.shape[0], y0 + h + pad), min(pos.shape[1], x0 + w + pad)
        ring = water[yy0:yy1, xx0:xx1].copy()
        ring[y0 - yy0:y0 - yy0 + h, x0 - xx0:x0 - xx0 + w] &= ~m
        iso = float(ring.mean()) if ring.size else 0.0

        sub_nir = float(np.median(nir[y0:y0 + h, x0:x0 + w][m]))
        sub_br = float(np.median(bright[y0:y0 + h, x0:x0 + w][m]))
        cand.append(dict(id=i, area=area, x=x0, y=y0, w=w, h=h,
                         iso=round(iso, 3),
                         nir_ratio=round(sub_nir / (nir_med + 1e-9), 2),
                         br_ratio=round(sub_br / (br_med + 1e-9), 2),
                         elong=round(max(w, h) / max(1, min(w, h)), 2)))
    # 고립도 높은 것부터 — 물 한가운데 떠 있는 작은 덩어리가 배·부표·돌일 가능성이 크다
    cand.sort(key=lambda c: (-c["iso"], c["area"]))
    return a, water, pos, cand[:max_obj], gsd


def montage(a, pos, cand, date, out_png, cols=6, crop=96):
    rgb = rgb_of(a)
    n = len(cand)
    rows = int(np.ceil(n / cols))
    fig, axs = plt.subplots(rows, cols * 2, figsize=(cols * 2 * 1.9, rows * 2.15))
    axs = np.atleast_2d(axs)
    H, W = pos.shape
    for k, c in enumerate(cand):
        rr, cc = divmod(k, cols)
        cy, cx = c["y"] + c["h"] // 2, c["x"] + c["w"] // 2
        s = max(crop, int(max(c["w"], c["h"]) * 2.2))
        y0, x0 = max(0, cy - s // 2), max(0, cx - s // 2)
        y1, x1 = min(H, y0 + s), min(W, x0 + s)
        sub = rgb[y0:y1, x0:x1]
        m = pos[y0:y1, x0:x1]
        ov = sub.copy()
        ov[m] = 0.45 * ov[m] + 0.55 * np.array([1.0, 0.15, 0.15])

        for j, (img, tag) in enumerate(((sub, "원본"), (ov, "판정"))):
            ax = axs[rr, cc * 2 + j]
            ax.imshow(np.clip(img, 0, 1))
            ax.set_xticks([]); ax.set_yticks([])
            if j == 0:
                ax.set_title(f"#{k+1}  {c['area']}px  고립{c['iso']:.2f}\n"
                             f"NIR×{c['nir_ratio']}  밝기×{c['br_ratio']}  세장{c['elong']}",
                             size=7.2)
            else:
                ax.set_title(tag, size=7.2)
    for k in range(n, rows * cols):
        rr, cc = divmod(k, cols)
        axs[rr, cc * 2].axis("off"); axs[rr, cc * 2 + 1].axis("off")
    fig.suptitle(f"{date} — 오탐 후보 (기존식 NDCI>0.10 이 '녹조'라 한 소형·고립 덩어리)  "
                 f"·  왼쪽=원본 RGB, 오른쪽=빨강이 기존식 판정",
                 size=12, weight="bold", y=0.995)
    fig.savefig(out_png, dpi=130, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date")
    ap.add_argument("--n", type=int, default=24, help="몽타주에 담을 후보 수")
    ap.add_argument("--min-px", type=int, default=40)
    ap.add_argument("--max-px", type=int, default=20000)
    a_ = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    a, water, pos, cand, gsd = extract(a_.date, a_.n, a_.min_px, a_.max_px)
    print(f"[{a_.date}] GSD {gsd:.1f}cm · 물 {int(water.sum()):,} · 기존식 양성 {pos[water].mean()*100:.2f}%")
    print(f"  후보 {len(cand)}개 (면적 {a_.min_px}~{a_.max_px}px, 고립도 높은 순)")
    p = os.path.join(OUT, f"{a_.date}_후보.png")
    montage(a, pos, cand, a_.date, p, cols=6)
    with open(os.path.join(OUT, f"{a_.date}_후보.json"), "w", encoding="utf-8") as f:
        json.dump({"date": a_.date, "gsd_cm": gsd, "cand": cand}, f, ensure_ascii=False, indent=1)
    print(f"  → {p}")


if __name__ == "__main__":
    main()
