# -*- coding: utf-8 -*-
"""Leaflet 지도용 자료 생성 — 24일 분포도 오버레이 + 드론 촬영 경로.

    python src/analysis/build_map_data.py

출력  문서/기획/05_종합/지도/data/
    meta.json              촬영일별 bounds · 통계 · 레이어 목록
    flight.geojson         드론 촬영 경로 (프레임 GPS, 촬영일별 LineString + Point)
    overlay/<날짜>_<레이어>.png   투명 배경 오버레이 (웹용 축소)

레이어
------
  ndci     식② NDCI 연속값 (jet, 그날 물 영역 2~98%)
  honam    식① 회귀식 회남 재현값
  official 기관 실물 greenalgae.tif
  m2       식② 판정 (NDCI>0.10) 이진

⚠️ EPSG:4326 라 Leaflet imageOverlay 의 [[남,서],[북,동]] 에 그대로 얹을 수 있다.
   (웹 메르카토르 왜곡은 이 위도·이 크기에서 화면상 수 픽셀 수준이라 무시한다)
"""

import json
import os
import sys
import warnings

import numpy as np
import rasterio
from PIL import Image

import matplotlib
matplotlib.use("Agg")
import matplotlib.cm as cm

warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW, ROOT  # noqa: E402

OUT = os.path.join(ROOT, "문서", "기획", "05_종합", "지도", "data")
OVL = os.path.join(OUT, "overlay")
BASE = os.path.join(DERIVED, "baseline24")
LONG_SIDE = 1400          # 웹용 오버레이 긴 변
# NDCI 연속값의 **고정 눈금** — 이 범위여야 촬영일 간 색을 그대로 비교할 수 있다.
# K-water 설명서의 운영 임계 0.10 이 눈금 한가운데 오도록 잡았다.
NDCI_FIX_LO, NDCI_FIX_HI = -0.10, 0.30


def colorize(v, water, cmap="jet", lo=2, hi=98, vmin=None, vmax=None):
    """연속값 → RGBA. 물 밖은 완전 투명."""
    f = np.isfinite(v) & water
    if not f.any():
        return None
    a = vmin if vmin is not None else float(np.percentile(v[f], lo))
    b = vmax if vmax is not None else float(np.percentile(v[f], hi))
    n = np.clip((v - a) / (b - a + 1e-9), 0, 1)
    rgba = (matplotlib.colormaps[cmap](np.nan_to_num(n)) * 255).astype(np.uint8)
    rgba[..., 3] = np.where(f, 200, 0)
    return rgba, a, b


def shrink(rgba):
    im = Image.fromarray(rgba, "RGBA")
    s = LONG_SIDE / max(im.size)
    if s < 1:
        im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.NEAREST)
    return im


def load_f16(d, name, shape):
    p = os.path.join(BASE, d, name)
    if not os.path.isfile(p):
        return None
    return np.array(np.memmap(p, dtype=np.float16, mode="r", shape=shape), np.float32)


def main():
    os.makedirs(OVL, exist_ok=True)
    dates = sorted(d for d in os.listdir(BASE) if os.path.isdir(os.path.join(BASE, d)))
    idx = {x["촬영일"]: x for x in json.load(
        open(os.path.join(BASE, "index.json"), encoding="utf-8"))}

    meta = {"촬영일": [], "레이어": {
        "ndci": f"식② NDCI 연속 · 고정 눈금 {NDCI_FIX_LO}~{NDCI_FIX_HI} (날짜 간 비교 가능)",
        "ndci_q": "식② NDCI 연속 · 그날 2~98% (같은 날 구조 강조)",
        "honam": "식① 회귀식 회남 (연속 · 그날 2~98%)",
        "official": "기관 실물 greenalgae.tif (연속 · 그날 2~98%)",
        "m2": "식② 판정 NDCI>0.10 (이진)"}}

    for i, d in enumerate(dates, 1):
        wp = os.path.join(RAW, d, "Analysis", "ndwi_b.tif")
        if not os.path.isfile(wp):
            continue
        with rasterio.open(wp) as s:
            w = s.read(1)
            water = np.isfinite(w) & (w > 0)
            b = s.bounds
        shape = water.shape
        rec = {"날짜": d,
               "bounds": [[b.bottom, b.left], [b.top, b.right]],
               "레이어": {}}
        if d in idx:
            # 물 비율은 index.json(All.tif 격자 기준)을 그대로 쓴다.
            # ndwi_b.tif 자체 격자에서 세면 격자 크기가 달라 값이 어긋난다(20220812: 13.5 vs 28.1).
            rec["물비율%"] = idx[d]["물비율%"]
            rec["식②면적%"] = idx[d]["식② NDCI"]["물대비면적%"]
            rec["기관Chla중앙"] = idx[d]["기관 Chl-a"]["중앙"]
            rec["기관Chla_p99"] = idx[d]["기관 Chl-a"]["p99"]
        else:
            rec["물비율%"] = None

        # (키, 파일, 고정범위) — 고정범위가 있으면 **날짜 간 비교가 가능**하다.
        # None 이면 그날 물 영역 2~98 분위수로 정규화한다(그날 안의 구조는 잘 보이나 날짜 간 비교 불가).
        LAYERS = (
            ("ndci",      "ndci.f16",  (NDCI_FIX_LO, NDCI_FIX_HI)),   # 연속값 · 절대 눈금
            ("ndci_q",    "ndci.f16",  None),                          # 연속값 · 그날 대비 강조
            ("honam",     "honam.f16", None),
            ("official",  "chla.f16",  None),
        )
        for key, fname, fix in LAYERS:
            v = load_f16(d, fname, shape)
            if v is None:
                continue
            out = colorize(v, water,
                           vmin=(fix[0] if fix else None),
                           vmax=(fix[1] if fix else None))
            if out is None:
                continue
            rgba, lo, hi = out
            fp = os.path.join(OVL, f"{d}_{key}.png")
            shrink(rgba).save(fp, optimize=True)
            rec["레이어"][key] = {"파일": f"overlay/{d}_{key}.png",
                                  "범위": [round(lo, 4), round(hi, 4)],
                                  "고정": bool(fix)}

        m2p = os.path.join(BASE, d, "m2.png")
        if os.path.isfile(m2p):
            m2 = np.array(Image.open(m2p).convert("L")) > 127
            if m2.shape != shape:
                m2 = np.array(Image.fromarray(m2.astype(np.uint8) * 255).resize(
                    (shape[1], shape[0]), Image.NEAREST)) > 127
            rgba = np.zeros((*shape, 4), np.uint8)
            rgba[m2] = (255, 40, 40, 210)
            fp = os.path.join(OVL, f"{d}_m2.png")
            shrink(rgba).save(fp, optimize=True)
            rec["레이어"]["m2"] = {"파일": f"overlay/{d}_m2.png", "범위": None}

        meta["촬영일"].append(rec)
        print(f"  [{i}/{len(dates)}] {d} · 레이어 {len(rec['레이어'])}", flush=True)

    json.dump(meta, open(os.path.join(OUT, "meta.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    # file:// 로 그냥 열어도 되도록 .js 형태로도 내보낸다 (fetch 는 CORS 로 막힌다)
    with open(os.path.join(OUT, "meta.js"), "w", encoding="utf-8") as f:
        f.write("window.META=" + json.dumps(meta, ensure_ascii=False) + ";")

    # ── 촬영 경로 ──────────────────────────────────────────────────
    fm = os.path.join(DERIVED, "frame_meta.csv")
    feats = []
    if os.path.isfile(fm):
        import csv
        by = {}
        with open(fm, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                try:
                    la, lo = float(r["lat"]), float(r["lon"])
                except (ValueError, KeyError, TypeError):
                    continue
                if not (36.0 < la < 37.0 and 127.0 < lo < 128.5):
                    continue          # 좌표 이상 프레임 제외 (카메라 시각 오류분 등)
                by.setdefault(r["date"], []).append((lo, la, r.get("file", "")))
        for d, pts in sorted(by.items()):
            uniq = []
            seen = set()
            for lo, la, fn in pts:                    # 5밴드 중복 좌표 제거
                k = (round(lo, 6), round(la, 6))
                if k in seen:
                    continue
                seen.add(k)
                uniq.append([lo, la])
            if len(uniq) < 2:
                continue
            feats.append({"type": "Feature",
                          "properties": {"date": d, "n": len(uniq)},
                          "geometry": {"type": "LineString", "coordinates": uniq}})
        print(f"  촬영 경로 {len(feats)}일 · 총 지점 {sum(f['properties']['n'] for f in feats):,}")
    fc = {"type": "FeatureCollection", "features": feats}
    json.dump(fc, open(os.path.join(OUT, "flight.geojson"), "w", encoding="utf-8"),
              ensure_ascii=False)
    with open(os.path.join(OUT, "flight.js"), "w", encoding="utf-8") as f:
        f.write("window.FLIGHT=" + json.dumps(fc, ensure_ascii=False) + ";")
    print("→", OUT)


if __name__ == "__main__":
    main()
