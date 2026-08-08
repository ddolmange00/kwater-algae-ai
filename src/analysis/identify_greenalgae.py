# -*- coding: utf-8 -*-
"""`greenalgae.tif` 의 정체 규명 — NDCI 인가, 회남 경험식 결과인가.

    python src/analysis/identify_greenalgae.py

왜 필요한가
-----------
K-water 제공 설명서(`녹조영상분석_설명.docx`)는 이렇게 쓴다.

    녹조 지수 = (RedEdge − Red) / (RedEdge + Red)
    "위 식은 대표 지수(NDCI) 형태다. 운영 분석에서는 **5밴드 반사율을 조합한 경험식**으로
     클로로필 농도를 산출할 수 있다."

즉 납품된 `greenalgae.tif` 가 **단순 NDCI** 인지 **회남 경험식(14항 log 회귀)** 결과인지
문서만으로는 확정되지 않는다. **우리 baseline 이 무엇인지가 여기 달려 있다.**

방법 — All.tif 에서 두 후보를 직접 계산해 greenalgae.tif 와 대조한다.
  ① NDCI = (RE − R)/(RE + R)
  ② 회남 경험식 = exp(Σ …)   ← 문서/참고자료/K-water_제공/녹조분석 알고리즘(회남).txt
"""

import os
import warnings

import numpy as np
import rasterio
from rasterio.windows import Window

warnings.filterwarnings("ignore")

from _paths import RAW  # noqa: E402

WIN = 2048          # 중앙에서 잘라 볼 창 크기 (전면 계산은 메모리 부담)


def honam(b, g, r, re_, n):
    """K-water 회남 알고리즘 원문 그대로."""
    with np.errstate(all="ignore"):
        s = b + r + g + n
        v = (102.948
             - 24.4753 * np.log(b) - 90.6903 * np.log(g) + 57.8104 * np.log(r)
             + 2.722 * np.log(re_) + 54.183 * np.log(n)
             + 49.9631 * ((n - r) / (n + r))
             + 4.8174 * ((n - re_) / (n + re_))
             - 116.6939 * ((n - g) / (n + g))
             - 4.8862 * (n / g)
             - 76.5456 * ((n - b) / (n + b))
             - 139.2102 * (b / s) - 299.3518 * (r / s) + 28.6047 * (g / s))
        return np.exp(v)


def corr(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 100:
        return np.nan, 0
    from scipy.stats import spearmanr
    return float(spearmanr(a[m], b[m]).correlation), int(m.sum())


def main():
    dates = sorted(d for d in os.listdir(RAW) if os.path.isdir(os.path.join(RAW, d)))
    print(f"{'촬영일':<11}{'greenalgae 범위':>22}{'dtype':>9}"
          f"{'~NDCI':>9}{'~회남식':>9}{'~log회남':>10}  판정")
    print("-" * 92)
    for d in dates:
        ana = os.path.join(RAW, d, "Analysis")
        pa, pg = os.path.join(ana, "All.tif"), os.path.join(ana, "greenalgae.tif")
        if not (os.path.isfile(pa) and os.path.isfile(pg)):
            continue
        with rasterio.open(pa) as sa, rasterio.open(pg) as sg:
            H = min(sa.height, sg.height)
            W = min(sa.width, sg.width)
            r0, c0 = max(0, H // 2 - WIN // 2), max(0, W // 2 - WIN // 2)
            w = Window(c0, r0, min(WIN, W - c0), min(WIN, H - r0))
            a = sa.read(window=w).astype("float64")
            a[a == sa.nodata] = np.nan
            gcount = sg.count
            ga = sg.read(1, window=w).astype("float64")
            if sg.nodata is not None:
                ga[ga == sg.nodata] = np.nan
            gdt = sg.dtypes[0]

        b, g, r, re_, n = a[0], a[1], a[2], a[3], a[4]
        with np.errstate(all="ignore"):
            ndci = (re_ - r) / (re_ + r)
        hn = honam(b, g, r, re_, n)
        # 물 영역만 (NDWI>0)
        with np.errstate(all="ignore"):
            ndwi = (g - n) / (g + n)
        wm = ndwi > 0
        gw = np.where(wm, ga, np.nan)

        c1, _ = corr(gw, np.where(wm, ndci, np.nan))
        c2, _ = corr(gw, np.where(wm, hn, np.nan))
        c3, _ = corr(gw, np.where(wm, np.log(np.clip(hn, 1e-9, None)), np.nan))

        vals = ga[np.isfinite(ga)]
        rng = f"{np.nanmin(vals):.3f}~{np.nanmax(vals):.3f}" if vals.size else "-"
        best = max([("NDCI", c1), ("회남식", c2), ("log회남", c3)],
                   key=lambda t: -2 if not np.isfinite(t[1]) else abs(t[1]))
        verdict = f"{best[0]} (|rho|={abs(best[1]):.2f})" if np.isfinite(best[1]) else "판정불가"
        print(f"{d:<11}{rng:>22}{gdt:>9}{c1:>9.3f}{c2:>9.3f}{c3:>10.3f}  {verdict}")


if __name__ == "__main__":
    main()
