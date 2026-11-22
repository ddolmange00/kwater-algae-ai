# -*- coding: utf-8 -*-
"""Sequoia 밴드 → MicaSense 밴드 변환식 (RedEdge 735→717, NIR 790→842) — Sentinel-2 로 맞춘다.

왜
    기존 서비스(규칙식·AI)는 MicaSense RedEdge 717 nm·NIR 842 nm 값에 맞춰져 있다. 같은 녹조 물이라도 735 nm 로 재면
    NDCI 가 음수로 나와 "녹조 없음"이 된다. Sequoia 가 가진 네 밴드로 717·842 nm 값을 추정해 넣는다.

학습 자료 (Sentinel-2, 현장 2.2×1.6 km 창, 20 m)
    입력(Sequoia 상당): g = B3/B4 (560/665) · e = B6/B4 (740/665) · n = B7/B4 (783/665)
    목표: RE717 = B5 + (717−705)/(740−705)·(B6 − B5)   ← **가정**(위성에 717 밴드가 없다. 705·740 사이 선형보간)
          NIR842 = B8 (842 nm, 10 m → 20 m 평균)
    식:   log(목표/B4) = a + b·log g + c·log e + d·log n   (계수 4개 — 장면별 편차를 외우지 않게 적게 둔다)
    물(SCL 6, 3×3 내부)·육지(SCL 4·5) 따로. 구름·그림자(3,8,9,10) 5×5 이웃 제외.
    --exclude 로 시험 날짜를 학습에서 뺀다 (기본 20261015 — 같은 시각 드론 시험용).

검증: 장면 하나씩 빼고 맞춰 그 장면 예측 — 물 NDCI717 의 장면 중앙값 오차·녹조 날(705 지수 > 0.1) 구분.

    python src/sequoia/fit_band_map.py --out src/sequoia/band_map.json
"""
import argparse
import glob
import json
import os

import numpy as np
import rasterio
from rasterio.warp import reproject, Resampling
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
S2 = os.path.join(os.path.dirname(os.path.dirname(HERE)), "data", "07_sequoia", "s2")
W717 = (717.0 - 705.0) / (740.0 - 705.0)


def load(d):
    rd = lambda b: rasterio.open(os.path.join(d, b + ".tif"))
    with rd("rededge1") as s:
        T20, crs, sh = s.transform, s.crs, s.shape
        x = dict(B5=s.read(1) * 1e-4)
    for nm, b in (("B6", "rededge2"), ("B7", "rededge3")):
        with rd(b) as s:
            x[nm] = s.read(1) * 1e-4
    for nm, b in (("B3", "green"), ("B4", "red"), ("B8", "nir")):
        a = np.full(sh, np.nan, np.float32)
        with rd(b) as s:
            reproject(s.read(1).astype(np.float32) * 1e-4, a, src_transform=s.transform, src_crs=crs,
                      dst_transform=T20, dst_crs=crs, resampling=Resampling.average)
        x[nm] = a
    with rd("scl") as s:
        scl = s.read(1)
    clean = ~ndimage.maximum_filter(np.isin(scl, [3, 8, 9, 10]), 5, mode="constant")
    pos = np.all([x[k] > 0 for k in x], 0)
    masks = dict(water=ndimage.minimum_filter(scl == 6, 3, mode="constant") & clean & pos,
                 land=np.isin(scl, [4, 5]) & clean & pos)
    out = {}
    for c, m in masks.items():
        v = {k: x[k][m].astype(np.float64) for k in x}
        v["RE717"] = v["B5"] + W717 * (v["B6"] - v["B5"])
        out[c] = v
    return out


def design(v):
    return np.column_stack([np.ones(v["B4"].size), np.log(v["B3"] / v["B4"]),
                            np.log(v["B6"] / v["B4"]), np.log(v["B7"] / v["B4"])])


def target(v, t):
    return np.log((v["RE717"] if t == "RE717" else v["B8"]) / v["B4"])


def fit(scenes, cls, t):
    X = np.vstack([design(s[cls]) for s in scenes])
    y = np.concatenate([target(s[cls], t) for s in scenes])
    return np.linalg.lstsq(X, y, rcond=None)[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--exclude", nargs="*", default=["20261015"])
    a = ap.parse_args()
    allsc = []
    for d in sorted(glob.glob(os.path.join(S2, "S2*_L2A"))):
        sc = load(d)
        sc["id"] = os.path.basename(d)
        sc["date"] = sc["id"].split("_")[2]
        if sc["water"]["B4"].size < 200:
            continue
        allsc.append(sc)
    train = [s for s in allsc if s["date"] not in a.exclude]
    res = dict(target_note="RE717 = B5 + %.3f·(B6−B5) — 위성에 717 nm 가 없어 705·740 선형보간으로 둔 가정" % W717,
               features="log(B3/B4), log(B6/B4), log(B7/B4) = Sequoia log(G/R), log(REG/R), log(NIR/R)",
               train=[s["id"] for s in train], excluded=a.exclude, coef={})
    for cls in ("water", "land"):
        res["coef"][cls] = {t: fit(train, cls, t).tolist() for t in ("RE717", "NIR842")}
    # 장면 하나씩 빼기 (학습 장면 안에서)
    nd = lambda a_, b_: (a_ - b_) / (a_ + b_)
    rows = []
    for i, s in enumerate(train):
        tr = [t for j, t in enumerate(train) if j != i]
        c = fit(tr, "water", "RE717")
        v = s["water"]
        p = np.exp(design(v) @ c)                       # RE717/B4 예측
        nd_p, nd_t = nd(p, 1.0), nd(v["RE717"] / v["B4"], 1.0)
        nd_735 = nd(v["B6"] / v["B4"], 1.0)
        rows.append(dict(scene=s["id"], ndci705=float(np.median(nd(v["B5"], v["B4"]))),
                         ndci717_target=float(np.median(nd_t)), ndci717_pred=float(np.median(nd_p)),
                         ndci740_raw=float(np.median(nd_735)),
                         pixel_mae=float(np.median(np.abs(nd_p - nd_t)))))
    res["loso_water"] = rows
    err = np.array([r["ndci717_pred"] - r["ndci717_target"] for r in rows])
    res["loso_scene_median_abs_err"] = float(np.median(np.abs(err)))
    # 시험 날짜(학습 제외)에 대한 예측
    test = []
    for s in allsc:
        if s["date"] in a.exclude:
            v = s["water"]
            p = np.exp(design(v) @ np.array(res["coef"]["water"]["RE717"]))
            test.append(dict(scene=s["id"], ndci705=float(np.median(nd(v["B5"], v["B4"]))),
                             ndci717_target=float(np.median(nd(v["RE717"] / v["B4"], 1.0))),
                             ndci717_pred=float(np.median(nd(p, 1.0)))))
    res["held_out_dates"] = test
    json.dump(res, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for r in rows + test:
        print("%-28s 705 %+.3f  717목표 %+.3f  717예측 %+.3f  (740 그대로 %+.3f)" % (
            r["scene"], r["ndci705"], r["ndci717_target"], r["ndci717_pred"], r.get("ndci740_raw", np.nan)))
    print("장면 중앙값 오차(빼고 맞춤):", round(res["loso_scene_median_abs_err"], 3))
    print(json.dumps(res["coef"], indent=1))


if __name__ == "__main__":
    main()
