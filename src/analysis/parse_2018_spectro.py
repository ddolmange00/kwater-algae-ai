# -*- coding: utf-8 -*-
"""2018 부록3 '그래프' 시트 = 현장 분광계 광학반사도 → 영상 반사도와 대조.

    python src/analysis/parse_2018_spectro.py

왜 결정적인가
-------------
2018 과업 범위에 *"광학반사도 측정 및 분석 : 우심지역(5개소)별 5개지점, **20회, 총 500회**"* 가 있다.
그 성과가 부록3 각 cycle 파일의 **'그래프' 시트**다.

- '분석결과값' 시트 = **영상**에서 뽑은 밴드별 반사도
- '그래프'   시트 = **현장 분광계**로 잰 밴드별 반사도 (%)

**같은 지점·같은 시각의 두 값을 비교하면 영상 방사보정의 정확도를 직접 잴 수 있다.**
이것은 우리가 막힌 문제(All.tif ↔ AI Hub 밴드별 1.26~2.52배 불일치)와 같은 축이며,
**국가사업 데이터로 그 문제가 원래 존재했는지**를 판정한다.

시트 구조
---------
지점 블록이 세로로 반복되고, 한 블록 안에 5개 지점(01~05)이 가로로 7열 간격(3·10·17·24·31)으로 놓인다.
각 지점은 `Band Name | Center | Bandwidth | Reflectance` 헤더 아래 5줄(Red·Green·Blue·NearIR·RedEdge).
"""

import glob
import os
import re
import warnings

import numpy as np
import pandas as pd
from openpyxl import load_workbook
from scipy.stats import spearmanr

warnings.filterwarnings("ignore")

from _paths import DERIVED, ROOT  # noqa: E402

SRC = os.path.join(ROOT, "data", "00_reference", "2018_부록", "부록3")
OUT = os.path.join(DERIVED, "ref2018")
COL_STARTS = [3, 10, 17, 24, 31]          # 지점 01~05 의 'Band Name' 열
BAND_MAP = {"red": "red", "green": "green", "blue": "blue",
            "nearir": "nir", "rededge": "rededge"}
BANDS = ["blue", "green", "red", "rededge", "nir"]


def norm_band(s):
    return BAND_MAP.get(re.sub(r"[\s_]", "", str(s)).lower())


def parse_graph(path):
    """'그래프' 시트 → [{cycle, site, point_idx, blue..nir}]"""
    wb = load_workbook(path, read_only=True, data_only=True)
    if "그래프" not in wb.sheetnames:
        wb.close()
        return []
    rows = list(wb["그래프"].iter_rows(values_only=True))
    wb.close()

    cyc = re.search(r"_(\d+)cycle", os.path.basename(path))
    cycle = int(cyc.group(1)) if cyc else -1

    out, site, headers = [], None, None
    for i, r in enumerate(rows):
        if not r:
            continue
        # 지점 블록 시작 — 0열 'No.NN', 1열 지점명
        if r[0] and re.match(r"^No\.\d+", str(r[0])) and len(r) > 1 and r[1]:
            site = str(r[1]).strip()
            headers = None
            continue
        # 헤더 행
        if any(c and str(c).strip() == "Band Name" for c in r):
            headers = i
            vals = {k: {} for k in range(len(COL_STARTS))}
            # 헤더 다음 5줄 읽기
            for j in range(i + 1, min(i + 8, len(rows))):
                rr = rows[j]
                if not rr:
                    continue
                for k, c0 in enumerate(COL_STARTS):
                    if c0 + 3 >= len(rr):
                        continue
                    b = norm_band(rr[c0]) if rr[c0] else None
                    v = rr[c0 + 3]
                    if b and isinstance(v, (int, float)):
                        vals[k][b] = float(v)
            for k, d in vals.items():
                if len(d) == 5 and site:
                    out.append({"cycle": cycle, "site": site, "point": k + 1, **d})
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    recs = []
    for f in sorted(glob.glob(os.path.join(SRC, "*.xlsx"))):
        r = parse_graph(f)
        recs += r
        print(f"  {os.path.basename(f):<34} {len(r):>4}지점")
    sp = pd.DataFrame(recs)
    print(f"\n분광계 측정 {len(sp):,}지점 · cycle {sp.cycle.nunique()}개 · 지점 {sp.site.nunique()}개")

    # 분광계 값은 % → 0~1 로 환산
    for b in BANDS:
        sp[b] = sp[b] / 100.0
    sp.to_csv(os.path.join(OUT, "spectro_2018.csv"), index=False, encoding="utf-8-sig")

    # 영상 반사도(분석결과값)와 결합 — cycle + site + 순번
    img = pd.read_csv(os.path.join(OUT, "cycles_2018.csv"))

    def norm_site(s):
        """원본 표기 흔들림 보정 — 숫자접두사·줄바꿈·공백 제거 + 오타('챵녕보')."""
        s = re.sub(r"^\d+_", "", str(s))
        s = re.sub(r"\s+", "", s)
        return s.replace("챵녕보", "창녕보")

    img["site_kr"] = img.site.map(norm_site)
    sp["site"] = sp.site.map(norm_site)
    img["point"] = img.groupby(["cycle", "site"]).cumcount() + 1
    m = img.merge(sp, left_on=["cycle", "site_kr", "point"],
                  right_on=["cycle", "site", "point"], suffixes=("_img", "_spec"))
    print(f"영상↔분광계 결합 {len(m):,}점\n")
    m.to_csv(os.path.join(OUT, "img_vs_spectro_2018.csv"), index=False, encoding="utf-8-sig")
    if not len(m):
        return

    print("=" * 92)
    print("영상 반사도 vs 현장 분광계 반사도 — 국가사업 데이터에서 얼마나 어긋나는가")
    print("=" * 92)
    print(f"{'밴드':<10}{'영상 중앙':>11}{'분광계 중앙':>13}{'배율(분광/영상)':>16}{'Spearman':>11}")
    print("-" * 92)
    ratios = []
    for b in BANDS:
        a, c = m[f"{b}_img"], m[f"{b}_spec"]
        ok = np.isfinite(a) & np.isfinite(c) & (a > 0)
        ratio = float(np.median(c[ok] / a[ok]))
        rho = float(spearmanr(a[ok], c[ok]).correlation)
        ratios.append(ratio)
        print(f"{b:<10}{np.median(a[ok]):>11.5f}{np.median(c[ok]):>13.5f}"
              f"{ratio:>16.2f}{rho:>11.3f}")
    cv = float(np.std(ratios) / np.mean(ratios))
    print("-" * 92)
    print(f"밴드간 배율 편차(변동계수) = {cv:.3f}")
    print("  → 0 에 가까우면 단일 상수로 환산 가능(단위 차이). 크면 밴드마다 다른 오차(보정 문제).")

    print("\n" + "=" * 92)
    print("cycle 별 배율 흔들림 (Green 기준)")
    print("=" * 92)
    g = m.groupby("cycle").apply(
        lambda x: float(np.median(x.green_spec / x.green_img))).round(2)
    print(g.to_string())
    print(f"\ncycle 간 배율 범위 {g.min():.1f} ~ {g.max():.1f} (최대/최소 {g.max()/g.min():.1f}배)")

    print("\n" + "=" * 92)
    print("어느 쪽이 Chl-a 와 더 잘 맞나 — cycle 안 상관 중앙값")
    print("=" * 92)

    def within(col, y):
        v = [spearmanr(x[col], x[y]).correlation for _, x in m.groupby("cycle") if len(x) >= 15]
        return float(np.nanmedian(v))

    for b in BANDS:
        print(f"  {b:<9} 영상 {within(f'{b}_img','chla'):+.3f}   분광계 {within(f'{b}_spec','chla'):+.3f}")
    for name, ci, cs in [("NDCI", None, None)]:
        m["ndci_img"] = (m.rededge_img - m.red_img) / (m.rededge_img + m.red_img)
        m["ndci_spec"] = (m.rededge_spec - m.red_spec) / (m.rededge_spec + m.red_spec)
        print(f"  {'NDCI':<9} 영상 {within('ndci_img','chla'):+.3f}   분광계 {within('ndci_spec','chla'):+.3f}")
        print(f"  {'NDCI~남조':<9} 영상 {within('ndci_img','cyano'):+.3f}   "
              f"분광계 {within('ndci_spec','cyano'):+.3f}")


if __name__ == "__main__":
    main()
