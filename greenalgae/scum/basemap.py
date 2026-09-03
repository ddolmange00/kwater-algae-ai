# -*- coding: utf-8 -*-
"""위성 배경 굽기 — 타일을 받아 **우리 격자 한 장**으로 박아 둔다.

    python greenalgae/scum/basemap.py                    배경을 굽는다 (구워진 촬영일 전부의 합집합 격자)
    python greenalgae/scum/basemap.py --force            이미 있어도 다시 굽는다
    python greenalgae/scum/basemap.py 20220831 --only    그 촬영일 격자만으로

## 왜 굽나 — 두 몫을 한다

**① 초안 마스크의 재료.** `automask.py` 가 이 배경에서 호수를 뽑고, `mask.py` 편집기가
이 배경 위에 그 초안을 얹어 사람이 다듬게 한다.

**② 폐쇄망 배경지도.** 지금 `web/app/js/mapview.js` 가 Esri 를 실시간으로 물어오는데
납품 환경에서는 안 열린다. Leaflet CDN 하나 때문에 지도가 통째로 안 뜨던 것과 같은
자리다. 구워 둔 배경을 얹으면 된다.

## 크기 — 이것 때문에 폐쇄망이 문제가 아니게 된다

회남 수역(1.88 × 1.86 km)이 z18 로 **361 장 · 12 초 · 구운 뒤 8.2 MB** 다. 수역당 한
번이고, 마스크 제작은 원래 납품 현장이 아니라 사무실에서 하는 일이다. 완성된
`lake_mask.tif` 만 들고 들어가면 된다.

## 좌표로 만난다

`mask.py` 머리말과 같은 규약이다. 타일은 WebMercator(EPSG:3857), 우리 굽기는
UTM 52N 이다. 화소로 맞추면 틀리고 **좌표로** 맞추면 맞는다 — `rasterio.warp.reproject`
가 처리한다. 결과는 기준 격자와 화소 대 화소로 겹친다.

## 출처 표기

Esri 이용조건이다. `mapview.js` 가 화면에 다는 것과 같은 문자열을 `.txt` 로 같이 둔다.
**지우지 말 것.**
"""
from __future__ import annotations

import concurrent.futures as _cf
import json
import math
import os
import sys
import time
import urllib.request

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from greenalgae import paths, raster                             # noqa: E402
from greenalgae.console import use_stdout_utf8                   # noqa: E402

TILE_PX = 256
MERC = "EPSG:3857"          # 타일이 사는 좌표계 (WebMercator). 우리 격자는 paths.UTM
UA = "kwater-algae-mapping/1.0 (basemap bake; contact: repository owner)"

# ── 타일 바탕 ────────────────────────────────────────────────────────
# maxNative 를 꼭 준다 — Esri 는 이 지역 z19 부터 "Map data not yet available" 이다
# (mapview.js:22 가 같은 것을 경고한다).
SOURCES = {
    "esri": {
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/"
               "World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "max_z": 18,
        "cite": "Esri, Maxar, Earthstar Geographics",
        "name": "Esri 위성",
    },
}
DEFAULT_SOURCE = "esri"
DEFAULT_PAD_M = 150.0        # 수역 경계 바깥 여유 — 물가선이 밖으로 나갈 여지를 준다


# ══════════════════════════════════════════════════════════════════════
# 경로 — 고정마스크와 같은 자리에 산다 (수역당 한 벌)
# ══════════════════════════════════════════════════════════════════════
def basemap_tif(region=None, source=DEFAULT_SOURCE):
    """`<fixed>/<source>_base.tif` — 물 마스크(`paths.mask_tif`) 옆에 산다."""
    base = os.path.dirname(paths.mask_tif("lake", region))
    return os.path.join(base, "%s_base.tif" % source)


def extent_path(region=None):
    """`<fixed>/extent.json` — 사람이 지도에서 그린 마스킹 범위 (WGS84 사각형)."""
    return os.path.join(os.path.dirname(paths.mask_tif("lake", region)), "extent.json")


def load_extent(region=None):
    """{w, s, e, n, res, at} 또는 None."""
    p = extent_path(region)
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if all(k in d for k in ("w", "s", "e", "n")) else None
    except (OSError, ValueError):
        return None


def save_extent(w, s, e, n, region=None, res=1.0):
    """범위를 저장한다. → 그 격자 (res, e0, n1, H, W). 사각형이 뒤집혔거나 너무 크면 SystemExit."""
    w, s, e, n = (float(v) for v in (w, s, e, n))
    if not (w < e and s < n):
        raise SystemExit("사각형이 뒤집혀 있습니다 (w<e · s<n 이어야)")
    ext = {"w": w, "s": s, "e": e, "n": n, "res": float(res),
           "at": time.strftime("%Y-%m-%dT%H:%M:%S+09:00")}
    g = extent_grid(ext)
    km2 = g[3] * g[4] * g[0] * g[0] / 1e6
    if km2 > 150:
        raise SystemExit("범위가 너무 큽니다 (%.0f km²) — 150 km² 안으로 잡으십시오" % km2)
    p = extent_path(region)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(ext, f, ensure_ascii=False, indent=2)
    return g


def extent_grid(ext, res=None):
    """WGS84 사각형 → UTM 격자 (res, e0, n1, H, W). 화소 경계를 res 단위로 맞춘다."""
    from rasterio.warp import transform_bounds

    res = float(res or ext.get("res") or 1.0)
    left, bottom, right, top = transform_bounds(paths.WGS84, paths.UTM,
                                                ext["w"], ext["s"], ext["e"], ext["n"])
    e0 = math.floor(left / res) * res
    n1 = math.ceil(top / res) * res
    W = int(math.ceil((right - e0) / res))
    H = int(math.ceil((n1 - bottom) / res))
    return (res, e0, n1, H, W)


def bounds_wgs84(region=None, source=DEFAULT_SOURCE):
    """구운 배경의 경계 [w, s, e, n] (WGS84). 없으면 None — 화면이 미리보기를 지도에 얹을 때."""
    import rasterio
    from rasterio.warp import transform_bounds

    p = basemap_tif(region, source)
    if not os.path.exists(p):
        return None
    with rasterio.open(p) as s:
        b = s.bounds
    return [round(float(v), 7) for v in transform_bounds(paths.UTM, paths.WGS84, b.left, b.bottom, b.right, b.top)]


def same_grid(path, ref):
    """GeoTIFF 의 격자가 `ref` 와 같은가."""
    if not os.path.exists(path):
        return False
    g = raster.grid(path)
    return (abs(g[0] - ref[0]) < 1e-9 and abs(g[1] - ref[1]) < 1e-6 and abs(g[2] - ref[2]) < 1e-6
            and g[3] == ref[3] and g[4] == ref[4])


def cache_dir(region=None, source=DEFAULT_SOURCE):
    return os.path.join(paths.ROOT, "web", "_cache", "tiles", str(region or paths.REGION), source)


# ══════════════════════════════════════════════════════════════════════
# 기준 격자
# ══════════════════════════════════════════════════════════════════════
def grid_of(date=None, tif=None, region=None, union=True):
    """배경을 박을 격자 (res, e0, n1, H, W).

    **사람이 지도에서 그린 범위(`extent.json`)가 있으면 그것이 격자다.** 수역이 어디까지인지는
    비행 범위가 아니라 사람이 정하는 것이 맞다 — 비행이 안 닿은 호수 끝도 마스크에 있어야
    다음 비행에서 그대로 쓰인다.

    범위가 없으면 **모든 촬영일 굽기 범위의 합집합**이다. 한 촬영일 격자로 구우면 비행 범위가
    더 넓은 다른 촬영일의 물이 마스크 밖으로 떨어진다 — 회남 2022 격자로 구운 마스크가
    2023 비행(더 넓다)의 물 27 ha 를 못 덮은 적이 있다.

    `date` 나 `tif` 를 주면 그것도 합집합에 넣는다 (`union=False` 면 그것만).
    화소 크기는 가장 잘게 구운 것을 따른다.
    """
    if union:
        ext = load_extent(region)
        if ext:
            return extent_grid(ext)
    cands = []
    if tif:
        cands.append(tif)
    if date:
        cands.append(os.path.join(paths.out_dir(date), "map_rgb.tif"))
    if union or not cands:
        for d in paths.dates_in(paths.SRC_OUT):
            q = os.path.join(paths.out_dir(d), "map_rgb.tif")
            if os.path.exists(q):
                cands.append(q)
        for q in (basemap_tif(region), paths.mask_tif("lake", region)):
            if os.path.exists(q):
                cands.append(q)
    cands = [q for q in dict.fromkeys(cands) if os.path.exists(q)]
    if not cands:
        raise SystemExit(
            "기준 격자를 못 찾습니다.\n"
            "  → 촬영일 하나를 먼저 구우십시오 (python greenalgae/build.py <날짜>)\n"
            "     또는 --tif 로 기준 GeoTIFF 를 직접 주십시오.")
    grids = [raster.grid(q) for q in cands]
    if len(grids) == 1:
        return grids[0]
    res = min(g[0] for g in grids)
    e0 = min(g[1] for g in grids)
    n1 = max(g[2] for g in grids)
    e1 = max(g[1] + g[4] * g[0] for g in grids)
    n0 = min(g[2] - g[3] * g[0] for g in grids)
    # 격자를 res 단위로 맞춘다 — 촬영일 격자와 화소가 어긋나지 않게
    e0 = math.floor(e0 / res) * res
    n1 = math.ceil(n1 / res) * res
    W = int(math.ceil((e1 - e0) / res))
    H = int(math.ceil((n1 - n0) / res))
    return (res, e0, n1, H, W)


# ══════════════════════════════════════════════════════════════════════
# 타일
# ══════════════════════════════════════════════════════════════════════
def _deg2tile(lon, lat, z):
    la = math.radians(lat)
    return ((lon + 180.0) / 360.0 * 2 ** z,
            (1.0 - math.log(math.tan(la) + 1 / math.cos(la)) / math.pi) / 2.0 * 2 ** z)


def _tile_range(bounds_wgs84, z):
    w, s, e, n = bounds_wgs84
    x0, y0 = _deg2tile(w, n, z)
    x1, y1 = _deg2tile(e, s, z)
    return int(math.floor(x0)), int(math.floor(x1)), int(math.floor(y0)), int(math.floor(y1))


def _fetch_one(url_tpl, cdir, z, x, y, tries=4):
    """한 장. 이미 받아 둔 것은 그대로 쓴다 — 다시 구울 때 네트워크를 안 탄다."""
    p = os.path.join(cdir, "%d_%d_%d.jpg" % (z, x, y))
    if os.path.exists(p) and os.path.getsize(p) > 0:
        return p, True
    url = url_tpl.format(z=z, x=x, y=y)
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                body = r.read()
            if len(body) < 200:                     # 빈 타일·오류쪽지
                raise IOError("본문이 %d 바이트" % len(body))
            with open(p, "wb") as f:
                f.write(body)
            return p, False
        except Exception as exc:
            if attempt == tries - 1:
                return None, False
            time.sleep(1.2 * (attempt + 1))         # 남의 서버다 — 물러섰다 다시
    return None, False


def fetch(bounds_wgs84, z, region=None, source=DEFAULT_SOURCE, workers=6, log=print):
    """범위 안 타일을 전부 받아 캐시에 둔다. → (받은 목록, 실패 수, 타일범위)"""
    spec = SOURCES[source]
    cdir = cache_dir(region, source)
    os.makedirs(cdir, exist_ok=True)
    x0, x1, y0, y1 = _tile_range(bounds_wgs84, z)
    jobs = [(z, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    log("  타일 %d장 (z%d · x %d~%d · y %d~%d)" % (len(jobs), z, x0, x1, y0, y1))

    t0, done, cached, miss = time.time(), 0, 0, 0
    with _cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for p, hit in ex.map(lambda a: _fetch_one(spec["url"], cdir, *a), jobs):
            done += 1
            cached += int(hit)
            miss += int(p is None)
            if done % 80 == 0 or done == len(jobs):
                log("    %d/%d  (%.0f초)" % (done, len(jobs), time.time() - t0))
    if miss:
        log("  ⚠ %d장을 못 받았습니다 — 그 자리는 검게 남습니다" % miss)
    log("  받기 끝 %.0f초 (캐시에서 %d장)" % (time.time() - t0, cached))
    return jobs, miss, (x0, x1, y0, y1)


# ══════════════════════════════════════════════════════════════════════
# 굽기
# ══════════════════════════════════════════════════════════════════════
def bake(date=None, tif=None, region=None, source=DEFAULT_SOURCE, z=None,
         pad_m=DEFAULT_PAD_M, out=None, force=False, union=True, log=print):
    """타일을 받아 기준 격자 위 RGB GeoTIFF 한 장으로. → 그 경로"""
    from PIL import Image
    from rasterio.transform import Affine
    from rasterio.warp import Resampling, reproject, transform_bounds

    spec = SOURCES[source]
    z = int(z or spec["max_z"])
    out = out or basemap_tif(region, source)
    res, e0, n1, H, W = grid_of(date, tif, region, union=union)
    if os.path.exists(out) and not force:
        if same_grid(out, (res, e0, n1, H, W)):
            log("  이미 있습니다: %s  (--force 로 다시 굽습니다)" % out)
            return out
        log("  격자가 달라졌습니다 (범위를 바꿨거나 촬영일이 늘었다) — 다시 굽습니다")

    left, top = e0, n1
    right, bottom = e0 + W * res, n1 - H * res
    wgs = transform_bounds(paths.UTM, paths.WGS84,
                           left - pad_m, bottom - pad_m, right + pad_m, top + pad_m)
    log("  격자 %dx%d @ %.1f m · 여유 %.0f m" % (W, H, res, pad_m))

    jobs, miss, (x0, x1, y0, y1) = fetch(wgs, z, region, source, log=log)

    # ── WebMercator 모자이크 ──────────────────────────────────────────
    cdir = cache_dir(region, source)
    MW, MH = (x1 - x0 + 1) * TILE_PX, (y1 - y0 + 1) * TILE_PX
    mos = np.zeros((3, MH, MW), np.uint8)
    for (zz, x, y) in jobs:
        p = os.path.join(cdir, "%d_%d_%d.jpg" % (zz, x, y))
        if not os.path.exists(p):
            continue
        a = np.array(Image.open(p).convert("RGB"))
        r0, c0 = (y - y0) * TILE_PX, (x - x0) * TILE_PX
        mos[:, r0:r0 + TILE_PX, c0:c0 + TILE_PX] = a.transpose(2, 0, 1)

    ORG = math.pi * 6378137.0                      # WebMercator 반폭 (m)
    mpp = 2 * ORG / (TILE_PX * 2 ** z)
    src_T = Affine(mpp, 0, -ORG + x0 * TILE_PX * mpp,
                   0, -mpp, ORG - y0 * TILE_PX * mpp)

    # ── 우리 격자로 ─────────────────────────────────────────────────
    dst = np.zeros((3, H, W), np.uint8)
    dst_T = Affine(res, 0.0, e0, 0.0, -res, n1)
    for i in range(3):
        reproject(mos[i], dst[i],
                  src_transform=src_T, src_crs=MERC,
                  dst_transform=dst_T, dst_crs=paths.UTM,
                  resampling=Resampling.bilinear)

    _write_rgb(out, dst, e0, n1, res)
    _write_meta(out, source, z, mpp, len(jobs), miss, spec)
    log("  배경: %s  (%.1f MB · %dx%d @ %.1f m · z%d ≈ %.2f m/px)"
        % (out, os.path.getsize(out) / 1e6, W, H, res, z, mpp))
    return out


def load(region=None, source=DEFAULT_SOURCE, ref=None):
    """구워 둔 배경을 (H,W,3) uint8 로. 없으면 None (부르는 쪽이 없는 대로 돈다).

    `ref=(res, e0, n1, H, W)` 를 주면 그 격자 위로 — 같으면 그대로, 다르면 좌표 기준
    **쌍선형** 재투영이다 (`raster.read_mask` 와 같은 규약. 배경은 연속값이라 섞어도 된다).
    편집기가 그날 굽기 격자 위에서 열릴 때 이 길로 온다.
    """
    import rasterio
    from rasterio.transform import Affine
    from rasterio.warp import Resampling, reproject

    p = basemap_tif(region, source)
    if not os.path.exists(p):
        return None
    with rasterio.open(p) as s:
        if ref is None:
            return s.read().transpose(1, 2, 0)
        res, e0, n1, H, W = ref
        same = ((s.height, s.width) == (H, W) and abs(s.transform.c - e0) < 1e-6
                and abs(s.transform.f - n1) < 1e-6 and abs(abs(s.transform.a) - res) < 1e-9)
        if same:
            return s.read().transpose(1, 2, 0)
        dst = np.zeros((3, H, W), np.uint8)
        for i in range(3):
            reproject(s.read(i + 1), dst[i],
                      src_transform=s.transform, src_crs=s.crs,
                      dst_transform=Affine(res, 0.0, e0, 0.0, -res, n1), dst_crs=paths.UTM,
                      resampling=Resampling.bilinear)
    return dst.transpose(1, 2, 0)


def status(region=None, source=DEFAULT_SOURCE):
    """화면이 「배경이 있나 · 언제 받았나」를 물을 자리."""
    p = basemap_tif(region, source)
    if not os.path.exists(p):
        return {"ok": False, "path": p, "source": source}
    meta = {}
    mp = p + ".json"
    if os.path.exists(mp):
        try:
            with open(mp, encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            pass
    st = os.stat(p)
    return {"ok": True, "path": p, "source": source,
            "mb": round(st.st_size / 1e6, 1),
            "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            **meta}


# ── 쓰기 ────────────────────────────────────────────────────────────
def _write_rgb(path, arr, e0, n1, res):
    """RGB uint8 3밴드. `raster.write` 는 float32 판정용이라 여기서 따로 쓴다."""
    import rasterio
    from rasterio.transform import Affine

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff",
                       height=arr.shape[1], width=arr.shape[2], count=3,
                       dtype="uint8", crs=paths.UTM,
                       transform=Affine(res, 0.0, e0, 0.0, -res, n1),
                       compress="deflate", predictor=2, tiled=True) as d:
        d.write(arr)


def _write_meta(path, source, z, mpp, tiles, miss, spec):
    """언제 · 어디서 · 몇 장. 출처 표기는 이용조건이라 같이 남긴다 — 지우지 말 것."""
    meta = {"source": source, "name": spec["name"], "zoom": z,
            "m_per_px": round(mpp, 3), "tiles": tiles, "missing": miss,
            "cite": spec["cite"],
            "at": time.strftime("%Y-%m-%dT%H:%M:%S+09:00")}
    with open(path + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    with open(os.path.join(os.path.dirname(path), "ATTRIBUTION.txt"), "w",
              encoding="utf-8") as f:
        f.write("%s\n%s\n\n화면에 이 표기를 다는 것이 이용조건이다. 지우지 말 것.\n"
                % (spec["name"], spec["cite"]))


# ══════════════════════════════════════════════════════════════════════
def main():
    import argparse

    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="위성 배경 굽기 — 타일을 우리 격자 한 장으로")
    ap.add_argument("date", nargs="?", help="합집합에 넣을 촬영일 YYYYMMDD (없으면 구워진 촬영일 전부)")
    ap.add_argument("--tif", help="합집합에 넣을 기준 GeoTIFF")
    ap.add_argument("--only", action="store_true", help="합집합을 안 잡고 준 것(date · --tif)만 쓴다")
    ap.add_argument("--region", default=None, help="수역 (기본 %s)" % paths.REGION)
    ap.add_argument("--source", default=DEFAULT_SOURCE, choices=tuple(SOURCES))
    ap.add_argument("--zoom", type=int, default=None, help="타일 줌 (기본 바탕별 최대)")
    ap.add_argument("--pad", type=float, default=DEFAULT_PAD_M, help="바깥 여유 m (기본 %g)" % DEFAULT_PAD_M)
    ap.add_argument("--out", default=None)
    ap.add_argument("--force", action="store_true", help="이미 있어도 다시 굽는다")
    a = ap.parse_args()

    if a.only and not a.date and not a.tif:
        ap.error("--only 는 촬영일이나 --tif 와 같이 씁니다")
    bake(a.date, a.tif, a.region, a.source, a.zoom, a.pad, a.out, a.force, union=not a.only)


if __name__ == "__main__":
    main()
