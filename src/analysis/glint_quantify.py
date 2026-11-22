# -*- coding: utf-8 -*-
"""오탐(sun glint) 정량화 — 선행사업이 한 번도 측정하지 않은 축.

    python src/analysis/glint_quantify.py              # 24일 전량
    python src/analysis/glint_quantify.py 20220831

왜 이 축인가
------------
2019 보고서 §7.2 가 남긴 향후과제 1번이 *"수면 반사율(sun glint) 미고려"* 다.
그런데 **선행사업은 오탐을 측정한 적이 없다** — 품질검수 항목에도 없다.
본 과제의 두 번째 과업이 정확히 이것이므로, **우리가 처음 정량화한다.**

무엇으로 glint 를 가려내는가 — 분광 형태
----------------------------------------
정반사는 수면에서 태양광이 **거울처럼 튄 것**이라 물속 정보가 없다.
그래서 입사광 스펙트럼을 거의 그대로 반사한다 → **밴드 간 형태가 평평해진다.**

    정상 물   : Green > Red > NIR   (물이 NIR 을 강하게 흡수)
    glint     : NIR ≈ Green         (흡수 특성이 사라짐) + 전체 밝기 상승

**스컴과의 구분이 핵심이다.** 둘 다 NIR 이 오르지만 —

| | NIR/Green | NDCI |
|---|---|---|
| 스컴 (진짜 녹조) | 높음 | **높음** (RedEdge > Red) |
| **glint (오탐)** | 높음 | **≈ 0** (녹조 신호 없음) |

→ `수면이상 후보 = 물마스크 안 ∧ 밝기 상위 ∧ NIR/Green 높음`
  그 **후보 안에서** NDCI 로 `스컴 쪽`과 `glint 쪽`을 나눈다.

⚠️ **NDCI 를 후보 정의에 넣으면 안 된다** — 식②가 `NDCI>0.10` 을 양성이라 하므로
   후보를 `|NDCI|≤0.05` 로 정의하면 교집합이 **정의상 0** 이 되어 측정이 무의미해진다
   (첫 구현의 실수). NDCI 는 **분해 축**으로만 쓴다.

⚠️ 임계는 자의적일 수밖에 없다 — 그래서 **하나를 고르지 않고 민감도를 함께 낸다.**
   보고할 때는 반드시 임계와 함께 말한다.

출력  data/03_derived/glint/결과.json
"""

import argparse
import csv
import json
import os
import sys
import warnings

import cv2
import numpy as np
import rasterio
from rasterio.enums import Resampling

warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW  # noqa: E402

OUT = os.path.join(DERIVED, "glint")

# 판정 기준 — 기본값과 민감도 격자
BRIGHT_Q = 90        # 물 화소 밝기 상위 몇 %부터 '밝다'로 볼 것인가
NIR_G_HI = 0.60      # NIR/Green 이 이 위면 물의 흡수 특성이 무너진 것
NDCI_FLAT = 0.05     # |NDCI| 가 이 아래면 녹조 신호가 없다 → 후보 안에서 'glint 쪽' 분해에만 사용
SWEEP = [(85, 0.5), (90, 0.6), (95, 0.7)]   # (밝기분위, NIR/Green)


def load(date):
    ap = os.path.join(RAW, date, "Analysis")
    wp, tp = os.path.join(ap, "ndwi_b.tif"), os.path.join(ap, "All.tif")
    if not (os.path.isfile(wp) and os.path.isfile(tp)):
        return None
    with rasterio.open(wp) as s:
        w = s.read(1)
        water = np.isfinite(w) & (w > 0)
        shape = w.shape
    with rasterio.open(tp) as s:
        a = s.read(out_shape=(s.count, shape[0], shape[1]),
                   resampling=Resampling.average).astype(np.float32)
        if s.nodata is not None:
            a[a == s.nodata] = np.nan
    ga = None
    gp = os.path.join(ap, "greenalgae.tif")
    if os.path.isfile(gp):
        with rasterio.open(gp) as s:
            ga = s.read(1, out_shape=shape, resampling=Resampling.average).astype(np.float32)
            if s.nodata is not None:
                ga[ga == s.nodata] = np.nan
    return a, water, ga


def candidates(a, water, bq, ng):
    """수면이상 후보 마스크(밝고 NIR 이 뜬 곳)와 진단 지표. NDCI 는 쓰지 않는다."""
    b, g, r, re_, n = a
    with np.errstate(all="ignore"):
        bright = np.nanmean(a, axis=0)
        nir_g = n / np.where(g > 1e-6, g, np.nan)
        ndci = (re_ - r) / (re_ + r)
    ok = water & np.isfinite(bright) & np.isfinite(nir_g) & np.isfinite(ndci)
    if ok.sum() < 1000:
        return None
    thr = float(np.percentile(bright[ok], bq))
    m = ok & (bright >= thr) & (nir_g >= ng)
    # 1~2 화소 점은 잡음 — 열기로 제거
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN,
                         cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))).astype(bool)
    return m, ok, ndci, nir_g, bright, thr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    # 태양고도 (촬영 시각 기준) — capture_times.csv 의 sun_kst
    sun = {}
    cp = os.path.join(DERIVED, "capture_times.csv")
    if os.path.isfile(cp):
        with open(cp, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                try:
                    sun[row["date"]] = float(row["sun_kst"])
                except (ValueError, KeyError, TypeError):
                    pass

    dates = args.dates or sorted(
        d for d in os.listdir(RAW)
        if os.path.isfile(os.path.join(RAW, d, "Analysis", "All.tif")))
    res = []
    for i, d in enumerate(dates, 1):
        try:
            L = load(d)
        except Exception as e:
            print(f"[{i}/{len(dates)}] {d} 실패 {type(e).__name__}: {e}", flush=True)
            continue
        if L is None:
            continue
        a, water, ga = L
        out = candidates(a, water, BRIGHT_Q, NIR_G_HI)
        if out is None:
            continue
        m, ok, ndci, nir_g, bright, thr = out

        m2 = ok & (ndci > 0.10)                       # 식② 운영 판정
        flat = m & (np.abs(ndci) <= NDCI_FLAT)        # 후보 중 glint 쪽 (녹조 신호 없음)
        scum = m & (ndci > 0.10)                      # 후보 중 스컴 쪽 (녹조 신호 있음)
        rec = {
            "촬영일": d,
            "태양고도_deg": sun.get(d),
            "물 화소": int(ok.sum()),
            "수면이상 후보": {
                "화소": int(m.sum()),
                "물 대비 %": round(float(m.sum() / ok.sum() * 100), 3),
                "기준": {"밝기분위": BRIGHT_Q, "밝기임계": round(thr, 5),
                         "NIR/Green≥": NIR_G_HI},
            },
            "후보 분해": {
                "glint 쪽 (|NDCI|≤%.2f)" % NDCI_FLAT:
                    round(float(flat.sum() / max(1, m.sum()) * 100), 2),
                "스컴 쪽 (NDCI>0.10)":
                    round(float(scum.sum() / max(1, m.sum()) * 100), 2),
                "그 사이": round(float((m.sum() - flat.sum() - scum.sum())
                                       / max(1, m.sum()) * 100), 2),
            },
            # ★ 주 지표 — glint 쪽(녹조 신호 없는 밝은 수면)이 물에서 차지하는 면적
            "glint 쪽 물대비%": round(float(flat.sum() / ok.sum() * 100), 3),
            "식② 오탐": {
                # ⚠️ 아래 두 값은 식②(NDCI>0.10)로 재는 것이라 **부분적으로 순환**이다.
                #    후보 분해의 '스컴 쪽'과 첫 값은 정의상 같은 수다. 참고용으로만 본다.
                "후보 중 식②가 녹조라 한 비율%":
                    round(float((m & m2).sum() / max(1, m.sum()) * 100), 2),
                "식② 양성 중 후보 비율%":
                    round(float((m & m2).sum() / max(1, m2.sum()) * 100), 2),
                "식② 양성 물대비%": round(float(m2.sum() / ok.sum() * 100), 3),
                "★식② 양성 중 glint 쪽 비율%":
                    round(float((flat & m2).sum() / max(1, m2.sum()) * 100), 3),
            },
            "물 분광 (중앙)": {
                "NIR/Green 전체": round(float(np.nanmedian(nir_g[ok])), 4),
                "NIR/Green 후보": (round(float(np.nanmedian(nir_g[m])), 4)
                                   if m.sum() else None),
                "NDCI 전체": round(float(np.nanmedian(ndci[ok])), 4),
                "NDCI 후보": (round(float(np.nanmedian(ndci[m])), 4) if m.sum() else None),
            },
            "임계 민감도": [],
        }
        if ga is not None:
            gm = ok & np.isfinite(ga)
            if gm.sum() > 1000:
                thr_ga = float(np.percentile(ga[gm], 90))       # 기관 상위 10%
                gpos = gm & (ga >= thr_ga)
                rec["기관 상위10% 오탐"] = {
                    "후보 중 기관 상위10% 비율%":
                        round(float((m & gpos).sum() / max(1, m.sum()) * 100), 2),
                    "기관 상위10% 중 후보 비율%":
                        round(float((m & gpos).sum() / max(1, gpos.sum()) * 100), 2),
                    # ★ 순환이 아닌 지표 — 기관 산출물은 NDCI 가 아닌 5밴드 경험식 산출물이다.
                    #   녹조 신호가 없는(|NDCI|≤0.05) 밝은 수면을 기관이 '심각 상위10%'라 부르는 비율.
                    "★기관 상위10% 중 glint 쪽 비율%":
                        round(float((flat & gpos).sum() / max(1, gpos.sum()) * 100), 3),
                    "★glint 쪽 중 기관이 상위10% 라 한 비율%":
                        round(float((flat & gpos).sum() / max(1, flat.sum()) * 100), 2),
                }
        for bq, ng in SWEEP:
            o2 = candidates(a, water, bq, ng)
            if o2 is None:
                continue
            m_, ok_, nd_, _, _, _ = o2
            p2 = ok_ & (nd_ > 0.10)
            rec["임계 민감도"].append({
                "기준": [bq, ng],
                "후보 물대비%": round(float(m_.sum() / ok_.sum() * 100), 3),
                "후보 중 식②양성%": round(float((m_ & p2).sum() / max(1, m_.sum()) * 100), 2),
                "glint 쪽%": round(float((m_ & (np.abs(nd_) <= NDCI_FLAT)).sum()
                                         / max(1, m_.sum()) * 100), 2),
            })
        res.append(rec)
        gk = "glint 쪽 (|NDCI|≤%.2f)" % NDCI_FLAT
        print(f"[{i}/{len(dates)}] {d} · 태양고도 {rec['태양고도_deg']} · "
              f"후보 {rec['수면이상 후보']['물 대비 %']}% "
              f"(glint쪽 {rec['후보 분해'][gk]}% · 스컴쪽 {rec['후보 분해']['스컴 쪽 (NDCI>0.10)']}%) · "
              f"식②가 녹조라 함 {rec['식② 오탐']['후보 중 식②가 녹조라 한 비율%']}%",
              flush=True)

    if res:
        p = os.path.join(OUT, "결과.json")
        json.dump(res, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        import statistics as st
        gk = "glint 쪽 (|NDCI|≤%.2f)" % NDCI_FLAT
        c = [x["수면이상 후보"]["물 대비 %"] for x in res]
        f2 = [x["식② 오탐"]["후보 중 식②가 녹조라 한 비율%"] for x in res]
        sh = [x["식② 오탐"]["식② 양성 중 후보 비율%"] for x in res]
        gl = [x["후보 분해"][gk] for x in res]
        print("\n" + "=" * 66)
        gw = [x["glint 쪽 물대비%"] for x in res]
        print(f"수면이상 후보 면적(물 대비)  중앙 {st.median(c):.3f}%  범위 {min(c):.3f} ~ {max(c):.3f}")
        print(f"  └ 그중 glint 쪽           중앙 {st.median(gl):.2f}%  범위 {min(gl):.2f} ~ {max(gl):.2f}")
        print(f"★ glint 쪽 물 대비 면적      중앙 {st.median(gw):.3f}%  범위 {min(gw):.3f} ~ {max(gw):.3f}")
        print(f"식② 양성 중 후보 비중       중앙 {st.median(sh):.2f}%  범위 {min(sh):.2f} ~ {max(sh):.2f}")
        ko = [x["기관 상위10% 오탐"]["★기관 상위10% 중 glint 쪽 비율%"]
              for x in res if "기관 상위10% 오탐" in x]
        if ko:
            print(f"★ 기관 상위10% 중 glint 쪽  중앙 {st.median(ko):.3f}%  "
                  f"범위 {min(ko):.3f} ~ {max(ko):.3f}   ← 순환 아님(기관식 ≠ NDCI)")
        with_sun = [(x["태양고도_deg"], x["수면이상 후보"]["물 대비 %"]) for x in res
                    if x["태양고도_deg"] is not None]
        if len(with_sun) > 3:
            xs = np.array([w[0] for w in with_sun])
            ys = np.array([w[1] for w in with_sun])
            print(f"태양고도 ↔ glint 후보 면적 상관 r = {np.corrcoef(xs, ys)[0, 1]:+.3f} "
                  f"(n={len(with_sun)})")
        print("→", p)


if __name__ == "__main__":
    main()
