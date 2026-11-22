# -*- coding: utf-8 -*-
"""식① 회남 14항 로그식 역추적 — 왜 이 식이 이렇게 생겼고, 왜 무너지는가.

    python src/analysis/formula_forensics.py            # 전체
    python src/analysis/formula_forensics.py --dates 20220831 20230904

무엇을 밝히는가
---------------
K-water 운영 시스템에 741번으로 등록된 회남 알고리즘은 **14개 항의 로그 다중회귀**다.
"왜 이 변수들인가 · 왜 이 계수인가 · 이 식이 믿을 만한가"를 원문과 우리 데이터로 판정한다.

  ① 계보 대조   2019 보고서 표5-8 의 8지점 계수와 회남 계수를 나란히 → 회남은 어디서 왔나
  ② 설계 구조   14개 변수의 상호 종속성 (상관·VIF·조건수) → 회귀가 성립하는 설계인가
  ③ 지수 증폭   식이 exp(선형결합) 이라 선형부 오차가 몇 배로 커지는가
  ④ 항 기여도   어느 항이 결과를 지배하는가 (계수 × 변수 산포)
  ⑤ 재적합      같은 구조를 우리 실측(AI Hub)으로 다시 적합하면 계수가 안정적인가

출력  data/03_derived/formula_forensics/결과.json  +  표준출력 요약
"""

import argparse
import json
import math
import os
import re
import sys
import warnings

import numpy as np
import rasterio
from rasterio.enums import Resampling

warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW, ROOT  # noqa: E402

OUT = os.path.join(DERIVED, "formula_forensics")
REPORT_2019 = os.path.join(
    ROOT, "문서", "참고자료", "2019_무인항공모니터링", "본문_텍스트",
    "05_알고리즘개선_녹조분포도.txt")
HONAM_TXT = os.path.join(
    ROOT, "문서", "참고자료", "K-water_제공", "녹조분석 알고리즘(회남).txt")

# 14개 항의 이름 — 표 5-8 의 행 순서와 같다
TERMS = ["상수항", "log(Blue)", "log(Red)", "log(Green)", "log(RedEdge)", "log(Near.IR)",
         "NDVI", "NDRE", "GNDVI", "GRVI", "NDBE", "FR", "FB", "FG"]


# ── ① 원문에서 계수 뽑기 ────────────────────────────────────────────────
def parse_honam():
    """K-water 제공 회남 식 원문에서 14개 계수를 순서대로 뽑는다.

    원문은 `계수 * log(밴드)` / `계수 * ((nir - red) / (nir + red))` 형태라
    항마다 정규식을 따로 걸어 **이름과 계수를 짝지어** 읽는다(순서 가정 금지).
    """
    s = open(HONAM_TXT, encoding="utf-8").read()
    body = s[s.index("^"):]
    num = r"\(?(-?\d+\.?\d*)\)?"
    pats = {
        "log(Blue)":    rf"{num}\s*\*\s*log\(blue\)",
        "log(Red)":     rf"{num}\s*\*\s*log\(red\)",
        "log(Green)":   rf"{num}\s*\*\s*log\(green\)",
        "log(RedEdge)": rf"{num}\s*\*\s*log\(rededge\)",
        "log(Near.IR)": rf"{num}\s*\*\s*log\(nir\)",
        "NDVI":  rf"{num}\s*\*\s*\(\(nir - red\) / \(nir \+ red\)\)",
        "NDRE":  rf"{num}\s*\*\s*\(\(nir - rededge\) / \(nir \+ rededge\)\)",
        "GNDVI": rf"{num}\s*\*\s*\(\(nir - green\) / \(nir \+ green\)\)",
        "GRVI":  rf"{num}\s*\*\s*\(nir / green\)",
        "NDBE":  rf"{num}\s*\*\s*\(\(nir - blue\) / \(nir \+ blue\)\)",
        "FB":    rf"{num}\s*\*\s*\(blue / \(blue \+ red \+ green \+ nir\)\)",
        "FR":    rf"{num}\s*\*\s*\(red / \(blue \+ red \+ green \+ nir\)\)",
        "FG":    rf"{num}\s*\*\s*\(green / \(blue \+ red \+ green \+ nir\)\)",
    }
    co = {}
    for k, p in pats.items():
        m = re.search(p, body)
        if not m:
            raise RuntimeError(f"회남 원문에서 항을 못 찾음: {k}")
        co[k] = float(m.group(1))
    m = re.search(r"\^\s*\(\s*(-?\d+\.?\d*)", body)
    co["상수항"] = float(m.group(1))
    return co


SITES = ["신천합류(SC)", "강정고령(KJ)", "사문진교(SM)", "고령교(GR)",
         "용소천합류(YS)", "대청댐(DC)", "충주댐(CJ)", "보현산(BH)"]

# ── 표 5-8 전량 (8지점 × 14계수 + R²) ────────────────────────────────────
# 출처 = 2019 보고서 PDF **p129(문서 p118) [표 5-8] 원본 판독**.
#   본문 텍스트 추출본은 열 구분이 사라져 `190.871-404.5397.384…` 로 붙어 나오고
#   그 분해가 유일하지 않다(백트래킹 시 복수해) → 텍스트 파싱은 신뢰할 수 없다.
#   따라서 **PDF 표 원본을 판독한 값을 SSOT 로 두고**, 아래 verify_table58() 이
#   각 숫자가 원문 텍스트에 실제로 등장하는지 대조해 오타를 잡는다.
TABLE58 = {
    #              SC        KJ        SM        GR        YS        DC        CJ        BH
    "상수항":      [190.871, -404.53,   97.384, -103.334,  -32.669, -187.464,   50.56,   58.724],
    "log(Blue)":   [ 91.777,  -49.86,   46.766,   -8.792,   53.193,   -2.796,   36.97,  -33.424],
    "log(Red)":    [  4.294,  -60.41,  120.078,   34.006,  -18.414,  -56.579,   51.89,   34.131],
    "log(Green)":  [-56.785,  214.23,  -28.522,   37.335,  100.927,  -91.632,  132.15,  -29.701],
    "log(RedEdge)":[ 33.618, -137.97, -157.489,  -46.769,  -55.733,  119.845,   78.59,  -35.253],
    "log(Near.IR)":[-72.293,   35.17,   19.723,  -16.509,  -79.772,   30.222, -299.24,   65.024],
    "NDVI":        [-117.014, 217.91,  216.119,  215.31,     4.217,   84.437,   88.2,    18.253],
    "NDRE":        [ 66.655, -291.56, -332.907, -112.574, -114.41,   235.48,   157.1,   -70.553],
    "GNDVI":       [-71.932,  245.52,  -88.005,    8.672,   25.973, -275.618,  110.22,  -18.848],
    "GRVI":        [ -9.462,   33.48,   -5.169,    6.509,   16.401,   -5.697,   17.66,   -4.322],
    "NDBE":        [193.247, -107.58,  126.421,  -37.664,  220.002,   31.045,  166.53,  -75.943],
    "FR":          [-382.963, 993.57, -138.993,  338.082,   93.452,  506.411,  -73.83, -133.343],
    "FB":          [-175.463, 372.54,  -20.354,   64.781,  261.297,  341.481,  171.01,  -77.091],
    "FG":          [-159.764, 144.51, -191.645,   -7.278, -279.802,  -61.103, -365.76,    8.939],
    "R2":          [  0.70,     0.65,     0.54,     0.51,     0.44,     0.291,   0.664,   0.815],
}


def verify_table58():
    """판독값이 원문 텍스트 추출본에 실제로 등장하는지 대조 — 오타 검출용.

    텍스트 추출본은 숫자가 붙어 있으므로 **문자열 포함 여부**로만 확인한다.
    (`-404.53` 은 `190.871-404.5397.384` 안에 그대로 들어 있다)
    """
    txt = open(REPORT_2019, encoding="utf-8").read()
    i = txt.find("변수신천합류")
    seg = txt[i:i + 4000] if i >= 0 else ""
    miss = []
    for term, row in TABLE58.items():
        if term == "R2":
            continue
        for site, v in zip(SITES, row):
            s = f"{v:g}"
            if s not in seg:
                miss.append(f"{term}/{site}={s}")
    return {"대조_숫자수": sum(len(r) for k, r in TABLE58.items() if k != "R2"),
            "원문미발견": miss, "통과": not miss}


def parse_2019_table58():
    """표5-8 을 {지점: {변수: 계수}} 로 돌려준다. 값 출처 = PDF 원본 판독(위 TABLE58)."""
    tab = {s: {} for s in SITES}
    for term, row in TABLE58.items():
        key = "R2" if term == "R2" else term
        for s, v in zip(SITES, row):
            tab[s][key] = v
    return tab, verify_table58()


# ── ② 설계행렬 ─────────────────────────────────────────────────────────
def design(b, g, r, re_, n):
    """14개 설명변수를 계산해 (N, 14) 행렬로. 상수항은 1."""
    s = b + r + g + n
    with np.errstate(all="ignore"):
        X = np.stack([
            np.ones_like(b),
            np.log(b), np.log(r), np.log(g), np.log(re_), np.log(n),
            (n - r) / (n + r),
            (n - re_) / (n + re_),
            (n - g) / (n + g),
            n / g,
            (n - b) / (n + b),
            r / s, b / s, g / s,
        ], axis=1)
    return X


def sample_water(date, n_max=200_000, rng=None):
    """그 촬영일의 물 화소에서 5밴드 반사율을 표본 추출."""
    ap = os.path.join(RAW, date, "Analysis")
    with rasterio.open(os.path.join(ap, "ndwi_b.tif")) as s:
        w = s.read(1)
        water = np.isfinite(w) & (w > 0)
        shape = w.shape
    with rasterio.open(os.path.join(ap, "All.tif")) as s:
        a = s.read(out_shape=(s.count, shape[0], shape[1]),
                   resampling=Resampling.average).astype(np.float64)
        if s.nodata is not None:
            a[a == s.nodata] = np.nan
    ok = water & np.all(np.isfinite(a), axis=0) & np.all(a > 0, axis=0)
    idx = np.flatnonzero(ok.ravel())
    if idx.size == 0:
        return None
    if idx.size > n_max:
        idx = (rng or np.random.default_rng(0)).choice(idx, n_max, replace=False)
    flat = a.reshape(5, -1)[:, idx]
    return flat[0], flat[1], flat[2], flat[3], flat[4]      # B G R RE NIR


def vif(X):
    """분산팽창계수 — 각 열을 나머지 열로 회귀했을 때 1/(1-R²)."""
    out = []
    for j in range(X.shape[1]):
        y = X[:, j]
        A = np.delete(X, j, axis=1)
        try:
            coef, *_ = np.linalg.lstsq(A, y, rcond=None)
            resid = y - A @ coef
            ss_res = float(resid @ resid)
            ss_tot = float(((y - y.mean()) ** 2).sum())
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 1.0
            out.append(float("inf") if r2 >= 1 - 1e-12 else 1.0 / (1.0 - r2))
        except Exception:
            out.append(float("nan"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dates", nargs="*")
    ap.add_argument("--n", type=int, default=200_000, help="촬영일당 표본 화소 수")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    rng = np.random.default_rng(0)

    res = {}

    # ── ① 계보 대조 ─────────────────────────────────────────────────
    honam = parse_honam()
    tab, chk = parse_2019_table58()
    print("=" * 78)
    print("① 계보 대조 — 회남 계수는 2019 표5-8 의 어느 지점에서 왔는가")
    print("=" * 78)
    print(f"  판독값 대조 — 원문 텍스트에서 {chk['대조_숫자수']}개 중 "
          f"{chk['대조_숫자수'] - len(chk['원문미발견'])}개 확인 "
          f"{'✅' if chk['통과'] else '❌ ' + str(chk['원문미발견'][:5])}")
    hdr = f"{'변수':<13}{'회남(741번)':>13}" + "".join(f"{s.split('(')[0]:>11}" for s in SITES)
    print(hdr)
    for t in TERMS:
        row = f"{t:<13}{honam[t]:>13.4f}"
        for s in SITES:
            v = tab[s][t]
            row += f"{v:>11.3f}" if v is not None else f"{'?':>11}"
        print(row)
    print(f"{'R²':<13}{'—':>13}" + "".join(
        f"{tab[s].get('R2'):>11.3f}" if tab[s].get("R2") is not None else f"{'?':>11}"
        for s in SITES))

    # 회남 계수와 각 지점 계수의 거리 — 값이 모두 확정된 지점만
    hv = np.array([honam[t] for t in TERMS])
    dist = {}
    for s in SITES:
        vs = [tab[s][t] for t in TERMS]
        if any(v is None for v in vs):
            continue
        sv = np.array(vs, float)
        cos = float(hv @ sv / (np.linalg.norm(hv) * np.linalg.norm(sv) + 1e-12))
        dist[s] = {"L2": float(np.linalg.norm(hv - sv)), "코사인유사도": round(cos, 4),
                   "완전일치": bool(np.allclose(hv, sv, rtol=1e-6))}
    if dist:
        near = min(dist, key=lambda k: dist[k]["L2"])
        print(f"\n  → 완전일치 지점: {[s for s in dist if dist[s]['완전일치']] or '없음'}")
        print(f"  → L2 최근접: {near} (거리 {dist[near]['L2']:.1f} · "
              f"코사인 {dist[near]['코사인유사도']:+.3f})")
        if "대청댐(DC)" in dist:
            print(f"  → 대청댐(DC): 거리 {dist['대청댐(DC)']['L2']:.1f} · "
                  f"코사인 {dist['대청댐(DC)']['코사인유사도']:+.3f}")
        print("  → 계수 부호가 지점마다 뒤집히는 변수: " + ", ".join(
            t for t in TERMS if t != "상수항"
            and len({np.sign(tab[s][t]) for s in dist}) > 1))
    else:
        near = None
    res["① 계보"] = {"회남계수": honam, "2019표5-8": tab, "파서검증": chk,
                     "지점별거리": dist, "L2최근접": near}

    # ── ②③④ 우리 데이터로 구조 진단 ────────────────────────────────
    dates = args.dates or sorted(
        d for d in os.listdir(RAW)
        if os.path.isfile(os.path.join(RAW, d, "Analysis", "All.tif")))
    per = []
    for i, d in enumerate(dates, 1):
        try:
            smp = sample_water(d, args.n, rng)
        except Exception as e:
            print(f"  [{i}/{len(dates)}] {d} 실패 {type(e).__name__}: {e}")
            continue
        if smp is None:
            continue
        b, g, r, re_, n = smp
        X = design(b, g, r, re_, n)
        ok = np.all(np.isfinite(X), axis=1)
        X = X[ok]
        if X.shape[0] < 1000:
            continue
        lin = X @ hv                                   # 지수부 선형결합
        Xs = X[:, 1:]                                  # 상수항 제외
        Xc = (Xs - Xs.mean(0)) / (Xs.std(0) + 1e-12)
        corr = np.corrcoef(Xc.T)
        off = corr[~np.eye(13, dtype=bool)]
        sv = np.linalg.svd(Xc, compute_uv=False)
        cond = float(sv[0] / sv[-1]) if sv[-1] > 0 else float("inf")
        contrib = (X * hv).std(0)                      # 항별 기여 산포
        rec = {
            "촬영일": d, "표본": int(X.shape[0]),
            "지수부(선형결합)": {"중앙": round(float(np.median(lin)), 2),
                                "표준편차": round(float(lin.std()), 2),
                                "p1": round(float(np.percentile(lin, 1)), 2),
                                "p99": round(float(np.percentile(lin, 99)), 2)},
            "설계행렬": {"조건수": round(cond, 1),
                         "상관 |ρ| 중앙": round(float(np.median(np.abs(off))), 3),
                         "상관 |ρ|>0.9 쌍 비율%": round(float((np.abs(off) > 0.9).mean() * 100), 1),
                         "VIF 최대": round(float(np.nanmax(vif(Xc))), 1)},
            "항별 기여 표준편차": {t: round(float(c), 2) for t, c in zip(TERMS, contrib)},
        }
        per.append(rec)
        print(f"  [{i}/{len(dates)}] {d} 조건수 {cond:,.0f} · "
              f"지수부 σ {lin.std():.1f} · |ρ|>0.9 {rec['설계행렬']['상관 |ρ|>0.9 쌍 비율%']}%", flush=True)
    res["② 구조진단"] = per

    if per:
        import statistics as st
        cn = [x["설계행렬"]["조건수"] for x in per]
        sd = [x["지수부(선형결합)"]["표준편차"] for x in per]
        vf = [x["설계행렬"]["VIF 최대"] for x in per]
        hi = [x["설계행렬"]["상관 |ρ|>0.9 쌍 비율%"] for x in per]
        print("\n" + "=" * 78)
        print("② 설계 구조 — 이 14변수로 회귀가 성립하는가")
        print("=" * 78)
        print(f"  조건수 중앙        {st.median(cn):,.0f}   (10 초과면 공선성 의심 · 30 초과면 심각)")
        print(f"  VIF 최대 중앙      {st.median(vf):,.1f}   (10 초과면 그 변수는 다른 변수로 거의 설명됨)")
        print(f"  |ρ|>0.9 변수쌍     {st.median(hi):.1f}%")
        print()
        print("③ 지수 증폭 — exp(선형결합) 이라는 구조의 대가")
        print(f"  지수부 표준편차 중앙 {st.median(sd):.1f}")
        print(f"  → 선형부가 1 σ 흔들리면 결과는 e^{st.median(sd):.1f} = "
              f"{math.exp(min(st.median(sd), 700)):,.3g} 배 흔들린다")
        agg = {}
        for x in per:
            for t, v in x["항별 기여 표준편차"].items():
                agg.setdefault(t, []).append(v)
        rank = sorted(((t, st.median(v)) for t, v in agg.items() if t != "상수항"),
                      key=lambda x: -x[1])
        print("\n④ 항별 기여 — 어느 항이 결과를 지배하나 (계수×변수의 표준편차, 24일 중앙)")
        for t, v in rank:
            print(f"    {t:<14}{v:8.2f}")
        res["요약"] = {"조건수 중앙": st.median(cn), "VIF최대 중앙": st.median(vf),
                       "지수부σ 중앙": st.median(sd), "항별기여 순위": rank}

    p = os.path.join(OUT, "결과.json")
    json.dump(res, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1,
              default=lambda o: None if o in (float("inf"),) else float(o))
    print("\n→", p)


if __name__ == "__main__":
    main()
