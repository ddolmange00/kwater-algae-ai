# -*- coding: utf-8 -*-
"""
스컴이 물마스크에서 탈락하는 이유 — 밴드 수준 실측 근거.

기획서 §1-5 의 근거표를 만든다. All.tif 원본 해상도에서
'물' 영역과 '스컴 후보' 영역의 Green·NIR·NDWI·NDCI 를 직접 비교한다.

주장 — 스컴은 NIR 만 급등해 NDWI 부호가 뒤집히고, 그래서 물마스크에서 육지로 밀려난다.
      (녹조 신호 NDCI 는 오히려 강한데 계산 대상에 들어가지 못한다)

출력 = 문서/기획/01_문제상황/자료/스컴_물마스크탈락_근거.md
실행 = python src/analysis/scum_spectral_evidence.py        (촬영일당 수십 초 소요)
"""
import os
import glob
from datetime import datetime

import numpy as np
import rasterio

from _paths import ROOT
import compare_three_methods as c3          # regions() 재사용 — 스컴 후보 정의 SSOT

DATES = ["20220831", "20220920", "20230919", "20231012"]
OUT = os.path.join(ROOT, "문서", "분석", "스컴_물마스크탈락_근거_20260810.md")


def alltif(date):
    for p in glob.glob(os.path.join(ROOT, "data", "01_raw", date, "**", "All.tif"),
                       recursive=True):
        return p
    return None


def nd(x, y):
    den = x + y
    out = np.zeros_like(den)
    m = np.abs(den) > 1e-12
    out[m] = (x[m] - y[m]) / den[m]
    return out


def main():
    rows = []
    for d in DATES:
        p = alltif(d)
        if not p:
            print(f"  {d} All.tif 없음 — 건너뜀")
            continue
        with rasterio.open(p) as s:
            a = s.read().astype(np.float32)
            gsd = abs(s.transform.a)
        G, R, RE, N = a[1], a[2], a[3], a[4]      # 1=Blue 2=Green 3=Red 4=RedEdge 5=NIR
        reg = c3.regions(a, gsd)
        ndwi, ndci = nd(G, N), nd(RE, R)
        rec = {"date": d}
        for nm, m in (("물", reg["water"]), ("스컴후보", reg["scum"])):
            if m.sum() == 0:
                continue
            g, n = float(np.median(G[m])), float(np.median(N[m]))
            rec[nm] = dict(n_px=int(m.sum()), green=g, nir=n,
                           ratio=n / max(g, 1e-9),
                           ndwi=float(np.median(ndwi[m])),
                           ndci=float(np.median(ndci[m])))
        rows.append(rec)
        print(f"  {d} 완료")

    L = ["# 스컴이 물마스크에서 탈락하는 이유 — 밴드 수준 실측", ""]
    L.append(f"> 생성 = `src/analysis/scum_spectral_evidence.py` · {datetime.now():%Y-%m-%d %H:%M}")
    L.append("> 대상 = `All.tif` **원본 해상도** · 스컴 후보 정의 = `compare_three_methods.regions()`")
    L.append("> (물에 둘러싸인 `NDWI ≤ 0` 구멍 · ≤ 200,000 화소)")
    L.append("")
    L.append("## 물 판정식")
    L.append("")
    L.append("```")
    L.append("NDWI = (Green − NIR) / (Green + NIR)      물 = NDWI > 0  ⟺  Green > NIR")
    L.append("```")
    L.append("")
    L.append("## 실측")
    L.append("")
    L.append("| 촬영일 | 영역 | 화소 | Green | NIR | **NIR/Green** | **NDWI** | NDCI |")
    L.append("|---|---|---|---|---|---|---|---|")
    for r in rows:
        for nm in ("물", "스컴후보"):
            if nm not in r:
                continue
            v = r[nm]
            head = r["date"] if nm == "물" else ""
            em = "**" if nm == "스컴후보" else ""
            ratio = "{}{:.2f}{}".format(em, v["ratio"], em)
            ndwi = "{}{:+.3f}{}".format(em, v["ndwi"], em)
            L.append("| {} | {} | {:,} | {:.4f} | {:.4f} | {} | {} | {:+.3f} |".format(
                head, nm, v["n_px"], v["green"], v["nir"], ratio, ndwi, v["ndci"]))
    L.append("")

    ok = [r for r in rows if "스컴후보" in r and "물" in r]
    if ok:
        rw = np.median([r["물"]["ratio"] for r in ok])
        rs = np.median([r["스컴후보"]["ratio"] for r in ok])
        cw = np.median([r["물"]["ndci"] for r in ok])
        cs = np.median([r["스컴후보"]["ndci"] for r in ok])
        L.append("## 읽는 법")
        L.append("")
        L.append(f"- **Green 은 물과 스컴이 거의 같은데 NIR 만 급등한다** → NIR/Green 중앙 "
                 f"물 **{rw:.2f}** vs 스컴 **{rs:.2f}**")
        L.append("- `NIR > Green` 이 되는 순간 **NDWI 가 음수로 뒤집혀 '육지'로 분류**된다")
        L.append("- 그 결과 K-water 처리 흐름 ③단계(물 화소에만 녹조 지수)의 **대상에서 제외**된다")
        L.append(f"- 그런데 스컴의 녹조 신호 NDCI 는 오히려 강하다 — 중앙 물 **{cw:+.3f}** vs "
                 f"스컴 **{cs:+.3f}**")
        L.append("")
        L.append("> **알고리즘이 틀리게 계산하는 것이 아니라, 계산 대상에 들어가지도 못한다.**")
        L.append("")

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("작성:", OUT)


if __name__ == "__main__":
    main()
