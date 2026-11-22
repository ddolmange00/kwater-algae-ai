# -*- coding: utf-8 -*-
"""AI Hub 실측으로 모델을 채점한다 — 학습과 무관한 유일한 정답.

    python src/analysis/score_vs_aihub.py

왜 이것만 공정한가
------------------
· 기관 산출물 기준 = NDCI 계열로 NDCI 를 채점 → 우리 모델은 구조적으로 못 이긴다
· 현행 규칙 라벨 기준 = 새 파이프라인이 그 라벨로 학습 → 자기 답안지로 시험
· **AI Hub 실측**은 배 타고 물 떠서 잰 값이라 셋 다 학습에 쓰지 않았다

정답 = 피코시아닌(남조류 색소) 상위 20%.
       Chl-a 가 아니라 피코시아닌인 이유 — 녹조는 남조류 대발생이고, 실측에서
       Chl-a 와 피코시아닌 상관이 0.19 로 거의 무관하다. NDCI 는 Chl-a 는 못 맞추지만
       (AUC 0.34) 피코시아닌은 맞춘다 (0.90).

입력  data/03_derived/matchup/matchup_2022.csv   (2022년 8일 · 2,489점)
      data/03_derived/baseline24/<촬영일>/{model,model_att,model_new,ndci}.f16
출력  data/03_derived/model_scores/aihub.json
"""

import csv
import json
import os
import sys

import numpy as np
import rasterio

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW  # noqa: E402

BASE = os.path.join(DERIVED, "baseline24")
CSV = os.path.join(DERIVED, "matchup", "matchup_2022.csv")
OUT = os.path.join(DERIVED, "model_scores")

LAYERS = [("model", "구 UNet"), ("model_att", "구 AttUNet"),
          ("model_new", "새 파이프라인"), ("ndci", "식② NDCI")]
RADII = [4, 20]          # 화소 반경 — r20 ≈ 5 m 가 선행 조사에서 최적
QUANTS = [10, 20]        # 피코시아닌 상위 %


def auc(score, label):
    s = np.asarray(score, float); l = np.asarray(label, bool)
    ok = np.isfinite(s)
    s, l = s[ok], l[ok]
    p, n = int(l.sum()), int((~l).sum())
    if p == 0 or n == 0:
        return None
    o = np.argsort(s, kind="mergesort")
    r = np.empty(s.size); r[o] = np.arange(1, s.size + 1)
    ss = s[o]; i = 0
    while i < ss.size:                                  # 동점 평균순위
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
    print(f"실측 {len(rows):,}점 · 촬영일 {len(dates)}일: {', '.join(dates)}")

    vals = {f"{k}_r{r}": [] for k, _ in LAYERS for r in RADII}
    phyco, chla, dcol = [], [], []

    for date in dates:
        pts = [r for r in rows if r["date"] == date]
        ap = os.path.join(RAW, date, "Analysis", "All.tif")
        d = os.path.join(BASE, date)
        if not os.path.isfile(ap) or not os.path.isdir(d):
            print(f"  {date}: 자료 없음, 건너뜀"); continue
        with rasterio.open(ap) as s:
            H, W = s.height, s.width
            inv = ~s.transform
        arrs = {}
        for key, _ in LAYERS:
            p = os.path.join(d, f"{key}.f16")
            if os.path.isfile(p):
                a = np.memmap(p, dtype=np.float16, mode="r")
                if a.size == H * W:
                    arrs[key] = a.reshape(H, W)
        if not arrs:
            print(f"  {date}: 레이어 없음, 건너뜀"); continue

        n_ok = 0
        for r in pts:
            try:
                lon, lat = float(r["lon"]), float(r["lat"])
                ph = float(r["phyco"]); ch = float(r["chla"])
            except (ValueError, KeyError):
                continue
            c, rr = inv * (lon, lat)
            x, y = int(round(c)), int(round(rr))
            if not (0 <= x < W and 0 <= y < H):
                continue
            phyco.append(ph); chla.append(ch); dcol.append(date)
            for key, _ in LAYERS:
                for rad in RADII:
                    v = np.nan
                    if key in arrs:
                        y0, y1 = max(0, y - rad), min(H, y + rad + 1)
                        x0, x1 = max(0, x - rad), min(W, x + rad + 1)
                        w = np.asarray(arrs[key][y0:y1, x0:x1], np.float32)
                        w = w[np.isfinite(w)]
                        if w.size:
                            v = float(w.mean())
                    vals[f"{key}_r{rad}"].append(v)
            n_ok += 1
        print(f"  {date}: {n_ok}/{len(pts)}점 추출 · 레이어 {len(arrs)}개", flush=True)

    phyco = np.array(phyco); chla = np.array(chla)
    if phyco.size == 0:
        sys.exit("추출된 점이 없습니다.")
    print(f"\n총 {phyco.size:,}점")

    res = {"n": int(phyco.size), "촬영일": sorted(set(dcol)), "결과": {}}
    for q in QUANTS:
        t = np.percentile(phyco, 100 - q)
        lab = phyco >= t
        print(f"\n── 정답: 피코시아닌 상위 {q}% (≥{t:.3f}) · 양성 {int(lab.sum()):,}점 ──")
        print(f"{'방법':<14} {'r4 (1m)':>10} {'r20 (5m)':>10}")
        block = {}
        for key, name in LAYERS:
            a4 = auc(vals[f"{key}_r4"], lab) if vals[f"{key}_r4"] else None
            a20 = auc(vals[f"{key}_r20"], lab) if vals[f"{key}_r20"] else None
            block[name] = {"r4": (round(a4, 4) if a4 else None),
                           "r20": (round(a20, 4) if a20 else None)}
            f = lambda v: f"{v:10.4f}" if v is not None else f"{'—':>10}"
            print(f"{name:<14}{f(a4)}{f(a20)}")
        res["결과"][f"피코시아닌 상위 {q}%"] = {"임계": round(float(t), 4),
                                        "양성점": int(lab.sum()), "AUC": block}

    # 참고 — Chl-a 기준 (선행 조사대로 NDCI 가 무너지는 축)
    t = np.percentile(chla, 90)
    lab = chla >= t
    ref = {}
    for key, name in LAYERS:
        a20 = auc(vals[f"{key}_r20"], lab) if vals[f"{key}_r20"] else None
        ref[name] = round(a20, 4) if a20 else None
    res["참고_Chl-a 상위10% AUC(r20)"] = ref
    print(f"\n(참고) Chl-a 상위 10% 기준 r20 AUC: " +
          " · ".join(f"{k} {v}" for k, v in ref.items()))

    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, "aihub.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"\n→ {OUT}/aihub.json")


if __name__ == "__main__":
    main()
