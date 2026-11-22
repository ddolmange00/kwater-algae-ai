# -*- coding: utf-8 -*-
"""왜 딥러닝이 NDCI 를 못 넘는가 — 원인 규명.

    python src/analysis/why_ndci_wins.py

가설
----
H1  **이진화가 정보를 버린다.** NDCI 는 연속값이라 순위 정보가 전부 살아 있는데,
    라벨은 `NDCI>0 ∧ 상위5%` 로 잘라 0/1 이 된다. 모델은 그 이진 라벨을 배우므로
    **라벨의 AUC 가 모델의 상한**이 된다.
H2  **모델은 NDCI 를 흉내낼 뿐이다.** 모델 확률과 NDCI 의 상관이 높으면,
    딥러닝이 새 정보를 만든 게 아니라 NDCI 를 근사한 것이고 근사 오차만큼 손해다.
H3  **라벨이 실측과 어긋나 있다.** 라벨을 잘 배울수록 실측 성능이 떨어진다면
    문제는 모델이 아니라 라벨이다.

측정 (AI Hub 피코시아닌 2,489점 기준)
  · NDCI 연속값 AUC          — 상한선
  · 라벨 규칙(이진) AUC        — 모델이 도달 가능한 천장
  · 각 모델 AUC              — 실제 도달점
  · 모델 확률 ↔ NDCI 상관     — 흉내 정도
"""

import csv
import json
import os
import sys

import numpy as np
import rasterio

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW, ROOT  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "apps", "algae_labeler", "tools"))
import algae_rule  # noqa: E402

BASE = os.path.join(DERIVED, "baseline24")
CSV = os.path.join(DERIVED, "matchup", "matchup_2022.csv")
OUT = os.path.join(DERIVED, "model_scores")
RAD = 20                     # 5 m — 선행 조사 최적


def auc(s, l):
    s = np.asarray(s, float); l = np.asarray(l, bool)
    ok = np.isfinite(s); s, l = s[ok], l[ok]
    p, n = int(l.sum()), int((~l).sum())
    if p == 0 or n == 0:
        return None
    o = np.argsort(s, kind="mergesort")
    r = np.empty(s.size); r[o] = np.arange(1, s.size + 1)
    ss = s[o]; i = 0
    while i < ss.size:
        j = i
        while j + 1 < ss.size and ss[j + 1] == ss[i]:
            j += 1
        if j > i:
            r[o[i:j + 1]] = (i + 1 + j + 1) / 2.0
        i = j + 1
    return float((r[l].sum() - p * (p + 1) / 2) / (p * n))


def main():
    rows = list(csv.DictReader(open(CSV, encoding="utf-8-sig")))
    dates = sorted({r["date"] for r in rows})
    KEYS = [("ndci", "NDCI 연속값"), ("label", "라벨 규칙(이진)"),
            ("model", "구 UNet"), ("model_att", "구 AttUNet"), ("model_new", "새 파이프라인")]
    V = {k: [] for k, _ in KEYS}
    phyco = []
    corr_rows = []

    for date in dates:
        pts = [r for r in rows if r["date"] == date]
        ap = os.path.join(RAW, date, "Analysis", "All.tif")
        d = os.path.join(BASE, date)
        if not (os.path.isfile(ap) and os.path.isdir(d)):
            continue
        with rasterio.open(ap) as s:
            H, W = s.height, s.width
            inv = ~s.transform

        def f16(name):
            p = os.path.join(d, f"{name}.f16")
            if not os.path.isfile(p):
                return None
            a = np.memmap(p, dtype=np.float16, mode="r")
            return a.reshape(H, W) if a.size == H * W else None

        arr = {k: f16(k) for k in ("ndci", "model", "model_att", "model_new")}
        wt = None
        wp = os.path.join(d, "water.png")
        if os.path.isfile(wp):
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = None
            wt = np.asarray(Image.open(wp).convert("L")) > 127

        # 라벨 규칙을 All.tif 에 그대로 적용 — NDCI>0 ∧ 그날 물 영역 상위 5%
        lab = None
        if arr["ndci"] is not None and wt is not None:
            nd = np.asarray(arr["ndci"], np.float32)
            v = nd[wt]; v = v[np.isfinite(v)]
            if v.size:
                t = max(float(np.percentile(v, 95)), 0.0)
                lab = algae_rule.algae_mask(np.nan_to_num(nd, nan=-1), wt, t).astype(np.float32)

        # 모델 확률 ↔ NDCI 상관 (물 영역 표본)
        if arr["ndci"] is not None and wt is not None:
            idx = np.flatnonzero(wt.ravel())
            if idx.size > 200000:
                idx = np.random.default_rng(0).choice(idx, 200000, replace=False)
            nd_s = np.asarray(arr["ndci"], np.float32).ravel()[idx]
            row = {"촬영일": date}
            for k in ("model", "model_att", "model_new"):
                if arr[k] is None:
                    continue
                m_s = np.asarray(arr[k], np.float32).ravel()[idx]
                ok = np.isfinite(nd_s) & np.isfinite(m_s)
                if ok.sum() > 1000:
                    row[k] = round(float(np.corrcoef(nd_s[ok], m_s[ok])[0, 1]), 4)
            corr_rows.append(row)

        for r in pts:
            try:
                lon, lat = float(r["lon"]), float(r["lat"])
                ph = float(r["phyco"])
            except (ValueError, KeyError):
                continue
            c, rr = inv * (lon, lat)
            x, y = int(round(c)), int(round(rr))
            if not (0 <= x < W and 0 <= y < H):
                continue
            phyco.append(ph)
            y0, y1 = max(0, y - RAD), min(H, y + RAD + 1)
            x0, x1 = max(0, x - RAD), min(W, x + RAD + 1)
            for k, _ in KEYS:
                src = lab if k == "label" else arr.get(k)
                v = np.nan
                if src is not None:
                    w = np.asarray(src[y0:y1, x0:x1], np.float32)
                    w = w[np.isfinite(w)]
                    if w.size:
                        v = float(w.mean())
                V[k].append(v)
        print(f"  {date} 처리", flush=True)

    phyco = np.array(phyco)
    print(f"\n총 {phyco.size:,}점")
    res = {"n": int(phyco.size)}

    for q in (10, 20):
        t = np.percentile(phyco, 100 - q)
        l = phyco >= t
        print(f"\n── 피코시아닌 상위 {q}% (양성 {int(l.sum())}점) ──")
        print(f"{'':<18}{'AUC':>8}")
        blk = {}
        for k, name in KEYS:
            a = auc(V[k], l) if V[k] else None
            blk[name] = round(a, 4) if a else None
            print(f"{name:<18}{a:8.4f}" if a else f"{name:<18}{'—':>8}")
        res[f"상위{q}%"] = blk

    if corr_rows:
        print(f"\n── 모델 확률 ↔ NDCI 상관 (물 영역) ──")
        print(f"{'촬영일':>10}{'구UNet':>10}{'구AttUNet':>11}{'새파이프':>10}")
        for r in corr_rows:
            print(f"{r['촬영일']:>10}{r.get('model',float('nan')):10.3f}"
                  f"{r.get('model_att',float('nan')):11.3f}{r.get('model_new',float('nan')):10.3f}")
        for k, nm in (("model", "구 UNet"), ("model_att", "구 AttUNet"), ("model_new", "새 파이프라인")):
            v = [r[k] for r in corr_rows if k in r]
            if v:
                print(f"  {nm} 중앙 상관 {np.median(v):+.3f}")
        res["NDCI상관"] = corr_rows

    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, "why_ndci_wins.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"\n→ {OUT}/why_ndci_wins.json")


if __name__ == "__main__":
    main()
