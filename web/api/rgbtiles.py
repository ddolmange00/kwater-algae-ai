# -*- coding: utf-8 -*-
"""보기용 RGB 타일 — `map_rgb_view.tif`(0.5 m) 를 XYZ(EPSG:3857) 256px 타일로 낸다.

    GET /api/rgbtile?date=&z=&x=&y=      image/png (RGBA · 범위 밖은 투명)

## 왜 타일인가

색인 PNG(`<날짜>_rgb.png`)는 지도 전체를 1400 px 한 장에 담는다 — 2.8 km 를 1400 px 로 그리면
화소 하나가 2 m 다. `compose/rgbview.py` 가 0.5 m 로 구워 둔 무늬가 그 한 장에서 다 사라진다.
그래서 이 파일이 있는 촬영일은 화면이 `L.tileLayer` 로 받고, 여기서 줌마다 잘라 준다.
z18 이 이 위도에서 0.48 m/px 라 원본 해상도와 맞고, 그 위는 서버가 lanczos 로 늘린다.

## 캐시

`web/_cache/tiles/rgb/<날짜>/<z>/<x>_<y>.png`. 원본 tif 의 mtime 보다 오래된 캐시는 버린다
(보기용 RGB를 다시 생성하면 그림이 바뀐다). 범위 밖 타일은 1×1 투명 PNG 하나를 돌려주고 캐시하지 않는다.

rasterio 데이터셋은 스레드에 안전하지 않다 — 요청마다 연다 (헤더만 읽는 것이라 싸다).
"""
from __future__ import annotations

import io
import math
import os
import threading

from greenalgae import paths
from greenalgae.compose.rgbview import NAME as VIEW_NAME

CACHE_ROOT = os.path.join(paths.ROOT, "web", "_cache", "tiles", "rgb")
TILE = 256
ORIGIN = 20037508.342789244          # EPSG:3857 반경 × π
MAX_Z = 21
_EMPTY = None
_lock = threading.Lock()


def view_path(date):
    p = os.path.join(paths.OUT_DIR, date, VIEW_NAME)
    return p if os.path.exists(p) else None


def has_view(date):
    return view_path(date) is not None


def _tile_bounds(z, x, y):
    n = 2 ** z
    size = 2 * ORIGIN / n
    minx = -ORIGIN + x * size
    maxy = ORIGIN - y * size
    return minx, maxy - size, minx + size, maxy


def _empty_png():
    global _EMPTY
    if _EMPTY is None:
        from PIL import Image
        b = io.BytesIO()
        Image.new("RGBA", (1, 1), (0, 0, 0, 0)).save(b, "PNG")
        _EMPTY = b.getvalue()
    return _EMPTY


def bounds_wgs84(date):
    """[w, s, e, n] — 화면이 tileLayer 의 bounds 로 써서 밖의 타일을 요청하지 않게."""
    p = view_path(date)
    if not p:
        return None
    import rasterio
    from rasterio.warp import transform_bounds
    with rasterio.open(p) as s:
        return [round(float(v), 7) for v in transform_bounds(s.crs, "EPSG:4326", *s.bounds, densify_pts=21)]


def tile(date, z, x, y):
    """PNG 바이트. 파일이 없으면 None, 범위 밖이면 투명 1×1."""
    p = view_path(date)
    if not p or not (0 <= z <= MAX_Z) or not (0 <= x < 2 ** z) or not (0 <= y < 2 ** z):
        return None
    cp = os.path.join(CACHE_ROOT, date, str(z), f"{x}_{y}.png")
    try:
        if os.path.getmtime(cp) >= os.path.getmtime(p):
            with open(cp, "rb") as f:
                return f.read()
    except OSError:
        pass

    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_bounds
    from rasterio.vrt import WarpedVRT
    from rasterio.warp import transform_bounds
    from PIL import Image

    minx, miny, maxx, maxy = _tile_bounds(z, x, y)
    with rasterio.open(p) as src:
        bx = transform_bounds(src.crs, "EPSG:3857", *src.bounds, densify_pts=21)
        if maxx <= bx[0] or minx >= bx[2] or maxy <= bx[1] or miny >= bx[3]:
            return _empty_png()
        # 원본 해상도보다 촘촘한 줌은 lanczos 로 늘리고, 성긴 줌은 오버뷰(평균)가 받는다
        mpp = (maxx - minx) / TILE
        rs = Resampling.lanczos if mpp < src.res[0] else Resampling.average
        with WarpedVRT(src, crs="EPSG:3857", transform=from_bounds(minx, miny, maxx, maxy, TILE, TILE),
                       width=TILE, height=TILE, resampling=rs) as vrt:
            a = vrt.read()
    if a.shape[0] < 4:
        return None
    rgba = np.transpose(a, (1, 2, 0)).astype(np.uint8)
    b = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(b, "PNG", optimize=True)
    data = b.getvalue()
    with _lock:
        os.makedirs(os.path.dirname(cp), exist_ok=True)
        tmp = cp + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, cp)
    return data
