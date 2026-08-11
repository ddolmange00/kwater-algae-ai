# -*- coding: utf-8 -*-
"""심각도 — 연속 판정값 → 9.2m 격자 → 등급 → 폴리곤(클릭 대상).

왜 9.2m 격자인가
----------------
정합오차가 중앙 2.4m 다. 그만큼 밀린 라벨과의 자기일치 IoU 가
    화소(0.27m) **0.22~0.45** ← 실격 · 5m 0.796 · **9.2m 0.880** · 25m 0.925
9.2m 는 "정합오차를 견디는 최소 크기"다. 더 잘게 가면 오차만으로 절반이 뒤집힌다.

왜 상대(분위수)와 절대(하한)를 **동시에** 거는가
------------------------------------------------
상대만: 녹조가 없는 날에도 무조건 상위 10% 를 심각으로 찍는다.
절대만: 대발생일에 수면 대부분이 심각이 되어 구분이 사라진다
        (실측: 절대컷만 쓰면 24일 중 5일이 수면의 30~98% 를 심각으로 찍었다)
둘 다:  없는 날은 없다고, 심한 날은 상위만. 사소한 예측기 IoU 0.196 → **0.061**,
        날짜무지 학습 상한 0.292 → **0.704**.

왜 화소 확률을 그대로 등급화하면 안 되는가
------------------------------------------
Dice+Focal 로 학습한 모델의 출력은 사실상 이진이다(실측 p95=0.001 · p99=0.855).
그걸 분위수로 자르면 등급이 한 덩어리로 붙는다. **9.2m 셀 안에서 양성 비율**을
셀 값으로 쓰면 자연히 연속량이 된다 — "이 구역의 몇 %가 녹조인가".
사람이 읽기에도 이쪽이 자연스럽다.
"""
from __future__ import annotations

import sys as _sys      # cp949 콘솔에서 유니코드 출력에 죽지 않게 (실측: ✅ 하나로 12일치 처리가 실패)
if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import numpy as np

GRID_M = 9.2
CELL_WATER_MIN = 0.5

# (이름, 분위수, 표시색 RGB)
GRADES = [("심각", 95.0, (0.90, 0.10, 0.08)),
          ("경계", 90.0, (0.98, 0.55, 0.10)),
          ("관심", 70.0, (0.99, 0.88, 0.30))]


def severity_grid(mo, floor=None, mode="mean", bin_thresh=0.5, grid_m=GRID_M):
    """합성 결과 → 격자 판정.

    mode
        "mean"  셀 값 = 물화소 판정값 평균          (규칙 엔진 = NDCI 연속값)
        "frac"  셀 값 = 물화소 중 양성 비율          (모델 엔진 = 이진에 가까운 확률)
    floor
        절대 하한. 규칙(NDCI)이면 0.0, 모델 비율이면 0.05 가 기본.
    """
    score, water, cov = mo["score"], mo["water"], mo["cov"]
    res = mo["res"]
    k = max(int(round(grid_m / res)), 1)
    H, W = score.shape
    H2, W2 = (H // k) * k, (W // k) * k
    shp = (H2 // k, k, W2 // k, k)

    wm = (water & cov)[:H2, :W2]
    n_w = wm.reshape(shp).sum(axis=(1, 3), dtype=np.float32)
    valid = (n_w / (k * k)) >= CELL_WATER_MIN

    if mode == "frac":
        pos = wm & (score[:H2, :W2] >= bin_thresh)
        n_p = pos.reshape(shp).sum(axis=(1, 3), dtype=np.float32)
        cell = np.divide(n_p, n_w, out=np.zeros_like(n_p), where=n_w > 0)
        if floor is None:
            floor = 0.05
    else:
        s = np.where(wm, score[:H2, :W2], 0.0).reshape(shp).sum(axis=(1, 3), dtype=np.float32)
        cell = np.divide(s, n_w, out=np.zeros_like(s), where=n_w > 0)
        if floor is None:
            floor = 0.0

    v = cell[valid]
    grade = np.zeros(cell.shape, np.uint8)          # 0 정상 · 1 관심 · 2 경계 · 3 심각
    info = {}
    for gi, (name, pct, _) in enumerate(reversed(GRADES)):   # 낮은 등급부터 덮어쓴다
        cut = max(float(np.percentile(v, pct)) if v.size else 1.0, float(floor))
        m = valid & (cell >= cut)
        grade[m] = gi + 1
        info[name] = {"cut": round(cut, 5), "cells": int(m.sum()),
                      "km2": round(float(m.sum()) * (k * res) ** 2 / 1e6, 4)}
    e0, n1, _, _ = mo["bounds"]
    return {"cell": cell, "valid": valid, "grade": grade, "k": k,
            "cell_m": round(k * res, 3), "grades": info, "mode": mode,
            "floor": float(floor), "origin": (e0, n1), "res": res,
            "cells_valid": int(valid.sum()),
            "cell_median": round(float(np.median(v)) if v.size else 0.0, 5),
            "cell_p95": round(float(np.percentile(v, 95)) if v.size else 0.0, 5)}


def to_polygons(sev, M, min_cells=1):
    """등급 래스터 → GeoJSON 폴리곤 (EPSG:4326). 지도에서 클릭할 대상.

    셀 단위 래스터를 그대로 화면에 얹으면 클릭 대상이 없다. 등급별로 인접 셀을 묶어
    폴리곤으로 내보내야 "구역을 누르면 그 구역 정보" 가 된다.
    """
    import rasterio.features
    from rasterio.transform import Affine
    import pyproj

    e0, n1 = sev["origin"]
    cell = sev["cell_m"]
    tr = Affine(M[0, 0] * cell, -M[0, 1] * cell, M[0, 0] * e0 + M[0, 1] * n1 + M[0, 2],
                M[1, 0] * cell, -M[1, 1] * cell, M[1, 0] * e0 + M[1, 1] * n1 + M[1, 2])
    inv = pyproj.Transformer.from_crs("EPSG:32652", "EPSG:4326", always_xy=True)
    names = {3: "심각", 2: "경계", 1: "관심"}
    feats = []
    for geom, val in rasterio.features.shapes(sev["grade"], mask=sev["grade"] > 0,
                                              transform=tr, connectivity=8):
        val = int(val)
        rings = []
        ncell = 0
        for ring in geom["coordinates"]:
            pts = [inv.transform(x, y) for x, y in ring]
            rings.append([[round(a, 7), round(b, 7)] for a, b in pts])
        # 면적 (UTM 에서 계산 — 셀 수 근사)
        xs = [p[0] for p in geom["coordinates"][0]]
        ys = [p[1] for p in geom["coordinates"][0]]
        area = abs(sum(xs[i] * ys[i + 1] - xs[i + 1] * ys[i]
                       for i in range(len(xs) - 1))) / 2.0
        ncell = int(round(area / (cell * cell)))
        if ncell < min_cells:
            continue
        feats.append({
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": rings},
            "properties": {"grade": val, "grade_name": names.get(val, "?"),
                           "cells": ncell, "area_m2": int(round(area)),
                           "area_km2": round(area / 1e6, 5)},
        })
    feats.sort(key=lambda f: (-f["properties"]["grade"], -f["properties"]["area_m2"]))
    return {"type": "FeatureCollection", "features": feats}
