# -*- coding: utf-8 -*-
"""score.tif 를 읽는 곳. **면적은 여기서만 센다.**

읽는 방식이 둘이라 파일을 나눴다.

    원본 격자(UTM 52N)   면적·거리·좌표     1화소 = res² m² 라 셈이 정확하다
    4326 워핑            화면에 얹을 PNG    Leaflet imageOverlay 가 위경도 축 정렬이라

`greenalgae/raster.py` 가 rasterio 를 아는 유일한 곳이므로 워핑은 거기에 맡긴다.

## 물 마스크 게이트 — 색인은 마스크 안만 센다

규칙식·AI 는 그날 NDWI 가 물이라 한 곳이면 호수 밖(논·저수지·젖은 밭·건물 그림자)도
판정한다. 그 값이 면적·핫스팟·등급·경보에 들어가면 상황실이 호수 밖으로 사람을 보낸다.
판정 파일(`ai.tif`·`score.tif`)은 손대지 않고 **읽을 때** 물 마스크(`greenalgae/scum/fixed/`)로
자른다 — 면적(`native`)과 화면 그림(`grade_png`) 둘 다. 마스크가 없는 수역은 예전처럼
NDWI 그대로다 (없는 것을 지어내지 않는다). 마스크를 고치면 `index.py --all` 로 다시 굽는다.
"""
from __future__ import annotations

import os

import numpy as np

from .. import grade, methods
from greenalgae.paths import RGB_OUT, RGB_SRC, RGB_VIEW, SRC_OUT

BANDS = ("<판정>", "score_std", "count", "water", "alpha")   # greenalgae/compose 산출 규약
# 판정마다 파일이 다르고 밴드 배치는 같다 — 이름만 바꿔 끼운다 (greenalgae/service/methods.py).


def path_of(date, method=methods.PRIMARY):
    return os.path.join(SRC_OUT, date, methods.get(method)["file"])


def has(date, method=methods.PRIMARY):
    return os.path.exists(path_of(date, method))


def available(date):
    """그 날 실제로 구워진 판정 방식 (파일이 있으면 뜨고 없으면 조용히 빠진다)."""
    return [m for m in methods.ids() if has(date, m)]


# ── 원본 격자 ────────────────────────────────────────────────────────
def native(date, method=methods.PRIMARY):
    """UTM 원본 그대로. 면적·거리·좌표 계산은 전부 이 격자에서."""
    import rasterio
    with rasterio.open(path_of(date, method)) as s:
        a = s.read()
        T, crs = s.transform, s.crs
    val, std, cnt, water, alpha = a
    valid = (alpha > 0) & np.isfinite(val)
    wet = (water > 0.5) & (alpha > 0)
    lake = lake_native(T, val.shape)
    if lake is not None:                       # 물 마스크 게이트 (머리말)
        valid &= lake
        wet &= lake
    # 수면과 '판정이 값을 준 곳' 은 다르다. 규칙식은 물이면 어디나 값을 주지만
    # **AI 는 녹조가 아니라고 본 물에는 값을 안 준다**(게이트). 그때 물 면적까지 같이
    # 줄면 화면의 '수면 N ha'(app.js:575)가 녹조 면적으로 바뀌어 버린다.
    #   water  판정이 값을 준 물   — 등급·면적·핫스팟은 여기서 센다
    #   wet    물 밴드 그대로       — 수면 면적·판정 간 대조는 여기서 센다
    return {
        "method": method,
        "val": val, "std": std, "count": cnt,
        "water": (water > 0.5) & valid, "wet": wet, "valid": valid,
        "T": T, "crs": crs, "res": abs(T.a),
        "shape": val.shape,
        "lake_gated": lake is not None,
    }


def lake_native(T, shape):
    """물 마스크를 이 격자 위 bool 로. 없으면 None (게이트 없이 예전처럼 돈다)."""
    from greenalgae import paths
    from greenalgae.scum import mask as scum_mask
    if not os.path.exists(paths.mask_tif("lake")):
        return None
    return scum_mask.load("lake", (abs(T.a), T.c, T.f, shape[0], shape[1]))


def lake_warped(bounds, shape):
    """물 마스크를 화면용 4326 격자(`bounds`=[w,s,e,n] · `shape`) 위 bool 로. 없으면 None."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject
    from greenalgae import paths
    p = paths.mask_tif("lake")
    if not os.path.exists(p):
        return None
    w, s, e, n = bounds
    dst = np.zeros(shape, np.uint8)
    with rasterio.open(p) as src:
        reproject(source=(src.read(1) > 0).astype(np.uint8), destination=dst,
                  src_transform=src.transform, src_crs=src.crs,
                  dst_transform=from_bounds(w, s, e, n, shape[1], shape[0]), dst_crs="EPSG:4326",
                  resampling=Resampling.nearest)
    return dst > 0


def px_area_ha(d, n):
    return float(n) * d["res"] * d["res"] / 10000.0


def to_utm(d, col, row):
    """화소 중심 → UTM (E, N)."""
    T = d["T"]
    return T.c + (np.asarray(col, float) + 0.5) * T.a, T.f + (np.asarray(row, float) + 0.5) * T.e


def to_lonlat(d, e, n):
    from rasterio.warp import transform
    lon, lat = transform(d["crs"], "EPSG:4326",
                         np.atleast_1d(e).tolist(), np.atleast_1d(n).tolist())
    return lon, lat


def from_lonlat(d, lon, lat):
    from rasterio.warp import transform
    e, n = transform("EPSG:4326", d["crs"],
                     np.atleast_1d(lon).tolist(), np.atleast_1d(lat).tolist())
    return np.asarray(e), np.asarray(n)


def erode_water(d, metres):
    """물마스크를 물가에서 metres 만큼 깎는다 (`viewer/render._erode` 와 같은 연산).

    깎는 것은 **물가**이므로 물 밴드(`wet`)를 깎고 판정이 값을 준 곳과 만난다.
    판정 영역(`water`)을 직접 깎으면 AI 처럼 값이 듬성한 판정에서 **녹조 덩어리마다
    테두리 10 m 가 깎여** 작은 덩어리가 통째로 사라진다 — 물가 오탐과 무관한 손실이다.
    규칙식은 wet == water 라 결과가 예전과 같다.
    """
    px = int(round(metres / max(d["res"], 1e-6)))
    if px < 1:
        return d["water"]
    from scipy import ndimage
    return ndimage.binary_erosion(d["wet"], iterations=px) & d["water"]


# ── 화면용 PNG ───────────────────────────────────────────────────────
def grade_png(date, method=methods.PRIMARY, maxdim=1800, shore_m=0.0):
    """판정값을 **연속 색**으로 칠한 PNG + 경계 [w, s, e, n] (EPSG:4326).

    등급으로 잘라 칠하지 않는다 — 경계 한 칸 차이가 색을 통째로 바꾸면 실제로는 이어진
    분포가 계단으로 보인다. 색은 `grade.RAMP` (파랑→빨강)이고 구간은 **고정**이라
    촬영일이 달라도 같은 값이면 같은 색이다.

    낮은 값일수록 옅게 칠해(`grade.ALPHA_LO~HI`) 밑에 깔린 원본이 비친다.

    `shore_m > 0` 이면 물가를 그만큼 깎고 그린다. 화면에도 손잡이가 있어야 하는 이유 —
    20230831 실측으로 짙음이상 28.78 ha 중 **8.68 ha(30%)가 물가 10 m 띠 안**이고,
    그 띠는 물·육지가 섞여 육지 식생의 RedEdge 가 들어온 곳이다. 걷어낸 그림과 안 걷어낸
    그림을 **둘 다 볼 수 있어야** 관리자가 오탐인지 실제 연안 녹조인지 가른다.

    ⚠ 값 경계가 뭉개지면 안 되므로 nearest 로 워핑한다 (물/육지 마스크가 섞이면 안 된다).
    """
    from greenalgae import raster
    from greenalgae.viewer.render import png_bytes

    a, b = raster.read(path_of(date, method), maxdim=maxdim, mode="warp", nearest=True)
    val, water, alpha = a[0], a[3] > 0.5, a[4] > 0
    if shore_m > 0:
        px_m = _px_m(b, val.shape)
        k = int(round(shore_m / max(px_m, 1e-6)))
        if k >= 1:
            from scipy import ndimage
            water = ndimage.binary_erosion(water, iterations=k)
    m = np.isfinite(val) & water & alpha
    lake = lake_warped(b, val.shape)
    if lake is not None:                       # 물 마스크 게이트 — 숫자와 그림이 같은 범위를 본다
        m &= lake

    t = grade.norm(np.where(m, val, 0.0), method)
    rgb = grade.ramp_rgb(t)
    al = np.where(m, grade.ALPHA_LO + (grade.ALPHA_HI - grade.ALPHA_LO) * t, 0.0)
    return png_bytes(rgb, al), [round(float(x), 8) for x in b]


def scum_png(date, maxdim=1800, rgba=(124, 77, 255, 210)):
    """수면 집적(스컴)만 한 색으로 칠한 PNG + 경계 (`greenalgae/scum/detect.find`).

    등급 그림 위에 겹쳐 볼 것이라 **한 색 · 반투명**이다. 등급 눈금(하늘→연두→주황→
    빨강)에 없는 **보라**를 쓴다 — 자홍은 심각 빨강과 붙어 보였다.

    세 굽기를 **같은 maxdim 으로 워핑**해 같은 격자에 놓는다 — 따로 읽으면 한 화소씩
    어긋난다. 하나라도 없으면 (None, None).
    """
    import os

    from greenalgae import paths, raster
    from greenalgae.viewer.render import png_bytes
    from greenalgae.scum import detect as scum_detect

    rgb_p = os.path.join(paths.out_dir(date), "map_rgb.tif")
    if not (has(date, "ai") and has(date, "ndci") and os.path.exists(rgb_p)):
        return None, None
    ai, b = raster.read(path_of(date, "ai"), maxdim=maxdim, mode="warp", nearest=True)
    nd, _ = raster.read(path_of(date, "ndci"), maxdim=maxdim, mode="warp", nearest=True)
    cr, _ = raster.read(rgb_p, maxdim=maxdim, mode="warp", nearest=True)
    if not (ai.shape[1:] == nd.shape[1:] == cr.shape[1:]):
        return None, None

    algae = np.isfinite(ai[0]) & (ai[4] > 0)
    lake = lake_warped(b, algae.shape)
    if lake is not None:
        algae &= lake
    m = scum_detect.find(algae, cr[0], cr[1], nd[0], valid=(ai[4] > 0))

    rgbv = np.zeros(m.shape + (3,), np.float32)
    for i in range(3):
        rgbv[..., i] = rgba[i] / 255.0
    al = np.where(m, rgba[3] / 255.0, 0.0)
    return png_bytes(rgbv, al), [round(float(x), 8) for x in b]


def _px_m(bounds, shape):
    """워핑된 격자의 화소 크기(m) — 위경도라 위도로 환산한다."""
    w, s, e, n = bounds
    lat = (s + n) / 2.0
    return (e - w) * 111320.0 * np.cos(np.radians(lat)) / max(shape[1], 1)


RGB_MAXDIM = 1400      # 사진이라 PNG 가 커진다 — 판정 레이어(1800)보다 줄인다
RGB_GAMMA = 1.6        # 밴드별 스트레치가 밝기를 이미 맞추므로 살짝만 든다


def rgb_png(date, maxdim=RGB_MAXDIM):
    """드론 **원본 RGB** 정사영상 → PNG. 관리자가 육안으로 보는 그림이다.

    판정을 안 믿을 근거는 대부분 원본에 있다 — 물가인지, 부유물인지, 태양반사인지.

    ## 판정과 **같은 굽기(v1 반사율)** 에서 가져온다

    그림만 map-tool 굽기(v3)에서 가져오던 때가 있었는데, 2022 촬영일에서 색이 깨졌다 —
    map-tool 은 2022 카메라(DA03-2002389-MS) 밴드계수가 `calib/bands.json` 에 **미확정**이라
    무시하고 `mode="dls"` 로 떨어진다. 벤더 All.tif 를 참값으로 대조한 20220831 물 화소:

        참값(All.tif)   G/R 1.83 · B/R 1.44
        map-tool 굽기         G/R 1.69 · B/R 1.00      ← Blue 가 참값의 69% → 도로가 노랗다
        v1 반사율       G/R 9.78 · B/R 4.71      ← 이득 미보정

    그래서 그림도 판정과 같은 굽기를 쓴다. 촬영일마다 출처가 갈리지 않는다.

    ## 스트레치는 **밴드마다 따로** (이득을 지운다)

    v1 반사율은 밴드 이득이 서로 안 맞춰져 있어 R:G:B 가 실제 색이 아니다 —
    20230904 물 화소 R 0.139 · G 1.474 · B 0.511 (G/R 10.6배 · Green 이 상한 1 초과).
    한 눈금으로 늘여 그 비율을 '보존'하면 초록 한 장이 나올 뿐이다. 보존할 것이 없는
    것을 보존하는 셈이라, 밴드마다 자기 2~98% 로 늘여 이득을 지운다. 그러면 탁수 띠·
    녹조 무늬가 명암 차이로 드러난다 (`viewer/render._rgb` 와 같은 규칙).

    ⚠ 색상비는 못 믿는다 — 나대지가 분홍빛으로 뜨는 것이 그 대가다. 물 위에서 무엇이
      떠 있는지를 보는 그림이지, 색으로 무엇인지 가리는 그림이 아니다.
    """
    import io

    from PIL import Image

    from greenalgae import raster

    cand = []
    # 보기용 판(compose/rgbview.py · best-view + 이음새 페더 + 밝기 맞춤 · 0.5 m · uint8)이
    # 있으면 그것이 먼저다 — 수면 무늬가 산다. 화면은 이 PNG 를 개요로만 쓰고 확대는 타일
    # (web/api/rgbtiles.py)로 받는다. 스트레치는 굽기가 이미 했으므로 여기서 다시 하지 않는다.
    cand.append((os.path.join(RGB_OUT, date, "map_rgb_view.tif"), RGB_SRC + "·보기용"))
    if RGB_VIEW != "avg":
        cand.append((os.path.join(RGB_OUT, date, "map_rgb_best.tif"), RGB_SRC + "·최선뷰"))
    cand.append((os.path.join(RGB_OUT, date, "map_rgb.tif"), RGB_SRC))
    cand.append((os.path.join(SRC_OUT, date, "map_rgb.tif"), "판정 굽기"))
    p, src = next(((q, w) for q, w in cand if os.path.exists(q)), (None, None))
    if p is None:
        return None, None, None
    a, b = raster.read(p, maxdim=maxdim, mode="warp")
    rgb, cov = a[:3], a[3] > 0.5
    if p.endswith("map_rgb_view.tif"):
        arr = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8).transpose(1, 2, 0),
                         (cov * 255).astype(np.uint8)])
        img = Image.fromarray(arr, "RGBA").quantize(colors=255, method=Image.FASTOCTREE)
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        return buf.getvalue(), [round(float(x), 8) for x in b], src
    v = rgb[:, cov]
    v = v[np.isfinite(v) & (v > 0)]
    if v.size < 50:
        return None, None, None
    q = np.array([np.percentile(rgb[i][cov][np.isfinite(rgb[i][cov])], [2, 98])
                  for i in range(3)], np.float32)
    lo, hi = q[:, 0][:, None, None], q[:, 1][:, None, None]
    im = np.clip((rgb - lo) / np.maximum(hi - lo, 1e-9), 0, 1).transpose(1, 2, 0) ** (1.0 / RGB_GAMMA)
    arr = np.dstack([(im * 255).astype(np.uint8), (cov * 255).astype(np.uint8)])
    # 사진을 무손실 PNG 로 두면 2 MB 가 넘는다. 256색으로 줄이면 300 KB 대이고
    # 지도 축척에서는 육안 차이가 없다 — 현장에서 LTE 로 받는 그림이다.
    img = Image.fromarray(arr, "RGBA").quantize(colors=255, method=Image.FASTOCTREE)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue(), [round(float(x), 8) for x in b], src
