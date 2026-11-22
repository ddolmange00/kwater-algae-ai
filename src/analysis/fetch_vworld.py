# -*- coding: utf-8 -*-
"""브이월드 배경지도를 각 촬영일 정사영상 격자에 정합해 굽는다.

    python src/analysis/fetch_vworld.py                 # 24일 전부
    python src/analysis/fetch_vworld.py --date 20220812 # 하루만
    python src/analysis/fetch_vworld.py --probe         # 색·정합만 보고 파일은 안 만듦

왜 필요한가
-----------
오탐을 칠할 때 가장 어려운 판단이 **"여기가 물인가 육지인가"** 다.
그날의 NDWI 물마스크는 녹조가 짙은 날 육지처럼 보이는 곳을 물에서 빼버릴 수 있고,
반대로 물가 수초를 물로 넣기도 한다. 그래서 **그날 영상과 무관한 제3의 기준**이 필요하다.

브이월드 일반지도는 수치지도 기반이라 호소 폴리곤이 단색(`176,211,228`)으로 칠해져 있다.
그것을 정사영상 격자에 맞춰 놓으면 **상시 수역 경계**를 그날 영상 위에 그대로 겹쳐 볼 수 있다.

무엇을 만드나
-------------
    data/03_derived/vworld_cache/<레이어>/<z>/<x>/<y>.<확장자>   공용 타일 캐시(24일이 공유)
    data/03_derived/baseline24/<촬영일>/vbase.png                일반지도  (원본 격자)
    data/03_derived/baseline24/<촬영일>/vsat.jpg                 위성영상  (원본 격자)
    data/03_derived/baseline24/<촬영일>/vwater.png               상시 수역 마스크
    같은 이름의 view_ 축소본 3종

정합 방법
---------
정사영상은 EPSG:4326 축정렬, 타일은 EPSG:3857 축정렬이다.
두 좌표계 모두 경도→x 가 선형이고 위도→y 가 위도만의 함수이므로
**행/열이 분리된다** — 열 색인은 경도로, 행 색인은 위도로 각각 한 번만 계산하면 된다.
전면 재투영(warp)이 필요 없고 오차도 없다(최근접 표본).

⚠️ 이 엔드포인트는 브이월드 뷰어가 쓰는 것이고 API 키를 요구하지 않는다.
   공식 경로는 `api.vworld.kr` + 발급 키다. 대외 산출물에 넣을 때는 그쪽으로 바꿔야 한다.
"""

import argparse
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
import rasterio
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

from _paths import DERIVED, RAW  # noqa: E402

BASE = os.path.join(DERIVED, "baseline24")
CACHE = os.path.join(DERIVED, "vworld_cache")

ZOOM = 19                      # z20 은 404 — 실측 확인. z19 = 24.0cm/px
TILE = 256
HDRS = {"User-Agent": "Mozilla/5.0", "Referer": "https://map.vworld.kr/"}

# (이름, URL 레이어, 확장자, 저장 파일명)
LAYERS = {
    "vbase": ("Base", "png", "vbase.png"),
    "vsat": ("Satellite", "jpeg", "vsat.jpg"),
}

WATER_RGB = (176, 211, 228)    # 일반지도 호소·하천 채움색 (실측)
WATER_TOL = 10                 # 경계 안티에일리어싱 여유


# ── 타일 좌표 ────────────────────────────────────────────────────────────
def lon2x(lon, z):
    """경도 → 전역 화소 x (좌표계 전체를 256·2^z 화소로 편 것)."""
    return (lon + 180.0) / 360.0 * (TILE << z)


def lat2y(lat, z):
    """스칼라·배열 양쪽을 받는다 — 격자 한 변을 한 번에 계산한다."""
    la = np.radians(np.asarray(lat, np.float64))
    n = (1.0 - np.log(np.tan(la) + 1.0 / np.cos(la)) / np.pi) / 2.0
    r = n * (TILE << z)
    return float(r) if np.ndim(lat) == 0 else r


def fetch(layer, ext, z, x, y, retry=3):
    """타일 한 장 — 캐시에 있으면 그걸 쓴다. 없는 타일(404)은 None."""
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
                open(p, "wb").close()          # 빈 파일 = "없는 타일" 표시. 다시 안 받는다
                return None
            time.sleep(0.5 * (i + 1))
        except Exception:
            time.sleep(0.5 * (i + 1))
    return None


def mosaic(layer, ext, x0, x1, y0, y1, z, log=None):
    """타일 범위를 이어 붙여 하나의 RGB 배열로. 없는 타일은 흰색."""
    W, H = (x1 - x0 + 1) * TILE, (y1 - y0 + 1) * TILE
    out = np.full((H, W, 3), 255, np.uint8)
    jobs = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    done = [0]

    def one(xy):
        x, y = xy
        p = fetch(layer, ext, z, x, y)
        done[0] += 1
        if log and done[0] % 200 == 0:
            print(f"    {layer} {done[0]:,}/{len(jobs):,}", flush=True)
        if not p:
            return
        try:
            a = np.asarray(Image.open(p).convert("RGB"))
        except Exception:
            return
        if a.shape[:2] != (TILE, TILE):
            return
        out[(y - y0) * TILE:(y - y0 + 1) * TILE,
            (x - x0) * TILE:(x - x0 + 1) * TILE] = a

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(one, jobs))
    return out


def warp(src, x0, y0, transform, W, H, z):
    """타일 모자이크를 정사영상 격자로 옮긴다 (행/열 분리 최근접).

    transform = 정사영상의 아핀. 축정렬이므로 b·d 는 0 이고 화소 중심을 쓴다.
    """
    lon = transform.c + (np.arange(W) + 0.5) * transform.a
    lat = transform.f + (np.arange(H) + 0.5) * transform.e
    cx = np.clip(np.round(lon2x(lon, z) - x0 * TILE).astype(np.int64), 0, src.shape[1] - 1)
    cy = np.clip(np.round(lat2y(lat, z) - y0 * TILE).astype(np.int64), 0, src.shape[0] - 1)
    return src[cy[:, None], cx[None, :]]


def water_of(vbase):
    """일반지도에서 물색인 화소 = 상시 수역."""
    d = np.abs(vbase.astype(np.int16) - np.array(WATER_RGB, np.int16))
    return (d.max(axis=2) <= WATER_TOL)


def shrink(a, side=2048):
    h, w = a.shape[:2]
    s = min(1.0, side / max(h, w))
    if s >= 1.0:
        return a
    im = Image.fromarray(a)
    return np.asarray(im.resize((max(1, int(w * s)), max(1, int(h * s))),
                                Image.NEAREST if a.ndim == 2 else Image.BILINEAR))


def align_report(vw, date, d):
    """브이월드 수역 vs 그날 기관 물마스크 — 얼마나 어긋나 있나.

    맞다고 가정하지 않는다. 실제로 재서 어긋난 양을 숫자로 남긴다.
    """
    p = os.path.join(d, "water.png")
    if not os.path.isfile(p):
        return None
    ow = np.asarray(Image.open(p).convert("L")) > 127
    if ow.shape != vw.shape:
        return None

    def iou(a, b):
        u = (a | b).sum()
        return float((a & b).sum() / u * 100) if u else 0.0

    # 정수 화소 이동을 훑어 IoU 가 가장 커지는 지점을 찾는다 (±40px ≈ ±11m)
    best = (0, 0, iou(vw, ow))
    step, rng = 4, 40
    sv, so = shrink(vw.astype(np.uint8), 1024) > 0, shrink(ow.astype(np.uint8), 1024) > 0
    sc = sv.shape[0] / vw.shape[0]
    for dy in range(-rng, rng + 1, step):
        for dx in range(-rng, rng + 1, step):
            a = np.roll(np.roll(sv, int(dy * sc), 0), int(dx * sc), 1)
            v = iou(a, so)
            if v > best[2]:
                best = (dx, dy, v)
    return {"겹침IoU%": round(iou(vw, ow), 2),
            "최적이동px": [best[0], best[1]],
            "최적이동m": [round(best[0] * 0.274, 1), round(best[1] * 0.274, 1)],
            "이동후IoU%": round(best[2], 2),
            "브이월드 물비율%": round(float(vw.mean() * 100), 2),
            "기관 물비율%": round(float(ow.mean() * 100), 2)}


def run(date, probe=False):
    src = os.path.join(RAW, date, "Analysis", "All.tif")
    if not os.path.isfile(src):
        print(f"  {date} 원본 없음 — 건너뜀")
        return None
    with rasterio.open(src) as s:
        if s.crs is None or s.crs.to_epsg() != 4326:
            print(f"  {date} CRS 가 EPSG:4326 이 아님({s.crs}) — 건너뜀")
            return None
        tr, W, H, b = s.transform, s.width, s.height, s.bounds

    x0 = int(lon2x(b.left, ZOOM) // TILE)
    x1 = int(lon2x(b.right, ZOOM) // TILE)
    y0 = int(lat2y(b.top, ZOOM) // TILE)
    y1 = int(lat2y(b.bottom, ZOOM) // TILE)
    n = (x1 - x0 + 1) * (y1 - y0 + 1)
    print(f"  {date}  {W}x{H}  타일 {x1-x0+1}x{y1-y0+1}={n:,}장")

    d = os.path.join(BASE, date)
    os.makedirs(d, exist_ok=True)
    rep = {"촬영일": date, "zoom": ZOOM, "타일수": n}

    for name, (layer, ext, fn) in LAYERS.items():
        mo = mosaic(layer, ext, x0, x1, y0, y1, ZOOM, log=True)
        img = warp(mo, x0, y0, tr, W, H, ZOOM)
        del mo
        if name == "vbase":
            vw = water_of(img)
            rep["정합"] = align_report(vw, date, d)
            if not probe:
                Image.fromarray((vw.astype(np.uint8) * 255)).save(
                    os.path.join(d, "vwater.png"), optimize=True)
                Image.fromarray((shrink(vw.astype(np.uint8) * 255))).save(
                    os.path.join(d, "view_vwater.png"), optimize=True)
            # 색 구성을 남긴다 — 물색 판정이 맞는지 사람이 확인할 수 있게
            c, k = np.unique(img.reshape(-1, 3), axis=0, return_counts=True)
            top = np.argsort(-k)[:5]
            rep["일반지도 상위색"] = [{"rgb": c[i].tolist(),
                                  "%": round(float(k[i] / k.sum() * 100), 2)} for i in top]
        if probe:
            del img
            continue
        p = os.path.join(d, fn)
        if fn.endswith(".jpg"):
            Image.fromarray(img).save(p, quality=90, optimize=True)
            Image.fromarray(shrink(img)).save(os.path.join(d, "view_" + fn), quality=88)
        else:
            Image.fromarray(img).save(p, optimize=True)
            Image.fromarray(shrink(img)).save(os.path.join(d, "view_" + fn), optimize=True)
        print(f"    → {fn}  {os.path.getsize(p)/1e6:.1f}MB")
        del img

    if not probe:                                  # meta.json 에 레이어를 등재한다
        mp = os.path.join(d, "meta.json")
        if os.path.isfile(mp):
            m = json.load(open(mp, encoding="utf-8"))
            m.setdefault("레이어", {}).update({"vbase": "vbase.png", "vsat": "vsat.jpg",
                                             "vwater": "vwater.png"})
            m["브이월드"] = rep
            json.dump(m, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return rep


def main():
    global ZOOM
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", action="append", help="촬영일 (여러 번 가능)")
    ap.add_argument("--probe", action="store_true", help="색·정합만 재고 파일은 안 만든다")
    ap.add_argument("--zoom", type=int, default=ZOOM)
    a = ap.parse_args()
    ZOOM = a.zoom
    if not os.path.isdir(BASE):
        sys.exit(f"기준 산출물이 없다: {BASE}")
    dates = a.date or sorted(x for x in os.listdir(BASE)
                             if x.isdigit() and os.path.isdir(os.path.join(BASE, x)))
    print(f"브이월드 z{ZOOM} → {len(dates)}일  (캐시 {CACHE})")
    reps = []
    for i, dt in enumerate(dates, 1):
        print(f"[{i}/{len(dates)}]", end=" ")
        r = run(dt, probe=a.probe)
        if r:
            reps.append(r)
    print("\n── 정합 ──")
    for r in reps:
        g = r.get("정합")
        if g:
            print(f"  {r['촬영일']}  IoU {g['겹침IoU%']:5.1f}%  "
                  f"최적이동 {g['최적이동m']}m → {g['이동후IoU%']:5.1f}%  "
                  f"(물비율 브이월드 {g['브이월드 물비율%']}% vs 기관 {g['기관 물비율%']}%)")
    if reps and not a.probe:
        json.dump(reps, open(os.path.join(BASE, "vworld_정합.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
