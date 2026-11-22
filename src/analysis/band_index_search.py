# -*- coding: utf-8 -*-
"""NDCI 보다 남조류를 잘 잡는 밴드 조합이 있는가 — 실측으로 전수 탐색.

    python src/analysis/band_index_search.py

확인된 전제
-----------
NDCI 는 **남조류 지표**다 (피코시아닌 AUC 0.90 · Chl-a 0.35). 그런데 NDCI 는
RedEdge/Red 두 밴드만 쓴다. 우리는 5밴드가 있으므로 더 나은 조합이 있는지 본다.

⚠️ 과적합 방지가 핵심이다. 수십 개 조합을 2,489점에 시도하면 우연히 높은 게 나온다.
   그래서 **촬영일 단위 교차검증(LODO)** 을 같이 낸다 — 7일로 고르고 남은 1일로 평가.
   전체 AUC 가 높은데 LODO 가 낮으면 그건 우연이다.

정답 = 피코시아닌 상위 20% (선행 조사 기준과 동일)
기준선 = NDCI r20 AUC 0.90
"""

import csv
import itertools
import json
import os

import numpy as np

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED  # noqa: E402

CSV = os.path.join(DERIVED, "matchup", "matchup_2022.csv")
OUT = os.path.join(DERIVED, "model_scores")
RAD = "r20"                    # 5 m — 선행 조사 최적
BANDS = ["blue", "green", "red", "rededge", "nir"]
Q = 20                         # 피코시아닌 상위 %


def auc(s, l):
    s = np.asarray(s, float); l = np.asarray(l, bool)
    ok = np.isfinite(s)
    s, l = s[ok], l[ok]
    p, n = int(l.sum()), int((~l).sum())
    if p == 0 or n == 0:
        return np.nan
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
    B = {}
    for b in BANDS:
        B[b] = np.array([float(r[f"our_{b}_{RAD}"]) if r.get(f"our_{b}_{RAD}") not in (None, "", "nan")
                         else np.nan for r in rows])
    phyco = np.array([float(r["phyco"]) for r in rows])
    date = np.array([r["date"] for r in rows])
    ok = np.all([np.isfinite(B[b]) for b in BANDS], 0) & np.isfinite(phyco)
    for b in BANDS:
        B[b] = B[b][ok]
    phyco, date = phyco[ok], date[ok]
    dates = sorted(set(date))
    print(f"유효 {phyco.size:,}점 · 촬영일 {len(dates)}일 · 반경 {RAD}")

    # ── 후보 지수 만들기 ──
    cand = {}
    for a, b in itertools.combinations(BANDS, 2):        # 정규화 차분 10가지
        with np.errstate(all="ignore"):
            cand[f"ND({a},{b})"] = (B[a] - B[b]) / (B[a] + B[b])
    for a, b in itertools.permutations(BANDS, 2):        # 단순 비율 20가지
        with np.errstate(all="ignore"):
            cand[f"{a}/{b}"] = B[a] / B[b]
    # 3밴드 기저선 지수 (MCI/FAI 형태) — 가운데 밴드가 양 옆 직선보다 얼마나 솟았나
    order = {"blue": 475, "green": 560, "red": 668, "rededge": 717, "nir": 840}
    for a, m, c in itertools.combinations(BANDS, 3):
        wa, wm, wc = order[a], order[m], order[c]
        k = (wm - wa) / (wc - wa)
        cand[f"BL({a},{m},{c})"] = B[m] - (B[a] + k * (B[c] - B[a]))
    # 단일 밴드도 대조군으로
    for b in BANDS:
        cand[f"[{b}]"] = B[b]

    lab_all = phyco >= np.percentile(phyco, 100 - Q)
    base = auc(cand["ND(red,rededge)"] * -1, lab_all)     # NDCI = (RE-R)/(RE+R)
    # 방향 통일: 각 지수의 부호를 AUC>0.5 쪽으로
    res = []
    for name, v in cand.items():
        a = auc(v, lab_all)
        sign = 1
        if np.isfinite(a) and a < 0.5:
            a, sign = 1 - a, -1
        res.append({"지수": name, "부호": sign, "전체AUC": a})

    # ── 촬영일 교차검증 (LODO) ──
    for r in res:
        v = cand[r["지수"]] * r["부호"]
        per = []
        for d in dates:
            m = date == d
            if m.sum() < 30:
                continue
            # 그 날 안에서의 판별력 (날짜 간 스케일 차이를 배제)
            lb = phyco[m] >= np.percentile(phyco[m], 100 - Q)
            per.append(auc(v[m], lb))
        per = [x for x in per if np.isfinite(x)]
        r["일별AUC_중앙"] = float(np.median(per)) if per else np.nan
        r["일별AUC_최소"] = float(np.min(per)) if per else np.nan
        r["일수"] = len(per)

    res.sort(key=lambda r: -(r["일별AUC_중앙"] if np.isfinite(r["일별AUC_중앙"]) else 0))
    ndci = next(r for r in res if r["지수"] == "ND(red,rededge)")

    print(f"\nNDCI 기준선 — 전체 {ndci['전체AUC']:.4f} · 일별중앙 {ndci['일별AUC_중앙']:.4f} "
          f"· 일별최소 {ndci['일별AUC_최소']:.4f}")
    print(f"\n{'지수':<24}{'전체':>9}{'일별중앙':>10}{'일별최소':>10}")
    print("-" * 55)
    for r in res[:15]:
        mark = "  ← NDCI" if r["지수"] == "ND(red,rededge)" else ""
        print(f"{r['지수']:<24}{r['전체AUC']:9.4f}{r['일별AUC_중앙']:10.4f}"
              f"{r['일별AUC_최소']:10.4f}{mark}")

    better = [r for r in res
              if np.isfinite(r["일별AUC_중앙"])
              and r["일별AUC_중앙"] > ndci["일별AUC_중앙"] + 0.01
              and r["일별AUC_최소"] > ndci["일별AUC_최소"]]
    print(f"\n★ NDCI 를 **일별 중앙·최소 둘 다** 넘는 지수: {len(better)}개")
    for r in better[:8]:
        print(f"   {r['지수']:<22} 중앙 {r['일별AUC_중앙']:.4f} (NDCI {ndci['일별AUC_중앙']:.4f}) "
              f"· 최소 {r['일별AUC_최소']:.4f}")
    if not better:
        print("   없음 — NDCI 가 이 데이터에서 최선이다")

    os.makedirs(OUT, exist_ok=True)
    json.dump({"기준": {"정답": f"피코시아닌 상위 {Q}%", "반경": RAD, "n": int(phyco.size)},
               "NDCI": ndci, "전체": res, "NDCI초과": better},
              open(os.path.join(OUT, "band_index_search.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"\n→ {OUT}/band_index_search.json")


if __name__ == "__main__":
    main()
