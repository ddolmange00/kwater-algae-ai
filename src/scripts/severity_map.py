# -*- coding: utf-8 -*-
"""평면 정사영상 한 장 → **녹조 심각 구역** 분포도. 빠르게, K-water 자료 없이.

    # 우리 ODM 정사영상으로 (K-water 자료 0장)
    uv run python src/scripts/severity_map.py --date 20221019 --source odm

    # 전 촬영일
    uv run python src/scripts/severity_map.py --all --source odm

    # 대조군 — K-water All.tif 로 같은 규칙
    uv run python src/scripts/severity_map.py --date 20221019 --source all

산출 (data/03_derived/severity/)
    <촬영일>_<소스>_severity.tif   9.2m 격자 판정 (0 정상 · 1 심각 · 255 판정불가)
    <촬영일>_<소스>_severity.png   RGB 위에 심각 구역만 빨갛게
    <촬영일>_<소스>_severity.json  컷값 · 심각 면적 · 비율


판정 규칙 — 왜 이렇게 정하나
============================
    ① 물만 본다        NDWI = (Green − NIR)/(Green + NIR) > 0
    ② 9.2m 격자로 묶는다  (36화소. 정합오차 2.4m 를 견디는 최소 크기 — 화소 단위는
                        오차만으로 라벨의 55~78% 가 바뀌어 실격이다)
    ③ 셀 대표값         그 셀 **물화소의 NDCI 평균**
    ④ 심각 판정         셀값 >= max( 그날 물셀 P90 , 절대하한 0.0 )

**상대(그날 상위 10%)와 절대(하한)를 동시에 거는 이유**
    상대만 쓰면 녹조가 없는 날에도 무조건 10% 를 심각으로 찍는다.
    절대만 쓰면 대발생일에 수면 대부분이 심각이 되어 구분이 사라진다.
    둘을 겹쳐야 "없는 날은 없다고, 심한 날은 상위만" 나온다.
    (프레임 트랙의 `NDCI_MIN=0.0`, 정사영상 트랙의 `max(P90, 10.0)` 과 같은 구조다)

⚠ 이 산출물이 주장하는 것 / 아닌 것
    ✅ "그날 수면에서 상대적으로 심각한 구역"
    ❌ "Chl-a 농도 몇 ㎎/㎥"  — NDCI 와 Chl-a 의 스칼라 상관은 0.14~0.19 로 사실상 없다.
       NDCI 가 잡는 것은 남조류 우점 신호에 가깝다(피코시아닌 AUC 0.86).

성능 (실측 · 녹조 있는 11일 평균, 정답 = K-water greenalgae 상위10%)
    K-water All.tif 로 이 규칙   IoU 0.4333
    우리 ODM 으로 이 규칙        IoU 0.2739   ← K-water 자료를 한 장도 안 쓴다
    물가만 찍는 사소한 예측기     IoU 0.115
    자세한 근거 = compare_sources.py --what rule
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import rasterio

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import make_tiles as mt                                        # noqa: E402  격자 규약 재사용

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJ = mt.PROJ
RAW = os.path.join(PROJ, "data", "01_raw")
ODM = os.path.join(PROJ, "data", "03_derived", "ortho_odm")
DIRECT = os.path.join(PROJ, "data", "03_derived", "ortho_direct")
OUT = os.path.join(PROJ, "data", "03_derived", "severity")

GRID = mt.GRID                    # 36 화소 = 9.2 m
CUT_PCT = 90.0                    # 그날 물셀 상위 10%
NDCI_FLOOR = 0.0                  # 절대 하한 (프레임 트랙 NDCI_MIN 과 동일)
IGNORE = 255
# 소스별 밴드 순서 → 표준 Blue,Green,Red,RedEdge,NIR
ORDER = {"all": [1, 2, 3, 4, 5], "odm": [3, 2, 1, 5, 4], "direct": [1, 2, 3, 4, 5]}


def src_path(date, src):
    return {"all": mt.anal(date, "All.tif"),
            "odm": os.path.join(ODM, f"{date}_odm.tif"),
            "direct": os.path.join(DIRECT, f"{date}_direct.tif")}[src]


def nd(x, y):
    d = x + y
    return np.where(np.abs(d) > 1e-12, (x - y) / np.where(d == 0, 1, d), 0.0)


def cell_stats(val, water):
    """9.2m 격자로 묶어 (셀 평균, 유효셀 마스크) 를 만든다. 물화소만 평균한다."""
    h, w = val.shape
    H2, W2 = (h // GRID) * GRID, (w // GRID) * GRID
    wt = water[:H2, :W2]
    shp = (H2 // GRID, GRID, W2 // GRID, GRID)
    n = wt.reshape(shp).sum(axis=(1, 3), dtype=np.float32)
    s = np.where(wt, val[:H2, :W2], 0.0).reshape(shp).sum(axis=(1, 3), dtype=np.float32)
    mean = np.divide(s, n, out=np.zeros_like(s), where=n > 0)
    valid = (n / (GRID * GRID)) >= mt.CELL_WATER_MIN
    return mean, valid, (H2, W2)


def one(date, src, png=True):
    p = src_path(date, src)
    if not os.path.exists(p):
        return {"date": date, "source": src, "error": f"없음: {p}"}
    t0 = time.time()
    with rasterio.open(p) as s:
        o = ORDER[src]
        need = max(o)
        if s.count < need:
            return {"date": date, "source": src, "error": f"밴드 부족 {s.count} < {need}"}
        G = s.read(o[1]).astype(np.float32)
        R = s.read(o[2]).astype(np.float32)
        RE = s.read(o[3]).astype(np.float32)
        N = s.read(o[4]).astype(np.float32)
        B = s.read(o[0]).astype(np.float32) if png else None
        alpha = s.read(s.count) if s.count > need else None
        tr, crs = s.transform, s.crs
        deg = bool(crs and crs.to_epsg() == 4326)
        gsd = abs(tr.a) * (111_000.0 * np.cos(np.deg2rad(36.43)) if deg else 1.0)

    ok = np.isfinite(G) & np.isfinite(R) & np.isfinite(RE) & np.isfinite(N)
    for a_ in (G, R, RE, N):
        ok &= (np.abs(a_) < 10) & (a_ != mt.NODATA)
    if alpha is not None:
        ok &= alpha > 0
    water = ok & (nd(G, N) > 0)
    if water.sum() < 10000:
        return {"date": date, "source": src, "error": f"물화소 부족 {int(water.sum()):,}"}

    ndci = nd(RE, R)
    mean, valid, (H2, W2) = cell_stats(ndci, water)
    if valid.sum() < 50:
        return {"date": date, "source": src, "error": f"유효셀 부족 {int(valid.sum())}"}

    p90 = float(np.percentile(mean[valid], CUT_PCT))
    cut = max(p90, NDCI_FLOOR)
    sev = (mean >= cut) & valid

    # 셀 판정을 화소로 펴서 저장 (그대로 지도에 얹을 수 있게)
    blk = np.where(valid, sev.astype(np.uint8), np.uint8(IGNORE))
    lab = np.full(ndci.shape, IGNORE, np.uint8)
    lab[:H2, :W2] = np.repeat(np.repeat(blk, GRID, 0), GRID, 1)
    lab[~water] = IGNORE

    os.makedirs(OUT, exist_ok=True)
    tif = os.path.join(OUT, f"{date}_{src}_severity.tif")
    prof = dict(driver="GTiff", width=lab.shape[1], height=lab.shape[0], count=1,
                dtype="uint8", crs=crs, transform=tr, nodata=IGNORE,
                compress="deflate", tiled=True, BIGTIFF="IF_SAFER")
    with rasterio.open(tif, "w", **prof) as dst:
        dst.write(lab, 1)

    cell_m2 = (GRID * gsd) ** 2
    info = {"date": date, "source": src,
            "cut": round(cut, 4), "cut_by": "p90" if p90 >= NDCI_FLOOR else "floor",
            "cell_p90": round(p90, 4),
            "cells_valid": int(valid.sum()), "cells_severe": int(sev.sum()),
            "severe_rate": round(float(sev.sum()) / max(int(valid.sum()), 1), 4),
            "cell_m": round(GRID * gsd, 2),
            "severe_area_m2": int(sev.sum() * cell_m2),
            "water_px": int(water.sum()), "gsd_m": round(gsd, 4),
            "sec": round(time.time() - t0, 1), "tif": tif}

    if png:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        # 한글 폰트 — 없으면 제목이 네모로 깨진다
        for fam in ("Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR"):
            try:
                matplotlib.font_manager.findfont(fam, fallback_to_default=False)
                matplotlib.rcParams["font.family"] = fam
                matplotlib.rcParams["axes.unicode_minus"] = False
                break
            except Exception:
                continue
        f = max(max(lab.shape) // 1600, 1)                   # 웹에서 볼 만한 크기로 축소
        def dn(a):
            return a[::f, ::f]
        wm = dn(water)
        rgb = np.dstack([dn(R), dn(G), dn(B)])
        v = rgb[wm]
        lo, hi = (np.percentile(v, [2, 98]) if v.size else (0.0, 1.0))
        rgb = np.clip((rgb - lo) / max(hi - lo, 1e-9), 0, 1)
        rgb[~dn(ok)] = 1.0
        sv = dn(lab) == 1
        over = rgb.copy()
        over[sv] = np.array([1.0, 0.15, 0.1])                # 심각 = 빨강
        fig, ax = plt.subplots(1, 2, figsize=(17, 8.5))
        ax[0].imshow(rgb); ax[0].set_title(f"{date} · {src} · 원본")
        ax[1].imshow(over)
        ax[1].set_title(f"심각 구역 {info['cells_severe']:,}셀 "
                        f"({info['severe_rate']*100:.1f}%) · "
                        f"{info['severe_area_m2']/1e6:.2f} km² · 컷 NDCI {cut:.3f}")
        for x in ax:
            x.axis("off")
        fig.tight_layout()
        pp = os.path.join(OUT, f"{date}_{src}_severity.png")
        fig.savefig(pp, dpi=95, bbox_inches="tight")
        plt.close(fig)
        info["png"] = pp
    json.dump(info, open(os.path.join(OUT, f"{date}_{src}_severity.json"), "w",
                         encoding="utf-8"), ensure_ascii=False, indent=1)
    return info


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--date")
    g.add_argument("--all", action="store_true")
    ap.add_argument("--source", choices=["odm", "all", "direct"], default="odm")
    ap.add_argument("--no-png", action="store_true")
    a = ap.parse_args()

    dates = ([a.date] if a.date else
             sorted(d for d in os.listdir(RAW)
                    if d[:2] == "20" and os.path.isdir(os.path.join(RAW, d))))
    print(f"소스 {a.source} · 촬영일 {len(dates)}일 · 격자 {GRID}화소 "
          f"· 컷 = max(그날 P{CUT_PCT:.0f}, {NDCI_FLOOR})\n")
    print(f"{'촬영일':<10}{'컷':>8}{'근거':>7}{'유효셀':>9}{'심각셀':>9}"
          f"{'비율':>8}{'면적km²':>10}{'초':>7}")
    print("-" * 70)
    rows = []
    for d in dates:
        r = one(d, a.source, png=not a.no_png)
        if "error" in r:
            print(f"{d:<10}  {r['error']}")
            continue
        rows.append(r)
        print(f"{d:<10}{r['cut']:>8.3f}{r['cut_by']:>7}{r['cells_valid']:>9,}"
              f"{r['cells_severe']:>9,}{r['severe_rate']*100:>7.1f}%"
              f"{r['severe_area_m2']/1e6:>10.2f}{r['sec']:>7.1f}")
    if rows:
        print("-" * 70)
        print(f"{'합계':<10}{'':>8}{'':>7}{sum(r['cells_valid'] for r in rows):>9,}"
              f"{sum(r['cells_severe'] for r in rows):>9,}{'':>8}"
              f"{sum(r['severe_area_m2'] for r in rows)/1e6:>10.2f}"
              f"{sum(r['sec'] for r in rows):>7.1f}")
        print(f"\n  → {OUT}")


if __name__ == "__main__":
    main()
