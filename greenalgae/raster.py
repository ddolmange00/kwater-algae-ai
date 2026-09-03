# -*- coding: utf-8 -*-
"""GeoTIFF 입출력 — rasterio 를 아는 곳은 여기뿐이다.

쓰기는 `compose/` 가, 읽기는 `overlay/` 가 쓴다. 둘 다 같은 좌표 규약을 따라야 하므로
한 파일에 둔다.
"""
from __future__ import annotations

import numpy as np

from .paths import UTM, WGS84


# ══════════════════════════════════════════════════════════════════════
# 쓰기 — 합성 결과
# ══════════════════════════════════════════════════════════════════════
def write(path, arrays, names, e0, n1, res, crs=UTM, nodata=None):
    """북향 격자로 저장한다.

    ★ ENU→UTM 아핀이 항등이라 Affine 을 바로 만든다 — `compose/pose.py` 참고.
      (map-tool 은 여기서 `enu_to_utm_affine`(pyproj)를 쓴다)
    """
    import os

    import rasterio
    from rasterio.transform import Affine

    arr = np.stack([np.asarray(x, np.float32) for x in arrays])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff",
                       height=arr.shape[1], width=arr.shape[2], count=arr.shape[0],
                       dtype="float32", crs=crs,
                       transform=Affine(res, 0.0, e0, 0.0, -res, n1),
                       nodata=nodata, compress="deflate", tiled=True,
                       BIGTIFF="IF_SAFER") as d:
        d.write(arr)
        for i, nm in enumerate(names, 1):
            d.set_band_description(i, nm)
    return path


# ══════════════════════════════════════════════════════════════════════
# 읽기 — 지도에 얹기 위해
# ══════════════════════════════════════════════════════════════════════
# 얹는 방식이 두 가지다. 둘의 차이는 **자오선 수렴각**이다.
#
#   원본은 UTM 52N 북향 정렬인데 Leaflet 의 imageOverlay 는 이미지를 위경도 축에
#   나란한 사각형에 넣는다. 그래서 `maptool` 은 격자북과 진북의 차이만큼 돌아간 채로
#   놓인다 — 이 지점(127.58°E, 36.43°N) 수렴각 −0.84°, 모서리 32~42 m.
#   `warp` 는 그걸 없애는 대신 재표본이 한 번 더 들어간다.
#
#   ★ 기본값이 `warp` 인 이유 — V-World 위성 타일 대조 실측 (2026-08-12)
#     육지 질감 블록 49개로 국소 정합을 재고 이상치를 버린 뒤 유사변환 적합:
#
#         warp      회전 -0.079°   이동 3.8 m (산포 ±6.2 m — 0 과 구분 안 됨)
#         maptool   회전 -0.356°
#
#     즉 **지리참조 자체는 이미 맞고**(GPS 잔차 중앙 2.1 m 와 같은 급),
#     남은 어긋남은 얹는 방식이 만든 회전뿐이다. 그래서 그걸 없앤 쪽을 기본으로 둔다.
#     `maptool` 은 map/ 화면과 픽셀 단위로 같은 그림을 볼 때만 쓴다.
#
#   참고 (파이프라인이 만든 ndci_sfm_wgs84.tif 를 정답으로 물마스크 대조)
#       maptool  IoU 0.860 · 무게중심 5.9 m      warp  IoU 0.982 · 무게중심 0.1 m
#   회전이라 중심은 제자리고 어긋남은 가장자리에 몰린다.
MODES = ("maptool", "warp")
DEFAULT_MODE = "warp"


def read(path, maxdim=2000, mode=DEFAULT_MODE, nearest=False):
    """(밴드, h, w) float32 배열과 얹을 (w, s, e, n) 경계(EPSG:4326).

    ★ 보간 커널이 선명도를 좌우한다. `warp` 는 UTM 격자를 위경도 격자로 다시 표본화하므로
      (자오선 수렴각 -0.84° 만큼의 회전 포함) 커널이 곧 화질이다. 20230831 실측 —
      원본 대비 남는 선명도:

          bilinear 2000px  71.3%      cubic 2000px  79.5%      lanczos 2000px  83.7%
          bilinear 4000px  77.9%      cubic 4000px  87.1%      lanczos 4000px  91.7%

      "지도가 뭉개진다" 는 여기서 온다. 합성(겹친 장수)과는 무관하다 — 같은 지도에서
      겹침 1~2장과 13장 이상의 선명도가 5.5~6.1 로 사실상 같다.

      (VRT 크기를 목표에 맞춰 잡아 '한 번만 보간' 하게 해도 결과가 같다 — GDAL 이 이미
       워핑과 축소를 한 번에 처리한다. 남는 변수는 커널과 출력 크기뿐이다.)
    """
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import transform_bounds

    # 등급도·겹침장수처럼 값이 범주면 섞으면 안 되므로 nearest. 나머지는 lanczos.
    rs = Resampling.nearest if nearest else Resampling.lanczos

    if mode == "maptool":
        # map/run.py `map_overlay` 그대로 — 워핑 없이, 정수배로 솎아 읽고, 축정렬 상자.
        # ⚠ 정수배라 2811px 는 2811//2000 = 1 → 안 줄어든다. 4000px 를 넘어야 1/2 가 된다.
        with rasterio.open(path) as s:
            f = max(max(s.height, s.width) // maxdim, 1)
            a = s.read(out_shape=(s.count, s.height // f, s.width // f), resampling=rs)
            b = transform_bounds(s.crs, WGS84, *s.bounds, densify_pts=21)
        return a.astype(np.float32), b

    from rasterio.vrt import WarpedVRT
    with rasterio.open(path) as src:
        if src.crs and src.crs.to_epsg() == 4326:
            ctx, close = src, False
        else:
            ctx, close = WarpedVRT(src, crs=WGS84, resampling=rs), True
        try:
            f = max(max(ctx.height, ctx.width) / maxdim, 1.0)
            h, w = max(int(ctx.height / f), 1), max(int(ctx.width / f), 1)
            a = ctx.read(out_shape=(ctx.count, h, w), resampling=rs)
            b = tuple(ctx.bounds)
        finally:
            if close:
                ctx.close()
    return a.astype(np.float32), b


# ══════════════════════════════════════════════════════════════════════
# 격자 · 고정 마스크 — scum/ 이 쓴다
# ══════════════════════════════════════════════════════════════════════
# 굽기 산출은 촬영일마다 격자가 다르다 (그날 비행 범위로 잘리므로). 반면 도로·호수
# 마스크는 **지역의 고정물**이라 한 번 그려 재사용한다. 둘을 만나게 하려면 화소가 아니라
# **좌표**로 맞춰야 한다 — 그래서 마스크도 좌표 박힌 GeoTIFF 로 두고 여기서 재투영한다.
def grid(path):
    """(res, e0, n1, H, W) — 북향 격자의 해상도·좌상단·크기."""
    import rasterio
    with rasterio.open(path) as s:
        t = s.transform
        return abs(t.a), t.c, t.f, s.height, s.width


def write_mask(path, mask, e0, n1, res, crs=UTM):
    """이진 마스크를 좌표 박아 저장한다 (uint8 · 1=참)."""
    import os

    import rasterio
    from rasterio.transform import Affine

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    a = np.asarray(mask).astype("uint8")
    with rasterio.open(path, "w", driver="GTiff", height=a.shape[0], width=a.shape[1],
                       count=1, dtype="uint8", crs=crs,
                       transform=Affine(res, 0.0, e0, 0.0, -res, n1),
                       nodata=0, compress="deflate", tiled=True) as d:
        d.write(a, 1)
    return path


def read_mask(path, ref, log=None):
    """마스크 GeoTIFF 를 기준 격자 `ref=(res, e0, n1, H, W)` 위에서 bool 로 읽는다.

    격자가 같으면 그대로, 다르면 좌표 기준 **최근접** 재투영이다 (이진이라 섞으면 안 된다).
    """
    import os

    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import Affine
    from rasterio.warp import reproject

    res, e0, n1, H, W = ref
    with rasterio.open(path) as src:
        if (src.height, src.width) == (H, W) and abs(src.transform.c - e0) < 1e-6 \
                and abs(src.transform.f - n1) < 1e-6 and abs(abs(src.transform.a) - res) < 1e-9:
            return src.read(1) > 0
        dst = np.zeros((H, W), np.uint8)
        reproject(source=(src.read(1) > 0).astype(np.uint8), destination=dst,
                  src_transform=src.transform, src_crs=src.crs,
                  dst_transform=Affine(res, 0.0, e0, 0.0, -res, n1), dst_crs=UTM,
                  resampling=Resampling.nearest)
    if log:
        log("      마스크 재투영 %s  %dx%d → %dx%d"
            % (os.path.basename(path), src.width, src.height, W, H))
    return dst > 0
