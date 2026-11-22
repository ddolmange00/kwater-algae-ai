# -*- coding: utf-8 -*-
"""두 비행 산출물(같은 날 다른 시각 등)을 겹치는 구역에서 비교 — 재현성.

지표
    NDCI 순위상관(Spearman)   K(RedEdge 이득) 와 무관하다 — 같은 이득이면 NDCI 는 단조 변환
    AI 확률 순위상관
    녹조 판정 일치 (AI τ · 규칙식 NDCI>−0.03): IoU, 일치율
    9.2 m 격자로 모은 녹조 비율의 상관 (서비스 분포도 격자)
두 비행 사이 실제 녹조 이동이 있으면 불일치에 섞인다 — 이 값은 방법 오차의 상한이다.

    python src/sequoia/compare_flights.py <out_A/날짜> <out_B/날짜> --out <json> [--png <그림>]
"""
import argparse
import json
import os

import numpy as np
import rasterio
from rasterio.warp import reproject, Resampling


def load(day):
    d = {}
    with rasterio.open(os.path.join(day, "score.tif")) as s:
        d["ndci"], d["water"] = s.read(1), s.read(4)
        d["T"], d["crs"], d["shape"] = s.transform, s.crs, (s.height, s.width)
    with rasterio.open(os.path.join(day, "ai_prob.tif")) as s:
        n = list(s.descriptions)
        d["prob"] = s.read(n.index("ai_prob") + 1)
        d["wet"] = s.read(n.index("ai_wet") + 1) if "ai_wet" in n else None
    with open(os.path.join(day, "ai_meta.json"), encoding="utf-8") as fp:
        meta = json.load(fp)
    d["tau"] = float(meta.get("tau") or meta.get("model", {}).get("tau_ckpt") or 0.9)
    return d


def to_grid(arr, A, B):
    out = np.full(B["shape"], np.nan, np.float32)
    reproject(arr.astype(np.float32), out, src_transform=A["T"], src_crs=A["crs"],
              dst_transform=B["T"], dst_crs=B["crs"], resampling=Resampling.nearest,
              src_nodata=np.nan, dst_nodata=np.nan)
    return out


def spearman(a, b):
    from scipy.stats import spearmanr
    return float(spearmanr(a, b).correlation)


def iou(a, b):
    u = (a | b).sum()
    return float((a & b).sum() / u) if u else None


def block_frac(mask, valid, k):
    H, W = mask.shape
    h, w = H // k, W // k
    m = mask[:h * k, :w * k].reshape(h, k, w, k).sum((1, 3))
    v = valid[:h * k, :w * k].reshape(h, k, w, k).sum((1, 3))
    ok = v >= 0.5 * k * k
    return m[ok] / v[ok], ok.sum()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--out", required=True)
    ap.add_argument("--png")
    a = ap.parse_args()
    A, B = load(a.a), load(a.b)
    # A 를 B 격자로
    Ar = {k: to_grid(A[k], A, B) for k in ("ndci", "water", "prob") + (("wet",) if A["wet"] is not None else ())}
    res = dict(a=a.a, b=a.b)
    # 규칙식 (NDWI 물 두 비행 공통)
    rw = (Ar["water"] > 0.5) & (B["water"] > 0.5) & np.isfinite(Ar["ndci"]) & np.isfinite(B["ndci"])
    res["rule_water_px"] = int(rw.sum())
    if rw.sum() > 1000:
        x, y = Ar["ndci"][rw], B["ndci"][rw]
        ra, rb = x > -0.03, y > -0.03
        res.update(ndci_spearman=spearman(x, y), ndci_pearson=float(np.corrcoef(x, y)[0, 1]),
                   ndci_median_a=float(np.median(x)), ndci_median_b=float(np.median(y)),
                   rule_algae_a=float(ra.mean()), rule_algae_b=float(rb.mean()),
                   rule_iou=iou(ra, rb), rule_agree=float((ra == rb).mean()))
        for k in (9, 92):                                    # 9 m(≈9.2 m 격자) · 92 m
            fa, n = block_frac((Ar["ndci"] > -0.03) & rw, rw, k)
            fb, _ = block_frac((B["ndci"] > -0.03) & rw, rw, k)
            if n > 10:
                res["rule_block%d_pearson" % k] = float(np.corrcoef(fa, fb)[0, 1]); res["rule_block%d_n" % k] = int(n)
    # AI (모델 수면 두 비행 공통)
    if "wet" in Ar and B["wet"] is not None:
        aw = (Ar["wet"] > 0.5) & (B["wet"] > 0.5) & np.isfinite(Ar["prob"]) & np.isfinite(B["prob"])
        res["ai_water_px"] = int(aw.sum())
        if aw.sum() > 1000:
            x, y = Ar["prob"][aw], B["prob"][aw]
            ta, tb = x > A["tau"], y > B["tau"]
            res.update(prob_spearman=spearman(x, y), ai_algae_a=float(ta.mean()), ai_algae_b=float(tb.mean()),
                       ai_iou=iou(ta, tb), ai_agree=float((ta == tb).mean()), tau=[A["tau"], B["tau"]])
            for k in (9, 92):
                fa, n = block_frac((Ar["prob"] > A["tau"]) & aw, aw, k)
                fb, _ = block_frac((B["prob"] > B["tau"]) & aw, aw, k)
                if n > 10:
                    res["ai_block%d_pearson" % k] = float(np.corrcoef(fa, fb)[0, 1]); res["ai_block%d_n" % k] = int(n)
    json.dump(res, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for k, v in res.items():
        print(k, v)
    if a.png:
        import matplotlib; matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["font.family"] = "Malgun Gothic"; plt.rcParams["axes.unicode_minus"] = False
        fig, ax = plt.subplots(2, 2, figsize=(14, 10))
        for j, (lab, D) in enumerate((("A " + os.path.basename(os.path.dirname(a.a)), Ar), ("B " + os.path.basename(os.path.dirname(a.b)), B))):
            ax[0, j].imshow(np.where(rw, D["ndci"], np.nan), cmap="RdYlGn_r", vmin=-0.15, vmax=0.3)
            ax[0, j].set_title("%s NDCI (공통 물)" % lab)
            if "ai_water_px" in res:
                ax[1, j].imshow(np.where(aw, D["prob"], np.nan), cmap="magma", vmin=0, vmax=1)
                ax[1, j].set_title("%s AI 확률 (공통 수면)" % lab)
        for x in ax.ravel(): x.axis("off")
        plt.tight_layout(); plt.savefig(a.png, dpi=80)


if __name__ == "__main__":
    main()
