# -*- coding: utf-8 -*-
"""Sentinel-2 L2A 를 현장 범위만 잘라 받는다 (Earth Search 공개 COG, 키 불필요).

타일 52SDE 는 UTM 52N(EPSG:32652)이라 우리 정사영상과 좌표계가 같다 → 재투영 없이 창(window)만 자른다.
값은 원래 DN(uint16) 그대로 저장한다. 반사율 환산(×1e-4, 오프셋)은 읽는 쪽에서 한다 —
오프셋이 이미 빠졌는지는 메타데이터 표기가 애매해서 물 화소로 따로 확인한다(s2_crosscal.py).

    python src/sequoia/s2_fetch.py S2B_52SDE_20261008_0_L2A [--bounds xmin ymin xmax ymax]
"""
import argparse
import json
import os
import urllib.request

import rasterio
from rasterio.windows import from_bounds

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUTROOT = os.path.join(ROOT, "data", "07_sequoia", "s2")
ITEM = "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/"
BANDS = ["blue", "green", "red", "rededge1", "rededge2", "rededge3", "nir", "nir08", "swir16", "scl"]
# 10/7 정사영상 범위(449949~451501, 3966018~3966960)에 여유 300 m
DEFAULT = (449640.0, 3965700.0, 451820.0, 3967280.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("item")
    ap.add_argument("--bounds", type=float, nargs=4, default=DEFAULT)
    a = ap.parse_args()
    j = json.load(urllib.request.urlopen(ITEM + a.item, timeout=60))
    od = os.path.join(OUTROOT, a.item)
    os.makedirs(od, exist_ok=True)
    meta = dict(id=a.item, properties=j["properties"], bounds=a.bounds, bands={})
    for b in BANDS:
        asset = j["assets"][b]
        with rasterio.open(asset["href"]) as s:
            assert s.crs.to_epsg() == 32652, s.crs
            w = from_bounds(*a.bounds, transform=s.transform).round_offsets().round_lengths()
            arr = s.read(1, window=w)
            prof = dict(driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype=arr.dtype,
                        crs=s.crs, transform=s.window_transform(w), nodata=s.nodata, compress="deflate")
        with rasterio.open(os.path.join(od, b + ".tif"), "w", **prof) as d:
            d.write(arr, 1)
        meta["bands"][b] = dict(href=asset["href"], raster=asset.get("raster:bands"), shape=list(arr.shape))
        print(b, arr.shape, int(arr.min()), int(arr.max()))
    json.dump(meta, open(os.path.join(od, "item.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("저장:", od)


if __name__ == "__main__":
    main()
