# -*- coding: utf-8 -*-
"""2018 낙동강 보고서 부록3 — 채수및광학반사도 20 cycle 파싱·분석.

    python src/analysis/parse_2018_cycles.py

왜 중요한가
-----------
이 표는 **실측(Chl-a · 남조류 세포수) ↔ 영상 5밴드 반사도** 를 한 줄에 짝지어 놓았다.
우리가 AI Hub 로 만들려던 매칭표를 2018년 사업이 이미 만들어 둔 것이고,
게다가 **조류경보 법정기준인 남조류 세포수(cells/mL)** 까지 들어 있다.

이 데이터로 답할 질문
    ① NDCI ↔ Chl-a 관계가 원래 약한가, 우리 데이터만 약한가
    ② 남조류 세포수는 반사도로 더 잘 잡히는가
    ③ 지점·시기 간 반사도 절대값 편차가 그들 데이터에도 있는가

시트 '분석결과값' 구조 (1cycle 기준)
    3행 헤더: 채수번호 | Chl.a | 남조류 | 영상 밴드별 반사도(Blue Green Red RedEdge NearIR)
    6행부터 데이터, 지점명은 병합셀이라 앞으로 채운다(forward fill).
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
BANDS = ["blue", "green", "red", "rededge", "nir"]


def parse_one(path):
    """한 cycle 의 '분석결과값' 시트를 표로 편다."""
    wb = load_workbook(path, read_only=True, data_only=True)
    if "분석결과값" not in wb.sheetnames:
        wb.close()
        return []
    ws = wb["분석결과값"]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    # 헤더 위치 찾기 — '채수번호' 가 있는 행
    hdr = next((i for i, r in enumerate(rows)
                if r and any(str(c).strip() == "채수번호" for c in r if c)), None)
    if hdr is None:
        return []
    hrow = rows[hdr]
    c_no = next(i for i, c in enumerate(hrow) if c and str(c).strip() == "채수번호")
    c_chla = next((i for i, c in enumerate(hrow) if c and "Chl" in str(c)), None)
    c_cyano = next((i for i, c in enumerate(hrow) if c and "남조" in str(c)), None)
    # 밴드는 다음 행에 Blue~Near IR
    brow = rows[hdr + 1] if hdr + 1 < len(rows) else ()
    c_bands = []
    for want in ["Blue", "Green", "Red", "RedEdge", "Near"]:
        j = next((i for i, c in enumerate(brow)
                  if c and str(c).replace(" ", "").lower().startswith(
                      want.replace(" ", "").lower())), None)
        c_bands.append(j)
    # RedEdge 가 Red 로 먼저 잡히는 것 방지
    if c_bands[2] is not None and c_bands[3] is not None and c_bands[2] == c_bands[3]:
        c_bands[3] = None

    cyc = re.search(r"_(\d+)cycle", os.path.basename(path))
    cycle = int(cyc.group(1)) if cyc else -1

    out, site = [], None
    for r in rows[hdr + 2:]:
        if not r:
            continue
        # 지점명 (병합셀 → 나타날 때 갱신)
        for i in range(0, min(c_no, len(r))):
            if r[i] and re.match(r"^\d+_", str(r[i]).strip()):
                site = str(r[i]).strip()
        no = r[c_no] if c_no < len(r) else None
        if not no or not re.match(r"^[A-Z]{2,3}\d+$", str(no).strip()):
            continue
        rec = {"cycle": cycle, "site": site, "no": str(no).strip()}

        def num(j):
            if j is None or j >= len(r) or r[j] is None:
                return np.nan
            try:
                return float(str(r[j]).replace(",", ""))
            except ValueError:
                return np.nan

        rec["chla"] = num(c_chla)
        rec["cyano"] = num(c_cyano)
        for b, j in zip(BANDS, c_bands):
            rec[b] = num(j)
        out.append(rec)
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    files = sorted(glob.glob(os.path.join(SRC, "*.xlsx")))
    print(f"cycle 파일 {len(files)}개 파싱")
    recs = []
    for f in files:
        r = parse_one(f)
        recs += r
        print(f"  {os.path.basename(f):<34} {len(r):>4}행")

    df = pd.DataFrame(recs)
    df = df[df.chla.notna() & df[BANDS].notna().all(axis=1)]
    with np.errstate(invalid="ignore", divide="ignore"):
        df["ndci"] = (df.rededge - df.red) / (df.rededge + df.red)
        df["ndwi"] = (df.green - df.nir) / (df.green + df.nir)
        df["re_r"] = df.rededge / df.red
        df["g_b"] = df.green / df.blue
    df.to_csv(os.path.join(OUT, "cycles_2018.csv"), index=False, encoding="utf-8-sig")

    print(f"\n유효 {len(df):,}행 · cycle {df.cycle.nunique()}개 · 지점 {df.site.nunique()}개")
    print(f"저장: {OUT}/cycles_2018.csv\n")

    print("=" * 80)
    print("실측 분포")
    print("=" * 80)
    print(df[["chla", "cyano"] + BANDS].describe().loc[
        ["count", "min", "25%", "50%", "75%", "max"]].round(4).to_string())

    def rho(a, b):
        m = np.isfinite(a) & np.isfinite(b)
        return (float(spearmanr(a[m], b[m]).correlation), int(m.sum())) if m.sum() >= 20 \
            else (np.nan, int(m.sum()))

    print("\n" + "=" * 80)
    print("전체 상관 (Spearman) — 2018 낙동강 실측")
    print("=" * 80)
    print(f"{'변수':<10}{'~Chl-a':>10}{'~남조류세포수':>14}{'n':>7}")
    for c in BANDS + ["ndci", "ndwi", "re_r", "g_b"]:
        a, n = rho(df[c].values, df.chla.values)
        b, _ = rho(df[c].values, df.cyano.values)
        print(f"{c:<10}{a:>10.3f}{b:>14.3f}{n:>7}")
    a, n = rho(df.chla.values, df.cyano.values)
    print(f"\n※ Chl-a ~ 남조류세포수 자체 상관: {a:+.3f} (n={n})")

    print("\n" + "=" * 80)
    print("cycle '안' 상관 (공간 맵핑에 쓸 수 있는 신호) — cycle별 중앙값")
    print("=" * 80)
    print(f"{'변수':<10}{'~Chl-a':>10}{'~남조류':>10}")
    for c in ["ndci", "rededge", "red", "green", "re_r"]:
        aa = [rho(g[c].values, g.chla.values)[0] for _, g in df.groupby("cycle") if len(g) >= 20]
        bb = [rho(g[c].values, g.cyano.values)[0] for _, g in df.groupby("cycle") if len(g) >= 20]
        print(f"{c:<10}{np.nanmedian(aa):>10.3f}{np.nanmedian(bb):>10.3f}")

    print("\n" + "=" * 80)
    print("반사도 절대값이 지점·cycle 간에 흔들리는가 (우리 데이터의 문제와 대조)")
    print("=" * 80)
    g = df.groupby("cycle")[BANDS].median()
    print(f"  cycle 간 Green 중앙값: {g.green.min():.4f} ~ {g.green.max():.4f} "
          f"(최대/최소 = {g.green.max()/max(g.green.min(),1e-9):.1f}배)")
    s = df.groupby("site")[BANDS].median()
    print(f"  지점 간 Green 중앙값: {s.green.min():.4f} ~ {s.green.max():.4f} "
          f"(최대/최소 = {s.green.max()/max(s.green.min(),1e-9):.1f}배)")


if __name__ == "__main__":
    main()
