# -*- coding: utf-8 -*-
"""Sequoia 밴드 조합으로 녹조 신호를 읽을 수 있나 — Sentinel-2 로 시험한다.

녹조 기준: S2 NDCI = (B5 705 − B4 665)/(B5 + B4)  — 녹조 반사 봉우리를 보는 지수(MicaSense 717 과 가깝다).
Sequoia 상당 밴드: B3(560)≈GRE · B4(665)≈RED · B6(740)≈REG(735) · B7(783)≈NIR(790).
질문: B3·B4·B6·B7 만으로 B5 기반 NDCI 를 재현할 수 있나? 재현되면 기존 서비스를 "변형"(지수 교체·재학습)해 쓸 길이 있다.

물 칸: SCL=6 이고 3×3 이웃도 전부 물, 구름·그림자(3,8,9,10)가 5×5 안에 없음.
지표: 장면 안 순위상관(공간), 장면 중앙값끼리 순위상관(날짜), 장면 하나씩 빼고 맞춘 선형식의 예측력(교차검증).

    python src/sequoia/s2_band_test.py --out <json>
"""
import argparse
import glob
import json
import os

import numpy as np
import rasterio
from rasterio.warp import reproject, Resampling
from scipy import ndimage
from scipy.stats import spearmanr

HERE = os.path.dirname(os.path.abspath(__file__))
S2 = os.path.join(os.path.dirname(os.path.dirname(HERE)), "data", "07_sequoia", "s2")


def load(d):
    rd = lambda b: rasterio.open(os.path.join(d, b + ".tif"))
    with rd("rededge1") as s:
        T20, crs, sh = s.transform, s.crs, s.shape
        b5 = s.read(1) * 1e-4
    out = dict(B5=b5)
    for nm, b in (("B6", "rededge2"), ("B7", "rededge3"), ("B8A", "nir08")):
        with rd(b) as s:
            out[nm] = s.read(1) * 1e-4
    for nm, b in (("B3", "green"), ("B4", "red")):
        a = np.full(sh, np.nan, np.float32)
        with rd(b) as s:
            reproject(s.read(1).astype(np.float32) * 1e-4, a, src_transform=s.transform, src_crs=crs,
                      dst_transform=T20, dst_crs=crs, resampling=Resampling.average)
        out[nm] = a
    with rd("scl") as s:
        scl = s.read(1)
    water = ndimage.minimum_filter(scl == 6, 3, mode="constant") \
        & ~ndimage.maximum_filter(np.isin(scl, [3, 8, 9, 10]), 5, mode="constant")
    ok = water & np.all([out[k] > 0 for k in out], 0)
    return {k: v[ok].astype(np.float64) for k, v in out.items()}


def feats(d):
    nd = lambda a, b: (a - b) / (a + b)
    return {
        "NDCI_740 (B6,B4) = Sequoia NDCI": nd(d["B6"], d["B4"]),
        "G/R (B3/B4)": d["B3"] / d["B4"],
        "(B7-B4)/(B7+B4)": nd(d["B7"], d["B4"]),
        "(B7-B6)/(B7+B6)": nd(d["B7"], d["B6"]),
        "B6/B3": d["B6"] / d["B3"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    scenes = []
    for d in sorted(glob.glob(os.path.join(S2, "S2*_L2A"))):
        x = load(d)
        if x["B5"].size < 200:
            print("건너뜀(물 칸 부족):", os.path.basename(d), x["B5"].size)
            continue
        x["ref"] = (x["B5"] - x["B4"]) / (x["B5"] + x["B4"])
        x["F"] = feats(x)
        x["id"] = os.path.basename(d)
        scenes.append(x)
    res = dict(scenes=[s["id"] for s in scenes], n_cells=[int(s["ref"].size) for s in scenes])
    names = list(scenes[0]["F"])
    # 1) 장면 안 공간 순위상관
    res["within_scene_spearman"] = {
        nm: [round(float(spearmanr(s["F"][nm], s["ref"]).correlation), 3) for s in scenes] for nm in names}
    # 2) 날짜 간 (장면 중앙값)
    refm = np.array([np.median(s["ref"]) for s in scenes])
    res["scene_median_ref_ndci"] = [round(float(v), 3) for v in refm]
    res["across_dates_spearman"] = {
        nm: round(float(spearmanr([np.median(s["F"][nm]) for s in scenes], refm).correlation), 3) for nm in names}
    # 3) 선형식 (log B3,B4,B6,B7) — 장면 하나씩 빼고 맞춰 그 장면 예측
    X = lambda s: np.column_stack([np.ones(s["B3"].size)] + [np.log(s[b]) for b in ("B3", "B4", "B6", "B7")])
    pred_r2, pred_sp, pred_med = [], [], []
    for i, s in enumerate(scenes):
        tr = [t for j, t in enumerate(scenes) if j != i]
        Xt = np.vstack([X(t) for t in tr])
        yt = np.concatenate([t["ref"] for t in tr])
        coef = np.linalg.lstsq(Xt, yt, rcond=None)[0]
        p = X(s) @ coef
        y = s["ref"]
        pred_r2.append(round(float(1 - np.sum((y - p) ** 2) / np.sum((y - y.mean()) ** 2)), 3))
        pred_sp.append(round(float(spearmanr(p, y).correlation), 3))
        pred_med.append(round(float(np.median(p)), 3))
    res["loso_linear_logB3B4B6B7"] = dict(r2_within_scene=pred_r2, spearman_within_scene=pred_sp,
                                          predicted_scene_median=pred_med,
                                          across_dates_spearman=round(float(spearmanr(pred_med, refm).correlation), 3),
                                          median_abs_err_scene=round(float(np.median(np.abs(np.array(pred_med) - refm))), 3))
    # 같은 조합에 B5 를 넣으면(=MicaSense 처럼 705 근처를 보면) 어떻게 되나 — 비교 기준
    json.dump(res, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
