# -*- coding: utf-8 -*-
"""NDCI 는 클로로필-a 를 보는가, 남조류(피코시아닌)를 보는가.

    python src/analysis/pigment_partial.py

왜 이 분석이 필요한가
---------------------
NDCI 가 Chl-a 와도, 피코시아닌과도 양의 상관을 보인다. 그런데 Chl-a 와 피코시아닌
자체가 서로 붙어 있어서(날짜 안 상관 +0.54), 겉보기 상관만으로는 **어느 쪽이 진짜인지**
구분되지 않는다.

**편상관(partial correlation)** 으로 가른다 — 한쪽을 통제한 뒤에도 관계가 남는지 본다.
순위(Spearman) 기반으로 계산한다: 각 변수를 순위로 바꾸고, 통제변수 순위로 선형회귀한
**잔차끼리** 상관을 낸다.

날짜를 섞으면 안 되는 이유
--------------------------
촬영일마다 조도·수위·조류 상태가 다르다. 날짜를 섞어 계산하면 그 "날짜 간 차이"가
상관으로 둔갑한다. 그래서 **촬영일별로 따로 계산한 뒤 분포**를 본다.

출력 읽는 법
------------
`NDCI~phyco | chla`  가 살아남고
`NDCI~chla  | phyco` 가 0 이 되면
→ NDCI 의 Chl-a 상관은 **남조류를 경유한 간접 효과**라는 뜻이다.
"""

import os

import numpy as np
import pandas as pd
from scipy.stats import rankdata, spearmanr

from _paths import ASSETS  # noqa: E402

SRC = os.path.join(ASSETS, "aihub_features.csv")
MIN_N = 30      # 촬영일당 최소 표본
DEGEN_RHO = 0.999  # 이 이상이면 두 컬럼이 사실상 같은 값 → 원본 결함으로 보고 제외


def _resid(y: np.ndarray, x: np.ndarray) -> np.ndarray:
    """y 를 x 로 선형회귀한 잔차 (절편 포함)."""
    design = np.c_[np.ones(len(x)), x]
    beta, *_ = np.linalg.lstsq(design, y, rcond=None)
    return y - design @ beta


def partial_spearman(g: pd.DataFrame, x: str, y: str, z: str) -> float:
    """z 를 통제한 x~y 의 순위 기반 편상관."""
    r = {c: rankdata(g[c].to_numpy()) for c in (x, y, z)}
    a, b = _resid(r[x], r[z]), _resid(r[y], r[z])
    if a.std() < 1e-9 or b.std() < 1e-9:      # 통제변수가 사실상 상수인 날
        return np.nan
    return float(np.corrcoef(a, b)[0, 1])


def main() -> None:
    d = pd.read_csv(SRC, encoding="utf-8-sig").dropna(subset=["ndci", "chla", "phyco"])

    rows, dropped = [], []
    for (site, date), g in d.groupby(["site", "date"]):
        if len(g) < MIN_N:
            continue
        # 원본 결함 가드 — phyco 컬럼에 chla 값이 그대로 복사된 촬영일이 실재한다
        # (서화천 20220807: 374점 전부 phyco == chla, 비율 std = 0)
        rho_pc = spearmanr(g["phyco"], g["chla"]).correlation
        if rho_pc >= DEGEN_RHO:
            dropped.append((site, date, len(g), rho_pc))
            continue
        rows.append({
            "site": site, "date": date, "n": len(g),
            "nd_ph":      spearmanr(g["ndci"], g["phyco"]).correlation,
            "nd_ph_ctlC": partial_spearman(g, "ndci", "phyco", "chla"),
            "nd_ch":      spearmanr(g["ndci"], g["chla"]).correlation,
            "nd_ch_ctlP": partial_spearman(g, "ndci", "chla", "phyco"),
            "ph_ch":      spearmanr(g["phyco"], g["chla"]).correlation,
        })
    r = pd.DataFrame(rows)

    print("=" * 78)
    print(f"NDCI 가 보는 것 — 촬영일별 편상관  (출처 {os.path.basename(SRC)})")
    print(f"표본 {len(d):,}점 · 사용 촬영일 {len(r)}일 · 일당 최소 {MIN_N}점")
    if dropped:
        print()
        print("⚠️  원본 결함으로 제외한 촬영일 — phyco 가 chla 와 사실상 동일:")
        for site, date, n, rho in dropped:
            print(f"      {site} {date}  n={n}  phyco~chla ρ={rho:.4f}")
        print("    → AI Hub 원본에서 컬럼이 복사된 것으로 보인다. 원본 재확인 필요.")
    print("=" * 78)
    print(f"{'':<38}{'중앙값':>9}{'최소':>9}{'양수인 날':>12}")
    print("-" * 78)
    for col, label in [
        ("nd_ph",      "NDCI ~ 피코시아닌  (그냥)"),
        ("nd_ph_ctlC", "NDCI ~ 피코시아닌  · Chl-a 통제"),
        ("nd_ch",      "NDCI ~ Chl-a       (그냥)"),
        ("nd_ch_ctlP", "NDCI ~ Chl-a       · 피코시아닌 통제"),
        ("ph_ch",      "피코시아닌 ~ Chl-a  (참고)"),
    ]:
        a = r[col].dropna().to_numpy()
        print(f"{label:<38}{np.median(a):>+9.3f}{a.min():>+9.3f}"
              f"{f'{(a > 0).sum()}/{len(a)}':>12}")

    print("-" * 78)
    print("판정 : Chl-a 를 통제해도 피코시아닌 상관이 남고,")
    print("       피코시아닌을 통제하면 Chl-a 상관이 0 으로 무너지면")
    print("       → NDCI 의 Chl-a 상관은 남조류를 경유한 간접 효과다.")
    print()
    print("촬영일별 상세")
    print(r.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
