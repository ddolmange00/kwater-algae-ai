# -*- coding: utf-8 -*-
"""기준 세팅 — 24개 촬영일 × 기존식 2가지 녹조분포도를 한 폴더에 산출한다.

    python src/analysis/build_baseline24.py            # 24일 전부
    python src/analysis/build_baseline24.py 20220831   # 일부만
    python src/analysis/build_baseline24.py --force 20220831  # 강제 재생성

출력  data/03_derived/baseline24/
        <촬영일>/rgb.png      자연색 **원본 해상도** (오탐 확인용)
        <촬영일>/water.png    기관 물마스크 (ndwi_b.tif)
        <촬영일>/m2.png       식② NDCI > 0.10 판정 (흰=녹조)
        <촬영일>/chla.f16      기관 산출 Chl-a 연속값 (mg/m³)  ← 식① 계열의 실물
        <촬영일>/ndci.f16      NDCI 연속값
        <촬영일>/honam.f16     회남 14항 재현값 (참고)
        <촬영일>/meta.json    임계·면적·격자 정보
        index.json            전체 목록

규약
----
· 물마스크는 기관 `ndwi_b.tif` 를 그대로 쓴다 (K-water 파이프라인의 일부).
· 식② NDCI 임계 0.10 (K-water 설명서 기준), 후처리 algae_rule.clean().
· **식①의 운영 임계는 확인된 바가 없다.** 기관은 물 영역 100% 를 연속 컬러맵으로 칠하고
  (legend.tif 역산) '녹조 영역' 경계를 두지 않는다. 그래서 임계를 여기서 고정하지 않고
  **연속값을 그대로 저장**해 도구에서 조정할 수 있게 한다.  `미확인`
· 해상도는 원본 그대로. 파일이 커도 타일로 잘라 보므로 문제되지 않는다.
"""

import argparse
import json
import os
import sys

import numpy as np
from PIL import Image

import warnings
warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_three_methods as C  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(C.__file__), "..", "..",
                                "apps", "algae_labeler", "tools"))
import algae_rule  # noqa: E402

OUT = os.path.join(DERIVED, "baseline24")


def stretch(v, lo=2, hi=98):
    f = np.isfinite(v)
    if not f.any():
        return np.zeros_like(v)
    a, b = np.percentile(v[f], [lo, hi])
    return np.clip((v - a) / (b - a + 1e-9), 0, 1)


def save_mask(m, path):
    Image.fromarray((np.asarray(m, bool).astype(np.uint8) * 255)).save(path, optimize=True)


def save_f16(arr, path):
    """연속값을 float16 로 저장 — 도구가 memmap 으로 필요한 부분만 읽는다."""
    np.asarray(arr, dtype=np.float16).tofile(path)


def run(date):
    a, gsd = C.load_alltif(date)
    ga, ow = C.load_official(date, a.shape[1:])
    fin = np.all(np.isfinite(a), axis=0)
    water = (ow & fin) if ow is not None else ((C.ndwi_of(a) > 0) & fin)
    H, W = water.shape

    nd = np.nan_to_num(C.ndci_of(a), nan=-1.0)
    m2 = algae_rule.algae_mask(nd, water, C.NDCI_THR)     # 식② 운영 임계 그대로
    q2 = float(m2[water].mean() * 100) if water.sum() else 0.0
    h = C.honam(*a)

    d = os.path.join(OUT, date)
    os.makedirs(d, exist_ok=True)
    rgb = np.dstack([stretch(a[2]), stretch(a[1]), stretch(a[0])])
    Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)).save(os.path.join(d, "rgb.png"))
    save_mask(water, os.path.join(d, "water.png"))
    save_mask(m2, os.path.join(d, "m2.png"))
    save_f16(nd, os.path.join(d, "ndci.f16"))
    save_f16(np.nan_to_num(h, nan=0.0, posinf=0.0, neginf=0.0), os.path.join(d, "honam.f16"))
    if ga is not None:
        save_f16(np.nan_to_num(ga, nan=0.0), os.path.join(d, "chla.f16"))

    gw = ga[water] if ga is not None else None
    if gw is not None:
        gw = gw[np.isfinite(gw)]
    meta = {
        "촬영일": date, "GSD_cm": round(gsd, 2), "격자": [int(H), int(W)],
        "물마스크": "기관 ndwi_b.tif" if ow is not None else "우리 NDWI>0",
        "물비율%": round(float(water[fin].mean() * 100), 3),
        "물화소": int(water.sum()),
        "식② NDCI": {"임계": C.NDCI_THR, "물대비면적%": round(q2, 3)},
        "기관 Chl-a": ({
            "중앙": round(float(np.median(gw)), 2),
            "p90": round(float(np.percentile(gw, 90)), 2),
            "p99": round(float(np.percentile(gw, 99)), 2),
            "최대": round(float(gw.max()), 2),
            "≥10 면적%": round(float((gw >= 10).mean() * 100), 3),
            "≥15 면적%": round(float((gw >= 15).mean() * 100), 3),
            "≥25 면적%": round(float((gw >= 25).mean() * 100), 3),
        } if gw is not None and gw.size else None),
        "레이어": {"rgb": "rgb.png", "water": "water.png", "m2": "m2.png",
                 "ndci": "ndci.f16", "honam": "honam.f16",
                 "chla": "chla.f16" if ga is not None else None},
        "dtype": "float16", "주의": "식①의 운영 임계는 미확인 — 연속값으로 저장했다",
    }
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return meta


def complete(date, meta):
    """index 기록뿐 아니라 실제 필수 산출물이 모두 있을 때만 완료로 본다."""
    d = os.path.join(OUT, date)
    required = ["rgb.png", "water.png", "m2.png"]
    continuous = ["ndci.f16", "honam.f16"]
    if (meta.get("레이어") or {}).get("chla"):
        continuous.append("chla.f16")
    if not all(os.path.isfile(os.path.join(d, name))
               and os.path.getsize(os.path.join(d, name)) > 0 for name in required):
        return False
    grid = meta.get("격자") or []
    if len(grid) != 2:
        return False
    expected = int(grid[0]) * int(grid[1]) * np.dtype(np.float16).itemsize
    return all(os.path.isfile(os.path.join(d, name))
               and os.path.getsize(os.path.join(d, name)) == expected
               for name in continuous)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="기존 산출물이 있어도 다시 생성")
    ap.add_argument("dates", nargs="*")
    a_ = ap.parse_args()
    dates = a_.dates or sorted(
        d for d in os.listdir(RAW)
        if os.path.isfile(os.path.join(RAW, d, "Analysis", "All.tif")))
    os.makedirs(OUT, exist_ok=True)

    idx = []
    ip = os.path.join(OUT, "index.json")
    if os.path.isfile(ip):
        idx = json.load(open(ip, encoding="utf-8"))
    by_date = {m["촬영일"]: m for m in idx}

    for i, d in enumerate(dates, 1):
        prior = by_date.get(d)
        if not a_.force and prior and complete(d, prior):
            print(f"[{i}/{len(dates)}] {d} 완료됨, 건너뜀", flush=True)
            continue
        if prior and not a_.force:
            print(f"[{i}/{len(dates)}] {d} 결손 파일 재생성 …", flush=True)
        else:
            print(f"[{i}/{len(dates)}] {d} …", flush=True)
        try:
            m = run(d)
        except Exception as e:
            print(f"   실패: {type(e).__name__}: {e}", flush=True)
            continue
        idx = [old for old in idx if old.get("촬영일") != d]
        idx.append(m)
        idx.sort(key=lambda x: x["촬영일"])
        with open(ip, "w", encoding="utf-8") as f:
            json.dump(idx, f, ensure_ascii=False, indent=1)
        ch = m.get("기관 Chl-a") or {}
        print(f"   물 {m['물비율%']:.1f}% · 식② {m['식② NDCI']['물대비면적%']:.2f}% · "
              f"Chl-a 중앙 {ch.get('중앙','-')} p99 {ch.get('p99','-')} · "
              f"격자 {m['격자'][1]}x{m['격자'][0]} ({m['GSD_cm']}cm/px)", flush=True)

    print(f"\n완료 {len(idx)}/{len(dates)}일 → {OUT}")


if __name__ == "__main__":
    main()
