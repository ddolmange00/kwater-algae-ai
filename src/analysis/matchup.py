# -*- coding: utf-8 -*-
"""AI Hub 실측점 ↔ 우리 All.tif 매칭.

    python src/analysis/matchup.py

기준 문서 = `문서/기획/02_과거데이터분석/매칭기준_AIHub_All.tif.md`
기준을 바꾸려면 문서를 먼저 고치고 여기를 맞춘다(반대로 하지 않는다).

핵심 설계
---------
- GSD 25.5cm · 선박 GPS 오차 3~5m(12~20px) → **단일 픽셀 금지**, 창 중앙값 사용
- 창 반경은 민감도 분석으로 결정 (1·4·10·20·40 px)
- **1차 관문** = AI Hub 밴드와 우리 밴드가 일치하는가. 통과 전엔 Chl-a 회귀로 안 넘어간다
- 점 간 거리 중앙 0.9m → 공간 자기상관. 분할은 **날짜 단위**만
"""

import json
import os
import warnings

import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import Window
from scipy.stats import spearmanr

warnings.filterwarnings("ignore")

from _paths import ASSETS, DERIVED, RAW  # noqa: E402

# 기준 문서 §1 — 날짜 차이 0일인 촬영일만
DATES = ["20220812", "20220819", "20220831", "20220916", "20220920",
         "20221005", "20221011", "20221013", "20221015"]
RADII = [1, 4, 10, 20, 40]          # 픽셀 (0.25 · 1 · 2.5 · 5 · 10 m)
R_DEFAULT = 20
BANDS = ["blue", "green", "red", "rededge", "nir"]
AI_BANDS = ["b1_blue", "b2_green", "b3_red", "b4_rededge", "b5_nir"]
OUT = os.path.join(DERIVED, "matchup")

MIN_VALID = 0.80                    # 기준 문서 §4-2
MIN_WATER = 0.80                    # §4-3
MAX_WATERTEMP = 40.0                # §4-4


def extract(src, arr_cache, lon, lat, r):
    """점 중심 반경 r 창에서 밴드별 중앙값 + 유효/물 비율."""
    row, col = src.index(lon, lat)
    h, w = src.height, src.width
    r0, r1 = max(0, row - r), min(h, row + r + 1)
    c0, c1 = max(0, col - r), min(w, col + r + 1)
    if r0 >= r1 or c0 >= c1:
        return None
    a = src.read(window=Window(c0, r0, c1 - c0, r1 - r0)).astype("float64")
    a[a == src.nodata] = np.nan
    valid = np.isfinite(a).all(0)
    if valid.mean() < MIN_VALID:
        return None
    g, n = a[1], a[4]
    with np.errstate(invalid="ignore", divide="ignore"):
        ndwi = (g - n) / (g + n)
    water = (ndwi > 0) & valid
    if water.mean() < MIN_WATER:
        return None
    med = [float(np.nanmedian(a[i][water])) for i in range(5)]
    return med, float(valid.mean()), float(water.mean())


def band_stats(df, r):
    """1차 관문 지표 — AI Hub 밴드 vs 우리 밴드."""
    out = {}
    ratios = []
    for i, b in enumerate(BANDS):
        ours, ai = df[f"our_{b}_r{r}"], df[AI_BANDS[i]]
        m = ours.notna() & ai.notna()
        if m.sum() < 30:
            continue
        rho = spearmanr(ours[m], ai[m]).correlation
        ratio = float(np.median(ours[m]) / np.median(ai[m]))
        ratios.append(ratio)
        out[b] = {"spearman": round(float(rho), 4), "ratio": round(ratio, 3),
                  "n": int(m.sum())}
    if ratios:
        out["_밴드간_배율_변동계수"] = round(float(np.std(ratios) / np.mean(ratios)), 4)
        out["_상관_0.6이상_밴드수"] = sum(1 for b in BANDS
                                      if b in out and out[b]["spearman"] >= 0.6)
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    ai = pd.read_csv(os.path.join(ASSETS, "aihub_features.csv"))
    ai["date"] = ai["date"].astype(str)
    ai = ai[(ai.site == "회남") & ai.date.isin(DATES)].copy()

    log = {"단계별_점수": {"① AI Hub 회남·날짜일치": int(len(ai))}}

    # §4-4, §4-5 실측 이상치
    n0 = len(ai)
    ai = ai[(ai.watertemp <= MAX_WATERTEMP) & (ai.chla > 0)]
    log["단계별_점수"]["② 수온≤40 · chla>0"] = int(len(ai))
    print(f"실측 이상치 제거: {n0} → {len(ai)}  (수온>40 등 {n0-len(ai)}점)")

    rows = []
    for d in DATES:
        g = ai[ai.date == d]
        tif = os.path.join(RAW, d, "Analysis", "All.tif")
        if not (len(g) and os.path.isfile(tif)):
            continue
        with rasterio.open(tif) as src:
            L, B, R, T = src.bounds
            for _, p in g.iterrows():
                if not (L <= p.lon <= R and B <= p.lat <= T):
                    continue
                rec = {"key": p.key, "date": d, "lon": p.lon, "lat": p.lat,
                       "chla": p.chla, "phyco": p.phyco, "watertemp": p.watertemp,
                       "ec": p.ec, "do": p.do, "airtemp": p.airtemp,
                       "humidity": p.humidity, "windspeed": p.windspeed,
                       "ai_ndci": p.ndci, "ai_ndwi": p.ndwi}
                for i, b in enumerate(AI_BANDS):
                    rec[b] = p[b]
                any_ok = False
                for r in RADII:
                    e = extract(src, None, p.lon, p.lat, r)
                    if e is None:
                        for i, b in enumerate(BANDS):
                            rec[f"our_{b}_r{r}"] = np.nan
                        continue
                    med, vf, wf = e
                    any_ok = True
                    for i, b in enumerate(BANDS):
                        rec[f"our_{b}_r{r}"] = med[i]
                    rec[f"valid_frac_r{r}"] = vf
                    rec[f"water_frac_r{r}"] = wf
                    bl, gr, rd, re_, ni = med
                    rec[f"our_ndci_r{r}"] = (re_ - rd) / (re_ + rd) if (re_ + rd) else np.nan
                    rec[f"our_ndwi_r{r}"] = (gr - ni) / (gr + ni) if (gr + ni) else np.nan
                if any_ok:
                    rows.append(rec)
        print(f"  {d}: 실측 {len(g)}점 → 매칭 {sum(1 for x in rows if x['date']==d)}점")

    df = pd.DataFrame(rows)
    log["단계별_점수"]["③ 영상 안 + 유효·물 필터 통과"] = int(len(df))
    df.to_csv(os.path.join(OUT, "matchup_2022.csv"), index=False, encoding="utf-8-sig")
    print(f"\n최종 매칭 {len(df):,}점 → {OUT}/matchup_2022.csv")

    # ── 1차 관문 · 창 반경 민감도 ────────────────────────────
    print("\n" + "=" * 78)
    print("1차 관문 — AI Hub 밴드 vs 우리 All.tif 밴드 (창 반경별)")
    print("=" * 78)
    sens = {}
    print(f"{'반경':>6}{'유효점':>8}" + "".join(f"{b[:6]:>9}" for b in BANDS) +
          f"{'배율CV':>9}{'ρ≥0.6':>7}")
    for r in RADII:
        s = band_stats(df, r)
        if not s:
            continue
        sens[r] = s
        n = df[f"our_blue_r{r}"].notna().sum()
        print(f"{r:>4}px{n:>8}" +
              "".join(f"{s.get(b,{}).get('spearman',float('nan')):>9.3f}" for b in BANDS) +
              f"{s['_밴드간_배율_변동계수']:>9.3f}{s['_상관_0.6이상_밴드수']:>7}")
    print("\n밴드별 중앙값 비 (우리 ÷ AIHub) — 합격 0.7~1.4")
    print(f"{'반경':>6}" + "".join(f"{b[:6]:>9}" for b in BANDS))
    for r, s in sens.items():
        print(f"{r:>4}px" + "".join(f"{s.get(b,{}).get('ratio',float('nan')):>9.2f}" for b in BANDS))

    pd.DataFrame([{"radius_px": r, **{f"{b}_rho": s.get(b, {}).get("spearman")
                                      for b in BANDS},
                   **{f"{b}_ratio": s.get(b, {}).get("ratio") for b in BANDS},
                   "ratio_cv": s["_밴드간_배율_변동계수"]}
                  for r, s in sens.items()]).to_csv(
        os.path.join(OUT, "window_sensitivity.csv"), index=False, encoding="utf-8-sig")

    # 합격 판정 (기준 문서 §5)
    best = sens.get(R_DEFAULT, {})
    verdict = {
        "기준_상관_0.6이상_4밴드": best.get("_상관_0.6이상_밴드수", 0) >= 4,
        "기준_배율_CV_0.25이하": best.get("_밴드간_배율_변동계수", 9) <= 0.25,
        "기준_배율_0.7~1.4": all(0.7 <= best.get(b, {}).get("ratio", 0) <= 1.4
                               for b in BANDS if b in best),
    }
    log["1차관문"] = {"반경_%dpx" % R_DEFAULT: best, "판정": verdict,
                    "통과": all(verdict.values())}
    print("\n" + "=" * 78)
    print(f"1차 관문 판정 (R={R_DEFAULT}px): "
          f"{'✅ 통과' if all(verdict.values()) else '❌ 불통과'}")
    for k, v in verdict.items():
        print(f"   {'✅' if v else '❌'} {k}")

    # ── 2차 · Chl-a 관계 (1차 통과 여부와 무관하게 참고값은 낸다) ──
    print("\n" + "=" * 78)
    print("2차 참고 — 지수 ↔ 실측 Chl-a Spearman (합격 ρ≥0.4)")
    print("=" * 78)
    c2 = {}
    for name, col in [("AI Hub ndci", "ai_ndci")] + \
                     [(f"우리 ndci r{r}", f"our_ndci_r{r}") for r in RADII]:
        m = df[col].notna() & df.chla.notna()
        if m.sum() < 30:
            continue
        rho = spearmanr(df[col][m], df.chla[m]).correlation
        rho_p = spearmanr(df[col][m], df.phyco[m]).correlation
        c2[name] = {"chla_rho": round(float(rho), 4), "phyco_rho": round(float(rho_p), 4),
                    "n": int(m.sum())}
        print(f"  {name:<18} chla ρ={rho:+.3f}   phyco ρ={rho_p:+.3f}   n={int(m.sum())}")
    log["2차_지수_상관"] = c2

    json.dump(log, open(os.path.join(OUT, "report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"\n보고서: {OUT}/report.json")


if __name__ == "__main__":
    main()
