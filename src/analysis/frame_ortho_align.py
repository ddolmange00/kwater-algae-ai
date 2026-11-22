# -*- coding: utf-8 -*-
"""프레임을 기관 All.tif 에 정합한다 — 프레임 라벨을 정사영상으로 옮기기 위한 1단계.

    python src/analysis/frame_ortho_align.py --sample 20      # 촬영일당 20장으로 성공률만
    python src/analysis/frame_ortho_align.py                  # 전량

왜 이 방법인가
--------------
기관 All.tif 는 **이미 정사투영·지형보정된 상태**다. 거기에 프레임을 직접 붙이면
팀 SfM 의 평면가정 오차(~30m)가 애초에 생기지 않는다. 실측 재투영오차 0.5~1.1 m.

한계: **물만 있는 프레임은 특징점이 없어 실패한다.** 그 비율을 재는 것이 이 스크립트의 목적.

출력  data/03_derived/frame_align/<촬영일>.json
        프레임별 H(3x3, 프레임픽셀 → All.tif 픽셀) · inlier · 재투영오차
"""

import argparse
import glob
import json
import os
import sys
import time

import numpy as np
import cv2
import rasterio
from rasterio.enums import Resampling

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW, ROOT  # noqa: E402

OUT = os.path.join(DERIVED, "frame_align")
ORTHO_DIV = 2          # 정사영상을 1/2 로 읽어 매칭 (속도) — H 는 원본 좌표로 환산해 저장


def stretch8(v):
    f = np.isfinite(v)
    if not f.any():
        return np.zeros(v.shape, np.uint8)
    lo, hi = np.percentile(v[f], [2, 98])
    return np.clip((v - lo) / (hi - lo + 1e-9) * 255, 0, 255).astype(np.uint8)


def ortho_features(date, sift):
    p = os.path.join(RAW, date, "Analysis", "All.tif")
    with rasterio.open(p) as s:
        H0, W0 = s.height, s.width
        g = s.read(2, out_shape=(H0 // ORTHO_DIV, W0 // ORTHO_DIV),
                   resampling=Resampling.average).astype(np.float32)
        if s.nodata is not None:
            g[g == s.nodata] = np.nan
    m = np.isfinite(g).astype(np.uint8)
    kp, de = sift.detectAndCompute(stretch8(np.nan_to_num(g)), m)
    return kp, de, (H0, W0), g.shape


def run_date(date, sample, sift, matcher):
    t0 = time.time()
    kp_o, de_o, (H0, W0), oshape = ortho_features(date, sift)
    xs = sorted(glob.glob(os.path.join(ROOT, "data", "02_interim", date, "*_x.npy")))
    if sample and len(xs) > sample:
        step = len(xs) / sample
        xs = [xs[int(i * step)] for i in range(sample)]

    res, ok = {}, 0
    for p in xs:
        fid = os.path.basename(p)[:-6]
        x = np.load(p).astype(np.float32)
        if x.shape[0] != 5:
            x = np.moveaxis(x, -1, 0)
        # 물 비율 — 실패 원인 분석용
        with np.errstate(all="ignore"):
            wfrac = float(((x[1] - x[4]) / (x[1] + x[4] + 1e-9) > 0).mean())
        kp_f, de_f = sift.detectAndCompute(stretch8(x[1]), None)
        rec = {"물비율": round(wfrac, 3), "특징점": len(kp_f) if kp_f else 0}
        if de_f is None or len(kp_f) < 20:
            rec["상태"] = "특징점부족"; res[fid] = rec; continue
        m = matcher.knnMatch(de_f, de_o, k=2)
        good = [a for a, b in m if len(m[0]) == 2 and a.distance < 0.75 * b.distance]
        rec["매칭"] = len(good)
        if len(good) < 12:
            rec["상태"] = "매칭부족"; res[fid] = rec; continue
        src = np.float32([kp_f[g.queryIdx].pt for g in good]).reshape(-1, 1, 2)
        dst = np.float32([kp_o[g.trainIdx].pt for g in good]).reshape(-1, 1, 2)
        Hm, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
        if Hm is None or mask is None or mask.sum() < 10:
            rec["상태"] = "RANSAC실패"; res[fid] = rec; continue
        pr = cv2.perspectiveTransform(src, Hm)
        err = np.linalg.norm(pr - dst, axis=2).ravel()[mask.ravel() == 1]
        # H 를 **원본 정사영상 좌표**로 환산 (매칭은 1/ORTHO_DIV 격자에서 했다)
        S = np.diag([ORTHO_DIV, ORTHO_DIV, 1.0])
        rec.update(상태="성공", inlier=int(mask.sum()),
                   오차px=round(float(np.median(err)), 2),
                   H=(S @ Hm).tolist())
        res[fid] = rec
        ok += 1

    n = len(xs)
    summary = {"촬영일": date, "대상": n, "성공": ok,
               "성공률%": round(ok / max(n, 1) * 100, 1),
               "정사영상특징점": len(kp_o), "초": round(time.time() - t0, 1)}
    return res, summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*")
    ap.add_argument("--sample", type=int, default=0, help="촬영일당 표본 수(0=전량)")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    dates = a.dates or sorted(
        d for d in os.listdir(RAW)
        if os.path.isfile(os.path.join(RAW, d, "Analysis", "All.tif")))

    sift = cv2.SIFT_create(nfeatures=20000)
    matcher = cv2.BFMatcher()
    alls = []
    for i, d in enumerate(dates, 1):
        try:
            res, sm = run_date(d, a.sample, sift, matcher)
        except Exception as e:
            print(f"[{i}/{len(dates)}] {d} 실패: {type(e).__name__}: {e}", flush=True)
            continue
        tag = f"_s{a.sample}" if a.sample else ""
        json.dump({"summary": sm, "frames": res},
                  open(os.path.join(OUT, f"{d}{tag}.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        alls.append(sm)
        # 실패 프레임의 물 비율
        fail = [v["물비율"] for v in res.values() if v["상태"] != "성공"]
        succ = [v["물비율"] for v in res.values() if v["상태"] == "성공"]
        fm = f"{np.median(fail):.2f}" if fail else "-"
        sm_ = f"{np.median(succ):.2f}" if succ else "-"
        print(f"[{i}/{len(dates)}] {d}  성공 {sm['성공']}/{sm['대상']} "
              f"({sm['성공률%']:.0f}%)  물비율 중앙 — 성공 {sm_} · 실패 {fm}  {sm['초']}초",
              flush=True)

    if alls:
        t = sum(s["대상"] for s in alls); o = sum(s["성공"] for s in alls)
        print(f"\n전체 {o}/{t} ({o/max(t,1)*100:.1f}%) → {OUT}")


if __name__ == "__main__":
    main()
