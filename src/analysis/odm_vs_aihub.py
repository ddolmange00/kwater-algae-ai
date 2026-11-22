# -*- coding: utf-8 -*-
"""ODM 정사영상의 NDCI 가 실측을 맞추는가 — 기관 All.tif 와 같은 잣대로.

    python src/analysis/odm_vs_aihub.py

앞선 비교에서 ODM 과 기관의 NDCI 순위 상관이 0.63 밖에 안 됐다.
둘 중 **어느 쪽이 실측에 가까운지**는 그 비교로 알 수 없다. 실측으로 직접 잰다.

정답 = AI Hub 피코시아닌 상위 10·20% (2022년 8일 중 ODM 산출이 있는 날)
기준선 = 기관 All.tif NDCI AUC 0.899 (상위 20%)
"""

import csv
import json
import os
import sys

import numpy as np
import rasterio
from rasterio.warp import transform as warp_transform

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW  # noqa: E402

ODM_DIR = os.path.join(DERIVED, "ortho_odm")
CSV = os.path.join(DERIVED, "matchup", "matchup_2022.csv")
OUT = os.path.join(DERIVED, "model_scores")
RAD_M = 5.0                      # 반경 5 m — 선행 조사 최적(선박 GPS 오차 3~5 m)

# ODM 밴드 순서 (descriptions 로 확인됨)
ODM_ORDER = ["Red", "Green", "Blue", "NIR", "Rededge"]
IDX_RED = ODM_ORDER.index("Red") + 1
IDX_RE = ODM_ORDER.index("Rededge") + 1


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


def sample(path, lons, lats, red_i, re_i, radius_m):
    """(lon,lat) 목록에서 반경 radius_m 평균 NDCI. 좌표계는 파일에 맞춰 변환."""
    with rasterio.open(path) as s:
        xs, ys = warp_transform("EPSG:4326", s.crs, list(lons), list(lats))
        px = abs(s.transform.a)
        # 도 단위 CRS 면 미터를 도로 환산
        if s.crs.to_epsg() == 4326:
            import math
            px = px * 111320 * math.cos(math.radians(float(np.mean(lats))))
        rad = max(1, int(round(radius_m / px)))
        inv = ~s.transform
        red = s.read(red_i)
        re_ = s.read(re_i)
        nod = s.nodata
        if nod is not None:
            red = np.where(red == nod, np.nan, red)
            re_ = np.where(re_ == nod, np.nan, re_)
        H, W = red.shape
        out = []
        for x, y in zip(xs, ys):
            c, r = inv * (x, y)
            ci, ri = int(round(c)), int(round(r))
            if not (0 <= ci < W and 0 <= ri < H):
                out.append(np.nan); continue
            y0, y1 = max(0, ri - rad), min(H, ri + rad + 1)
            x0, x1 = max(0, ci - rad), min(W, ci + rad + 1)
            a = red[y0:y1, x0:x1].astype(np.float32)
            b = re_[y0:y1, x0:x1].astype(np.float32)
            with np.errstate(all="ignore"):
                nd = (b - a) / (b + a)
            nd = nd[np.isfinite(nd)]
            out.append(float(nd.mean()) if nd.size else np.nan)
        return np.array(out), rad, px


def main():
    rows = list(csv.DictReader(open(CSV, encoding="utf-8-sig")))
    dates = sorted({r["date"] for r in rows})
    res = {"반경_m": RAD_M, "촬영일별": {}}
    ndci_odm, ndci_off, phyco, chla = [], [], [], []

    for date in dates:
        pts = [r for r in rows if r["date"] == date]
        odm = os.path.join(ODM_DIR, f"{date}_odm.tif")
        off = os.path.join(RAW, date, "Analysis", "All.tif")
        if not (os.path.isfile(odm) and os.path.isfile(off)):
            print(f"  {date}: 파일 없음, 건너뜀"); continue
        lons = [float(r["lon"]) for r in pts]
        lats = [float(r["lat"]) for r in pts]
        try:
            a_odm, rad_o, px_o = sample(odm, lons, lats, IDX_RED, IDX_RE, RAD_M)
            a_off, rad_f, px_f = sample(off, lons, lats, 3, 4, RAD_M)   # 기관: 3=Red 4=RedEdge
        except Exception as e:
            print(f"  {date}: 실패 {type(e).__name__}: {e}"); continue
        ph = np.array([float(r["phyco"]) for r in pts])
        ch = np.array([float(r["chla"]) for r in pts])
        ndci_odm.append(a_odm); ndci_off.append(a_off); phyco.append(ph); chla.append(ch)
        n_ok = int(np.isfinite(a_odm).sum())
        print(f"  {date}: {n_ok}/{len(pts)}점 · ODM {px_o*100:.1f}cm(r={rad_o}) · "
              f"기관 {px_f*100:.1f}cm(r={rad_f})", flush=True)
        res["촬영일별"][date] = {"점": len(pts), "유효": n_ok}

    if not phyco:
        sys.exit("추출된 점이 없습니다.")
    A = np.concatenate(ndci_odm); B = np.concatenate(ndci_off)
    P = np.concatenate(phyco); C = np.concatenate(chla)
    both = np.isfinite(A) & np.isfinite(B)
    print(f"\n두 영상 모두 유효한 점 {int(both.sum()):,} / {A.size:,}")

    from scipy.stats import spearmanr
    rs = spearmanr(A[both], B[both]).statistic
    print(f"ODM ↔ 기관 NDCI 순위상관(실측점 위) Spearman {rs:.4f}")

    print(f"\n{'정답':<22}{'ODM':>10}{'기관':>10}{'차이':>9}")
    out = {}
    for q in (10, 20):
        t = np.percentile(P[both], 100 - q)
        lab = P[both] >= t
        a1, a2 = auc(A[both], lab), auc(B[both], lab)
        out[f"피코시아닌 상위{q}%"] = {"ODM": round(a1, 4), "기관": round(a2, 4)}
        print(f"{'피코시아닌 상위 '+str(q)+'%':<22}{a1:10.4f}{a2:10.4f}{a1-a2:+9.4f}")
    t = np.percentile(C[both], 90)
    lab = C[both] >= t
    a1, a2 = auc(A[both], lab), auc(B[both], lab)
    out["Chl-a 상위10%"] = {"ODM": round(a1, 4), "기관": round(a2, 4)}
    print(f"{'Chl-a 상위 10%':<22}{a1:10.4f}{a2:10.4f}{a1-a2:+9.4f}")

    res["AUC"] = out
    res["ODM_기관_Spearman"] = round(float(rs), 4)
    res["n"] = int(both.sum())
    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, "odm_vs_aihub.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"\n→ {OUT}/odm_vs_aihub.json")


if __name__ == "__main__":
    main()
