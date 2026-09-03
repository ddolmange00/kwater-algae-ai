# -*- coding: utf-8 -*-
"""스컴 화면 — 후처리가 찾은 스컴(흰 스컴 · 조류 매트)만 낸다.

    GET /api/scum/overlay?date=     스컴만 칠한 PNG (노랑 = 흰 스컴 · 초록 = 매트) + X-Bounds
    GET /api/scum/patches?date=     덩어리 목록 (종류 · ha · 좌표 · 반경) + 합계

자료는 `greenalgae/out/<날짜>/scum.tif` 하나 — `apply.py` 가 판정에 심을 때 남기는 것 (1 = 흰 스컴 ·
2 = 조류 매트 · 날짜별 제외 뒤). 후처리를 안 돌린 날은 없다 → 화면이 그렇다고 말한다.
색인과 따로 계산하지 않는다 — 여기 숫자는 현황의 「AI + 스컴 후처리」가 심은 것과 같은 화소다.
"""
from __future__ import annotations

import json
import os

import numpy as np

from greenalgae import paths

CACHE = os.path.join(paths.ROOT, "web", "_cache", "scum")
KINDS = {1: "흰 스컴", 2: "조류 매트"}
COLORS = {1: (1.0, 0.90, 0.0), 2: (0.20, 1.0, 0.40)}      # 노랑 · 초록 — 위성 위에서 튀게
MAX_PATCHES = 80


def path_of(date):
    return paths.scum_tif(date)


def _sig(date):
    p = path_of(date)
    return "%s_%d" % (date, int(os.path.getmtime(p))) if os.path.exists(p) else None


def overlay(date, maxdim=1800):
    """→ (png bytes, [w, s, e, n]) 또는 None. 파일 mtime 으로 캐시."""
    sig = _sig(date)
    if not sig:
        return None
    os.makedirs(CACHE, exist_ok=True)
    cp, bp = os.path.join(CACHE, sig + ".png"), os.path.join(CACHE, sig + ".json")
    if os.path.exists(cp) and os.path.exists(bp):
        with open(cp, "rb") as f, open(bp, encoding="utf-8") as g:
            return f.read(), json.load(g)
    from greenalgae import raster
    from greenalgae.viewer.render import png_bytes
    a, b = raster.read(path_of(date), maxdim=maxdim, mode="warp", nearest=True)
    k = np.nan_to_num(a[0]).astype(np.int16)
    rgb = np.zeros(k.shape + (3,), np.float32)
    for v, c in COLORS.items():
        rgb[k == v] = c
    alpha = np.where(k > 0, 0.88, 0.0).astype(np.float32)
    png = png_bytes(rgb, alpha)
    bounds = [round(float(x), 8) for x in b]
    for old in os.listdir(CACHE):
        if old.startswith(date + "_") and not old.startswith(sig):
            try:
                os.remove(os.path.join(CACHE, old))
            except OSError:
                pass
    with open(cp, "wb") as f:
        f.write(png)
    with open(bp, "w", encoding="utf-8") as g:
        json.dump(bounds, g)
    return png, bounds


def patches(date):
    """덩어리 목록 — 큰 것부터. → {date, n, scum_ha, mat_ha, total_ha, patches:[…], bounds} 또는 None."""
    sig = _sig(date)
    if not sig:
        return None
    os.makedirs(CACHE, exist_ok=True)
    cp = os.path.join(CACHE, sig + "_patches.json")
    if os.path.exists(cp):
        with open(cp, encoding="utf-8") as f:
            return json.load(f)
    import rasterio
    from rasterio.warp import transform, transform_bounds
    from scipy import ndimage

    with rasterio.open(path_of(date)) as s:
        k = s.read(1).astype(np.uint8)
        T, crs = s.transform, s.crs
        bounds = transform_bounds(crs, "EPSG:4326", *s.bounds)
    res = abs(T.a)
    px_ha = res * res / 1e4
    m = k > 0
    lab, n = ndimage.label(m, structure=np.ones((3, 3), np.uint8))
    rows = []
    if n:
        idx = np.arange(1, n + 1)
        sizes = ndimage.sum(m, lab, idx)
        mats = ndimage.sum(k == 2, lab, idx)
        cy, cx = zip(*ndimage.center_of_mass(m, lab, idx)) if n else ([], [])
        order = np.argsort(sizes)[::-1][:MAX_PATCHES]
        es = [T.c + (float(cx[i]) + 0.5) * T.a for i in order]
        ns = [T.f + (float(cy[i]) + 0.5) * T.e for i in order]
        lon, lat = transform(crs, "EPSG:4326", es, ns)
        for j, i in enumerate(order):
            ha = float(sizes[i]) * px_ha
            kind = 2 if mats[i] >= sizes[i] * 0.5 else 1
            rows.append({"id": "P%d" % (j + 1), "kind": kind, "name": KINDS[kind],
                         "ha": round(ha, 3), "lat": round(float(lat[j]), 6), "lon": round(float(lon[j]), 6),
                         "radius_m": max(int(round((ha * 1e4 / np.pi) ** 0.5)), 8)})
    out = {"date": date, "n": int(n), "listed": len(rows),
           "scum_ha": round(float((k == 1).sum()) * px_ha, 2),
           "mat_ha": round(float((k == 2).sum()) * px_ha, 2),
           "total_ha": round(float(m.sum()) * px_ha, 2),
           "res": res, "bounds": [round(float(x), 8) for x in bounds], "patches": rows}
    with open(cp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    return out
