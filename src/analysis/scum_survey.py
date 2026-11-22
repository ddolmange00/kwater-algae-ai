# -*- coding: utf-8 -*-
"""스컴 — 기존식이 원리적으로 놓치는 영역을 찾고 규모를 잰다.

    python src/analysis/scum_survey.py 20230904 20230907 20220831

왜 이 축인가
------------
스컴(수면 조류 집적)은 NIR 반사가 급증한다. 그러면
    NDWI = (Green - NIR)/(Green + NIR)  가 낮아져 **물마스크에서 빠진다.**
K-water 파이프라인은 물마스크 **안에서만** 녹조 지수를 계산하므로
(설명서: "① 원본 → ② NDWI 수체 분리 → ③ **물 영역에** 녹조 지수"),
스컴은 아무리 심해도 **구조적으로 산출물에서 누락된다.**

여기서 재는 것 = "기관 물마스크 밖인데 물에 둘러싸여 있고 조류 특성을 보이는 영역"의 규모.
판정은 하지 않는다. 육안 확인용 몽타주까지 만드는 것이 이 스크립트의 몫이다.
"""

import argparse
import json
import os
import sys

import numpy as np
import cv2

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

OUT = os.path.join(DERIVED, "scum_review")
MAX_HOLE = 500_000      # 이보다 큰 구멍은 섬·육지로 본다


def stretch(v, lo=2, hi=98):
    f = np.isfinite(v)
    if not f.any():
        return np.zeros_like(v)
    a, b = np.percentile(v[f], [lo, hi])
    return np.clip((v - a) / (b - a + 1e-9), 0, 1)


def survey(date):
    a, gsd = C.load_alltif(date)
    ga, ow = C.load_official(date, a.shape[1:])
    fin = np.all(np.isfinite(a), axis=0)
    water = (ow & fin) if ow is not None else ((C.ndwi_of(a) > 0) & fin)

    nd = np.nan_to_num(C.ndci_of(a), nan=-1.0)
    ndvi = C.ndvi_of(a)
    pos = algae_rule.algae_mask(nd, water, C.NDCI_THR)      # 기존식 산출

    # 물에 둘러싸인 '물 아님' 구멍 = 기존식이 판정조차 하지 않는 영역
    holes = (~water) & fin
    n, lab, st, _ = cv2.connectedComponentsWithStats(holes.astype(np.uint8), 8)
    H, W = water.shape
    objs = []
    scum = np.zeros_like(water)
    for i in range(1, n):
        area = int(st[i, cv2.CC_STAT_AREA])
        if area < 100 or area > MAX_HOLE:
            continue
        x0, y0 = int(st[i, cv2.CC_STAT_LEFT]), int(st[i, cv2.CC_STAT_TOP])
        w, h = int(st[i, cv2.CC_STAT_WIDTH]), int(st[i, cv2.CC_STAT_HEIGHT])
        if x0 == 0 or y0 == 0 or x0 + w >= W or y0 + h >= H:
            continue                                        # 가장자리에 닿으면 육지일 수 있다
        m = lab[y0:y0 + h, x0:x0 + w] == i
        # 둘러싼 테두리가 물인가 (진짜 '물 속 구멍' 인지)
        pad = 10
        yy0, xx0 = max(0, y0 - pad), max(0, x0 - pad)
        yy1, xx1 = min(H, y0 + h + pad), min(W, x0 + w + pad)
        ring = water[yy0:yy1, xx0:xx1].copy()
        ring[y0 - yy0:y0 - yy0 + h, x0 - xx0:x0 - xx0 + w] &= ~m
        iso = float(ring.mean()) if ring.size else 0.0
        if iso < 0.80:
            continue

        sl = (slice(y0, y0 + h), slice(x0, x0 + w))
        objs.append(dict(
            area=area, x=x0, y=y0, w=w, h=h, iso=round(iso, 3),
            ndci=round(float(np.median(nd[sl][m])), 3),
            ndvi=round(float(np.median(ndvi[sl][m])), 3),
            nir=round(float(np.median(a[4][sl][m])), 4),
            green=round(float(np.median(a[1][sl][m])), 4),
            chla=round(float(np.nanmedian(ga[sl][m])), 2) if ga is not None else None,
        ))
        scum[lab == i] = True

    objs.sort(key=lambda o: -o["area"])
    res = dict(date=date, gsd_cm=round(gsd, 2),
               물화소=int(water.sum()),
               기존식양성률=round(float(pos[water].mean() * 100), 3),
               구멍객체=len(objs), 구멍화소=int(scum.sum()),
               물대비=round(float(scum.sum() / max(water.sum(), 1) * 100), 3))
    return a, water, pos, scum, objs, res


def montage(a, water, pos, objs, date, path, n_show=24, cols=6):
    rgb = np.dstack([stretch(a[2]), stretch(a[1]), stretch(a[0])])
    show = objs[:n_show]
    if not show:
        return
    rows = int(np.ceil(len(show) / cols))
    fig, axs = plt.subplots(rows, cols * 2, figsize=(cols * 2 * 2.0, rows * 2.3))
    axs = np.atleast_2d(axs)
    H, W = water.shape
    for k, c in enumerate(show):
        rr, cc = divmod(k, cols)
        cy, cx = c["y"] + c["h"] // 2, c["x"] + c["w"] // 2
        s = max(140, int(max(c["w"], c["h"]) * 2.6))
        y0, x0 = max(0, cy - s // 2), max(0, cx - s // 2)
        y1, x1 = min(H, y0 + s), min(W, x0 + s)
        sub = rgb[y0:y1, x0:x1]
        wm = water[y0:y1, x0:x1]
        pm = pos[y0:y1, x0:x1]
        ov = sub.copy()
        ov[~wm] = 0.55 * ov[~wm] + 0.45 * np.array([1.0, 0.55, 0.0])   # 주황 = 물마스크 밖
        ov[pm] = 0.45 * ov[pm] + 0.55 * np.array([1.0, 0.15, 0.15])    # 빨강 = 기존식 양성
        for j, img in enumerate((sub, ov)):
            ax = axs[rr, cc * 2 + j]
            ax.imshow(np.clip(img, 0, 1)); ax.set_xticks([]); ax.set_yticks([])
            ax.set_title((f"#{k+1} {c['area']}px  NDCI {c['ndci']}\n"
                          f"NDVI {c['ndvi']}  NIR {c['nir']}"
                          + (f"  Chl-a {c['chla']}" if c.get("chla") is not None else ""))
                         if j == 0 else "주황=물마스크 밖 · 빨강=기존식 양성", size=7.2)
    for k in range(len(show), rows * cols):
        rr, cc = divmod(k, cols)
        axs[rr, cc * 2].axis("off"); axs[rr, cc * 2 + 1].axis("off")
    fig.suptitle(f"{date} — 물에 둘러싸였는데 물마스크 밖인 영역 (스컴 후보). "
                 f"기존식은 이 안을 아예 판정하지 않는다", size=12.5, weight="bold", y=0.995)
    fig.savefig(path, dpi=130, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="+")
    ap.add_argument("--n", type=int, default=24)
    a_ = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    allres = []
    for d in a_.dates:
        a, water, pos, scum, objs, res = survey(d)
        allres.append(res)
        print(json.dumps(res, ensure_ascii=False), flush=True)
        p = os.path.join(OUT, f"{d}_스컴후보.png")
        montage(a, water, pos, objs, d, p, a_.n)
        json.dump({"res": res, "objs": objs[:200]},
                  open(os.path.join(OUT, f"{d}_스컴후보.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        print(f"  → {p}", flush=True)
        del a, water, pos, scum
    with open(os.path.join(OUT, "요약.json"), "w", encoding="utf-8") as f:
        json.dump(allres, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
