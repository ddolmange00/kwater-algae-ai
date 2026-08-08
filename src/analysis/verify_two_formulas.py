# -*- coding: utf-8 -*-
"""팩트체크 — K-water 제공 두 수식이 실제로 `greenalgae.tif` 를 만든 식인가.

    python src/analysis/verify_two_formulas.py

검증 대상
---------
식① **회남 알고리즘** — `문서/참고자료/K-water_제공/녹조분석 알고리즘(회남).txt`
     운영 시스템 「녹조영상 모니터링 시스템」의 회남 지점 741번으로 등록·사용 중
식② **NDCI** — K-water 설명서(`녹조영상분석_설명.docx`) 의 "녹조 지수"
     (RedEdge − Red) / (RedEdge + Red)

무엇을 확인하나
---------------
① 두 식을 All.tif 에 직접 적용했을 때 greenalgae.tif 와 얼마나 일치하는가
   (상관 · 값 비율 · 완전일치 여부)
② 두 식이 서로 얼마나 독립인가 → GT 합의(교집합) 전략의 유효성 판정
"""

import os
import warnings

import numpy as np
import rasterio
from rasterio.windows import Window
from scipy.stats import spearmanr

warnings.filterwarnings("ignore")

from _paths import RAW  # noqa: E402

WIN = 2048


def f_honam(b, g, r, re_, n):
    """식① 회남 알고리즘 — 원문 그대로 (log = 자연로그로 해석)."""
    with np.errstate(all="ignore"):
        s = b + r + g + n
        return 2.7182818284 ** (
            102.948
            + (-24.4753) * np.log(b) + (-90.6903) * np.log(g) + 57.8104 * np.log(r)
            + 2.722 * np.log(re_) + 54.183 * np.log(n)
            + 49.9631 * ((n - r) / (n + r))
            + 4.8174 * ((n - re_) / (n + re_))
            + (-116.6939) * ((n - g) / (n + g))
            + (-4.8862) * (n / g)
            + (-76.5456) * ((n - b) / (n + b))
            + (-139.2102) * (b / s) + (-299.3518) * (r / s) + 28.6047 * (g / s))


def f_honam_log10(b, g, r, re_, n):
    """식① 변형 — log 를 상용로그로 해석했을 경우."""
    with np.errstate(all="ignore"):
        s = b + r + g + n
        return 2.7182818284 ** (
            102.948
            + (-24.4753) * np.log10(b) + (-90.6903) * np.log10(g) + 57.8104 * np.log10(r)
            + 2.722 * np.log10(re_) + 54.183 * np.log10(n)
            + 49.9631 * ((n - r) / (n + r))
            + 4.8174 * ((n - re_) / (n + re_))
            + (-116.6939) * ((n - g) / (n + g))
            + (-4.8862) * (n / g)
            + (-76.5456) * ((n - b) / (n + b))
            + (-139.2102) * (b / s) + (-299.3518) * (r / s) + 28.6047 * (g / s))


def f_ndci(b, g, r, re_, n):
    """식② NDCI."""
    with np.errstate(all="ignore"):
        return (re_ - r) / (re_ + r)


def rho(a, c):
    m = np.isfinite(a) & np.isfinite(c)
    if m.sum() < 500:
        return np.nan, 0
    idx = np.random.RandomState(0).choice(np.flatnonzero(m),
                                          size=min(200_000, m.sum()), replace=False)
    return float(spearmanr(a.ravel()[idx], c.ravel()[idx]).correlation), int(m.sum())


def main():
    dates = sorted(d for d in os.listdir(RAW) if os.path.isdir(os.path.join(RAW, d)))
    print("=" * 104)
    print("두 수식 vs greenalgae.tif — 어느 식이 실제 산출물을 만들었나")
    print("=" * 104)
    print(f"{'촬영일':<10}{'ga 범위':>18}{'~식①(ln)':>11}{'~식①(log10)':>13}{'~식②NDCI':>11}"
          f"{'식①/ga 중앙':>13}{'식①≡ga?':>10}")
    print("-" * 104)
    agree = []
    for d in dates:
        ana = os.path.join(RAW, d, "Analysis")
        pa, pg = os.path.join(ana, "All.tif"), os.path.join(ana, "greenalgae.tif")
        if not (os.path.isfile(pa) and os.path.isfile(pg)):
            continue
        with rasterio.open(pa) as sa, rasterio.open(pg) as sg:
            H, W = min(sa.height, sg.height), min(sa.width, sg.width)
            w = Window(max(0, W // 2 - WIN // 2), max(0, H // 2 - WIN // 2),
                       min(WIN, W), min(WIN, H))
            a = sa.read(window=w).astype("float64")
            a[a == sa.nodata] = np.nan
            ga = sg.read(1, window=w).astype("float64")
            if sg.nodata is not None:
                ga[ga == sg.nodata] = np.nan
        b, g, r, re_, n = a
        with np.errstate(all="ignore"):
            ndwi = (g - n) / (g + n)
        wm = (ndwi > 0) & np.isfinite(ga) & (ga > 0)
        if wm.sum() < 5000:
            continue
        gw = np.where(wm, ga, np.nan)
        h1 = np.where(wm, f_honam(b, g, r, re_, n), np.nan)
        h2 = np.where(wm, f_honam_log10(b, g, r, re_, n), np.nan)
        nd = np.where(wm, f_ndci(b, g, r, re_, n), np.nan)

        c1, _ = rho(h1, gw); c2, _ = rho(h2, gw); c3, _ = rho(nd, gw)
        ok = np.isfinite(h1) & np.isfinite(gw)
        ratio = float(np.nanmedian(h1[ok] / gw[ok])) if ok.sum() else np.nan
        ident = np.allclose(h1[ok], gw[ok], rtol=1e-3) if ok.sum() else False

        # 두 식 간 독립성 (같은 화소에서)
        cc, _ = rho(h1, nd)
        agree.append(cc)
        print(f"{d:<10}{f'{np.nanmin(ga):.1f}~{np.nanmax(ga):.0f}':>18}"
              f"{c1:>11.3f}{c2:>13.3f}{c3:>11.3f}"
              f"{ratio:>13.3g}{'예' if ident else '아니오':>10}")

    print("-" * 104)
    a = np.array(agree, float)
    print(f"식① ↔ 식② 상관 (물 화소 기준) : 중앙 {np.nanmedian(a):+.3f} · "
          f"범위 {np.nanmin(a):+.3f}~{np.nanmax(a):+.3f}")
    print("  → 1.0 에 가까우면 두 식이 사실상 같은 정보 → 교집합 GT 전략의 이득이 적다")
    print("  → 0.6~0.9 면 부분적으로 다른 정보 → 합의 전략이 유효하다")


if __name__ == "__main__":
    main()
