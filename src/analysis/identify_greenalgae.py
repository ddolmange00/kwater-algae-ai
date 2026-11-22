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
from rasterio.enums import Resampling
from rasterio.windows import Window

warnings.filterwarnings("ignore")

from _paths import RAW  # noqa: E402

# 전면을 보되 격자로 건너뛴다 — 중앙 창 하나만 보면 그 자리의 특성에 결과가 끌린다.
# STEP=4 이면 화소 16개당 1개를 쓰므로 7000×6700 영상이 1750×1675 로 줄어 메모리도 견딘다.
STEP = 4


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
    import json
    from _paths import ROOT
    out_path = os.path.join(ROOT, "data", "03_derived", "greenalgae_정체.json")
    rows = []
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
            w = Window(0, 0, W, H)
            oh, ow = H // STEP, W // STEP
            a = sa.read(window=w, out_shape=(sa.count, oh, ow),
                        resampling=Resampling.nearest).astype("float64")
            if sa.nodata is not None:
                a[a == sa.nodata] = np.nan
            ga = sg.read(1, window=w, out_shape=(oh, ow),
                         resampling=Resampling.nearest).astype("float64")
            if sg.nodata is not None:
                ga[ga == sg.nodata] = np.nan
            gdt = sg.dtypes[0]

            # boundary.tif 가 물마스크인지도 같은 격자에서 함께 본다
            inter = None
            pb = os.path.join(ana, "boundary.tif")
            pn = os.path.join(ana, "ndwi_b.tif")
            if os.path.isfile(pb) and os.path.isfile(pn):
                try:
                    with rasterio.open(pb) as sb, rasterio.open(pn) as sn:
                        bd = sb.read(1, window=Window(0, 0, W, H),
                                     out_shape=(oh, ow), resampling=Resampling.nearest)
                        nw = sn.read(1, window=Window(0, 0, W, H),
                                     out_shape=(oh, ow), resampling=Resampling.nearest)
                    bm, nm = bd > 0, nw > 0
                    both = int((bm & nm).sum())
                    inter = {"boundary 화소": int(bm.sum()), "ndwi_b 화소": int(nm.sum()),
                             "교집합": both,
                             "교집합/ndwi_b %": round(100.0 * both / max(int(nm.sum()), 1), 4)}
                except Exception as ex:
                    inter = {"오류": f"{type(ex).__name__}: {ex}"}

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
        rows.append({"촬영일": d, "greenalgae 범위": rng, "dtype": gdt,
                     "rho_NDCI": None if not np.isfinite(c1) else round(c1, 4),
                     "rho_회남식": None if not np.isfinite(c2) else round(c2, 4),
                     "rho_log회남": None if not np.isfinite(c3) else round(c3, 4),
                     "판정": verdict, "boundary 대조": inter})

    def _agg(key):
        v = [r[key] for r in rows if r[key] is not None]
        return {"n": len(v), "최소": round(min(v), 4), "최대": round(max(v), 4),
                "중앙": round(float(np.median(v)), 4)} if v else None

    bd = [r["boundary 대조"] for r in rows
          if isinstance(r.get("boundary 대조"), dict) and "교집합" in r["boundary 대조"]]
    summary = {
        "방법": f"All.tif 전면을 {STEP}화소 간격으로 훑어 물 영역(NDWI>0)에서 Spearman",
        "촬영일수": len(rows),
        "rho_NDCI": _agg("rho_NDCI"),
        "rho_회남식": _agg("rho_회남식"),
        "rho_log회남": _agg("rho_log회남"),
        "boundary ∩ ndwi_b": ({"촬영일수": len(bd),
                               "교집합 0 인 날": sum(1 for x in bd if x["교집합"] == 0),
                               "교집합/ndwi_b % 최대": max(x["교집합/ndwi_b %"] for x in bd)}
                              if bd else None),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"요약": summary, "촬영일별": rows}, f, ensure_ascii=False, indent=1)
    print()
    print(f"저장 {os.path.relpath(out_path, ROOT)}")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
