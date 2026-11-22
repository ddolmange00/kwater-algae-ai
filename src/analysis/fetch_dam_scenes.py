# -*- coding: utf-8 -*-
"""다른 댐 전경 위성사진을 브이월드에서 받아 슬라이드용 JPG 로 굽는다.

    uv run python src/analysis/fetch_dam_scenes.py

왜 필요한가
-----------
"대청댐 말고 다른 지역에서도 쓸 수 있다" 를 발표에서 보여주려면
그 지역의 실제 전경 사진이 필요하다. 브이월드 위성 타일을 중심좌표 기준으로
잘라 굽는다 (타일 엔드포인트·정합 방식은 fetch_vworld.py 와 동일).

산출: data/03_derived/dam_scenes/<slug>.jpg  +  index.json
"""

import io
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

from _paths import DERIVED  # noqa: E402

OUT = os.path.join(DERIVED, "dam_scenes")
CACHE = os.path.join(DERIVED, "vworld_cache")
TILE = 256
HDRS = {"User-Agent": "Mozilla/5.0", "Referer": "https://map.vworld.kr/"}

# (slug, 표시이름, 위도, 경도, zoom, 가로px, 세로px)
SCENES = [
    ("daecheong",  "대청댐 · 금강",        36.4797, 127.4794, 14, 1600, 1000),
    ("soyang",     "소양강댐 · 북한강",     37.9469, 127.8167, 14, 1600, 1000),
    ("chungju",    "충주댐 · 남한강",       36.9986, 128.0033, 14, 1600, 1000),
    ("andong",     "안동댐 · 낙동강",       36.5747, 128.7757, 14, 1600, 1000),
    ("hapcheon",   "합천댐 · 황강",         35.5407, 128.0160, 14, 1600, 1000),
]


def lon2x(lon, z):
    return (lon + 180.0) / 360.0 * (TILE << z)


def lat2y(lat, z):
    la = math.radians(lat)
    n = (1.0 - math.log(math.tan(la) + 1.0 / math.cos(la)) / math.pi) / 2.0
    return n * (TILE << z)


def fetch(layer, ext, z, x, y, retry=3):
    d = os.path.join(CACHE, layer, str(z), str(x))
    p = os.path.join(d, f"{y}.{ext}")
    if os.path.isfile(p):
        return p if os.path.getsize(p) > 0 else None
    url = f"https://xdworld.vworld.kr/2d/{layer}/service/{z}/{x}/{y}.{ext}"
    os.makedirs(d, exist_ok=True)
    for i in range(retry):
        try:
            b = urllib.request.urlopen(urllib.request.Request(url, headers=HDRS),
                                       timeout=30).read()
            with open(p, "wb") as f:
                f.write(b)
            return p
        except urllib.error.HTTPError as e:
            if e.code == 404:
                open(p, "wb").close()
                return None
            time.sleep(0.5 * (i + 1))
        except Exception:
            time.sleep(0.5 * (i + 1))
    return None


def scene(lat, lon, z, W, H, layer="Satellite", ext="jpeg"):
    """중심좌표에서 W×H 화소를 잘라낸다 (전역 화소좌표 기준 crop)."""
    cx, cy = lon2x(lon, z), lat2y(lat, z)
    px0, py0 = cx - W / 2.0, cy - H / 2.0
    x0, x1 = int(px0 // TILE), int((px0 + W) // TILE)
    y0, y1 = int(py0 // TILE), int((py0 + H) // TILE)
    mw, mh = (x1 - x0 + 1) * TILE, (y1 - y0 + 1) * TILE
    out = np.full((mh, mw, 3), 255, np.uint8)
    jobs = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    miss = [0]

    def one(xy):
        x, y = xy
        p = fetch(layer, ext, z, x, y)
        if not p:
            miss[0] += 1
            return
        try:
            a = np.asarray(Image.open(p).convert("RGB"))
        except Exception:
            miss[0] += 1
            return
        if a.shape[:2] != (TILE, TILE):
            miss[0] += 1
            return
        out[(y - y0) * TILE:(y - y0 + 1) * TILE,
            (x - x0) * TILE:(x - x0 + 1) * TILE] = a

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(one, jobs))

    ox, oy = int(round(px0 - x0 * TILE)), int(round(py0 - y0 * TILE))
    return out[oy:oy + H, ox:ox + W], len(jobs), miss[0]


def main():
    os.makedirs(OUT, exist_ok=True)
    idx = []
    for slug, name, lat, lon, z, W, H in SCENES:
        img, n, miss = scene(lat, lon, z, W, H)
        p = os.path.join(OUT, f"{slug}.jpg")
        Image.fromarray(img).save(p, quality=92, optimize=True)
        m_per_px = 156543.03392 * math.cos(math.radians(lat)) / (1 << z)
        rec = {"slug": slug, "이름": name, "위도": lat, "경도": lon, "zoom": z,
               "px": [W, H], "m_per_px": round(m_per_px, 2),
               "가로km": round(W * m_per_px / 1000, 2),
               "세로km": round(H * m_per_px / 1000, 2),
               "타일": n, "빈타일": miss, "파일": p}
        idx.append(rec)
        print(f"{name:20s} {W}x{H}  {rec['가로km']}x{rec['세로km']}km  "
              f"타일 {n} (빈 {miss})  → {os.path.getsize(p)/1e6:.2f}MB", flush=True)
    json.dump(idx, open(os.path.join(OUT, "index.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
