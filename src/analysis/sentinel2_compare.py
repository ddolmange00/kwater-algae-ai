# -*- coding: utf-8 -*-
"""Sentinel-2 ↔ 드론 정사영상 비교.

드론 촬영 24일 중 Sentinel-2 통과일과 겹치는 날을 뽑아, 같은 수면에서
**같은 정의의 NDCI** 를 계산해 맞대본다. 위성 트랙이 실효가 있는지 판정하는 것이 목적.

밴드 대응 (완전히 같지 않다 — 결과 해석 시 반드시 감안)
    드론 MicaSense  Red 668nm · RedEdge **717nm**
    Sentinel-2      Red(B04) 665nm · RedEdge1(B05) **705nm**

자료 출처
    Sentinel-2 L2A COG (AWS 공개 버킷, 인증 불필요) — Earth Search STAC v1
    반사율 = DN × scale + offset (baseline 04.00 부터 offset −0.1, STAC 에서 읽는다)

사용:
    uv run python src/analysis/sentinel2_compare.py match          # 겹침 + AOI 실측 구름
    uv run python src/analysis/sentinel2_compare.py compare        # 사용가능일 전량 비교
    uv run python src/analysis/sentinel2_compare.py compare 20221019
"""

import datetime as dt
import json
import os
import sys
import urllib.request

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import from_bounds

from _paths import DERIVED, RAW

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")

STAC = "https://earth-search.aws.element84.com/v1/search"
AOI = (127.564, 36.424, 127.596, 36.448)          # 회남 — 드론 24일 촬영범위의 합집합
OUT = os.path.join(DERIVED, "s2_compare")

# SCL(장면분류) 코드 — 3 그림자 · 8,9 구름 · 10 권운 · 6 수체
SCL_CLOUD = (3, 8, 9, 10)
SCL_WATER = 6


def drone_dates():
    return sorted(d for d in os.listdir(RAW)
                  if d.isdigit() and len(d) == 8
                  and os.path.exists(os.path.join(RAW, d, "Analysis", "All.tif")))


def stac_scenes(start="2022-08-01", end="2023-10-31"):
    body = {"collections": ["sentinel-2-l2a"], "bbox": list(AOI), "limit": 200,
            "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z"}
    req = urllib.request.Request(STAC, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "Mozilla/5.0"})
    feats = json.loads(urllib.request.urlopen(req, timeout=60).read())["features"]
    return {f["properties"]["datetime"][:10].replace("-", ""): f for f in feats}


def _window_read(href, band_scale=False):
    """AOI 만 잘라 읽는다. band_scale=True 면 STAC scale/offset 을 적용해 반사율로."""
    with rasterio.open(href) as ds:
        b = transform_bounds("EPSG:4326", ds.crs, *AOI)
        win = from_bounds(*b, transform=ds.transform)
        arr = ds.read(1, window=win)
        prof = dict(crs=ds.crs, transform=ds.window_transform(win),
                    height=arr.shape[0], width=arr.shape[1])
    return arr, prof


def s2_aoi(feat):
    """S2 한 장면에서 AOI 의 NDCI·SCL 을 20m 격자로."""
    def scaled(name):
        # ⚠️ STAC 메타의 offset(−0.1) 을 적용하면 안 된다. AWS 공개 COG 는 이미 보정된 값이다.
        #    실측 근거(20221019·20230909): 식생 Red 가 미적용 0.022(정상) / 적용 −0.078(불가능),
        #    식생 NDVI 가 미적용 0.840(정상) / 적용 3.2(불가능). → scale 만 쓴다.
        a = feat["assets"][name]
        rb = a.get("raster:bands", [{}])[0]
        arr, prof = _window_read(a["href"])
        v = arr.astype("f4") * rb.get("scale", 1e-4)
        v[arr == rb.get("nodata", 0)] = np.nan
        return v, prof

    red, prof = scaled("red")                       # 10m
    re1, prof20 = scaled("rededge1")                # 20m ← 기준 격자
    scl, _ = _window_read(feat["assets"]["scl"]["href"])   # 20m

    # red(10m) → 20m 격자로 평균
    red20 = np.full((prof20["height"], prof20["width"]), np.nan, "f4")
    reproject(red, red20, src_transform=prof["transform"], src_crs=prof["crs"],
              dst_transform=prof20["transform"], dst_crs=prof20["crs"],
              resampling=Resampling.average, src_nodata=np.nan, dst_nodata=np.nan)

    ndci = (re1 - red20) / (re1 + red20)
    return dict(ndci=ndci, scl=scl[:prof20["height"], :prof20["width"]], prof=prof20)


def drone_aoi(day, grid, step=8):
    """드론 All.tif 를 S2 격자로 집계. 반사율을 먼저 평균한 뒤 NDCI 를 만든다(위성과 같은 순서)."""
    base = os.path.join(RAW, day, "Analysis")
    with rasterio.open(os.path.join(base, "All.tif")) as ds:
        h, w = ds.height // step, ds.width // step
        # 밴드 3=Red, 4=RedEdge (1-base)
        red = ds.read(3, out_shape=(1, h, w), resampling=Resampling.average)
        rede = ds.read(4, out_shape=(1, h, w), resampling=Resampling.average)
        tr = ds.transform * ds.transform.scale(ds.width / w, ds.height / h)
        crs = ds.crs
    with rasterio.open(os.path.join(base, "ndwi_b.tif")) as ds:
        wat = ds.read(1, out_shape=(1, h, w), resampling=Resampling.average).astype("f4")
        wat /= 65535.0                               # 0~1 물 점유율

    dst = lambda: np.full((grid["height"], grid["width"]), np.nan, "f4")
    outs = {}
    for name, src in [("red", red), ("rede", rede), ("water", wat)]:
        o = dst()
        reproject(src.astype("f4"), o, src_transform=tr, src_crs=crs,
                  dst_transform=grid["transform"], dst_crs=grid["crs"],
                  resampling=Resampling.average, src_nodata=np.nan, dst_nodata=np.nan)
        outs[name] = o
    outs["ndci"] = (outs["rede"] - outs["red"]) / (outs["rede"] + outs["red"])
    return outs


def spearman(x, y):
    m = np.isfinite(x) & np.isfinite(y)
    x, y = x[m], y[m]
    if len(x) < 10:
        return np.nan, len(x)
    rx = np.argsort(np.argsort(x)).astype(float)
    ry = np.argsort(np.argsort(y)).astype(float)
    return float(np.corrcoef(rx, ry)[0, 1]), len(x)


def match(max_gap=2):
    """드론 24일 × S2 통과일. 씬 구름%가 아니라 **AOI 실측 구름%** 를 낸다."""
    scenes = stac_scenes()
    drones = drone_dates()
    cand = {}
    for d in drones:
        dd = dt.datetime.strptime(d, "%Y%m%d")
        for k in scenes:
            gap = (dt.datetime.strptime(k, "%Y%m%d") - dd).days
            if abs(gap) <= max_gap:
                cand.setdefault(k, []).append((d, gap))
    rows = []
    print(f"{'S2 날짜':<10}{'씬 구름%':>9}{'AOI 구름%':>10}{'AOI 수체%':>10}  대응 드론(Δ일)")
    for k in sorted(cand):
        f = scenes[k]
        scl, _ = _window_read(f["assets"]["scl"]["href"])
        cloud = float(np.isin(scl, SCL_CLOUD).mean() * 100)
        water = float((scl == SCL_WATER).mean() * 100)
        pairs = ", ".join(f"{d}({g:+d})" for d, g in cand[k])
        print(f"{k:<10}{f['properties'].get('eo:cloud_cover', -1):>9.1f}"
              f"{cloud:>10.2f}{water:>10.2f}  {pairs}")
        rows.append(dict(s2=k, scene_cloud=f["properties"].get("eo:cloud_cover"),
                         aoi_cloud=cloud, aoi_water=water,
                         drones=[{"date": d, "gap": g} for d, g in cand[k]]))
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "매칭.json"), "w", encoding="utf-8") as fp:
        json.dump(rows, fp, ensure_ascii=False, indent=1)
    return rows


def compare(pairs):
    """(드론일, S2일) 쌍마다 수면 NDCI 를 맞댄다."""
    scenes = stac_scenes()
    os.makedirs(OUT, exist_ok=True)
    print(f"{'드론일':<10}{'S2일':<10}{'Δ':>3}{'비교화소':>8}"
          f"{'드론NDCI중앙':>13}{'S2 NDCI중앙':>12}{'ρ':>8}{'p근사':>9}"
          f"{'상위10%재현율':>13}")
    rows = []
    for dday, sday in pairs:
        feat = scenes[sday]
        s2 = s2_aoi(feat)
        dr = drone_aoi(dday, s2["prof"])
        ok = ((s2["scl"] == SCL_WATER) & (dr["water"] > 0.9)
              & np.isfinite(s2["ndci"]) & np.isfinite(dr["ndci"]))
        n = int(ok.sum())
        if n < 10:
            print(f"{dday:<10}{sday:<10}{'':>3}{n:>8}   비교화소 부족")
            continue
        a, b = dr["ndci"][ok], s2["ndci"][ok]
        rho, nn = spearman(a, b)
        t = abs(rho) * np.sqrt(max(nn - 2, 1)) / np.sqrt(max(1 - rho * rho, 1e-9))
        from math import erf, sqrt
        p = 2 * (1 - 0.5 * (1 + erf(t / sqrt(2))))
        gap = (dt.datetime.strptime(sday, "%Y%m%d")
               - dt.datetime.strptime(dday, "%Y%m%d")).days
        # ★ 주 지표 — 드론이 '심각'이라 한 상위 분위를 위성이 같은 자리에서 재현하는가.
        #    무작위 기대값은 각각 10% · 20% 다.
        recall = {}
        for q in (90, 80):
            A, B = a >= np.percentile(a, q), b >= np.percentile(b, q)
            recall[q] = float((A & B).sum() / max(A.sum(), 1))
        print(f"{dday:<10}{sday:<10}{gap:>+3}{n:>8}"
              f"{np.median(a):>13.4f}{np.median(b):>12.4f}{rho:>8.3f}{p:>9.4f}"
              f"{recall[90] * 100:>12.1f}%")
        rows.append(dict(드론일=dday, S2일=sday, Δ일=gap, 비교화소=n,
                         드론NDCI중앙=float(np.median(a)), S2NDCI중앙=float(np.median(b)),
                         드론NDCI평균=float(np.mean(a)), S2NDCI평균=float(np.mean(b)),
                         rho=rho, p=float(p),
                         재현율_상위10=recall[90], 재현율_상위20=recall[80],
                         중앙차=float(np.median(b) - np.median(a))))
        np.savez(os.path.join(OUT, f"{dday}_{sday}.npz"), drone=a, s2=b)
    with open(os.path.join(OUT, "비교결과.json"), "w", encoding="utf-8") as fp:
        json.dump(rows, fp, ensure_ascii=False, indent=1)
    print(f"\n저장: {OUT}")
    return rows


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "match"
    if cmd == "match":
        match()
    elif cmd == "compare":
        p = os.path.join(OUT, "매칭.json")
        if not os.path.exists(p):
            sys.exit("먼저 `match` 를 실행하세요.")
        rows = json.load(open(p, encoding="utf-8"))
        want = sys.argv[2] if len(sys.argv) > 2 else None
        pairs = []
        for r in rows:
            if r["aoi_cloud"] > 60:                 # AOI 가 구름이면 비교 불가
                continue
            for d in r["drones"]:
                if want and d["date"] != want:
                    continue
                pairs.append((d["date"], r["s2"]))
        pairs.sort(key=lambda x: (x[0], abs(int(x[1]) - int(x[0]))))
        compare(pairs)
    else:
        sys.exit(__doc__)
