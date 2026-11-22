# -*- coding: utf-8 -*-
"""위성으로는 왜 안 되는가 — 회남수역을 위성 화소로 직접 재본다.

    python src/analysis/satellite_gap.py            # 24일 전량
    python src/analysis/satellite_gap.py 20230904   # 일부만

무엇을 재는가
-------------
"위성이면 되지 않나"에 대한 답을 **문헌이 아니라 우리 데이터로** 만든다.
기관 물마스크(`ndwi_b.tif`)와 All.tif 를 위성 화소 격자로 덮어 네 가지를 센다.

  ① 수역 폭 분포     거리변환 ×2 = 그 지점의 수역 폭
  ② 위성 화소 환산   Sentinel-2(10·20m) · Landsat(30m) · GOCI-II(250m) 로 덮으면 몇 화소인가
  ③ 순수 수화소 비율 위성 화소 한 칸이 '물로만' 채워지는 비율 (= 혼합화소가 아닌 비율)
  ④ 녹조 덩어리 크기 식② NDCI>0.10 연결성분 → 위성 1화소보다 작은 덩어리 비율

⚠️ NDCI 는 Sentinel-2 에서 **20m** 로 계산된다
--------------------------------------------
NDCI = (RedEdge − Red)/(RedEdge + Red) 이고 Sentinel-2 의 RedEdge 는 B05(705nm) = **20m** 다.
흔히 말하는 "Sentinel-2 10m"는 가시광·NIR 기준이라, 녹조 지수의 실효 해상도는 20m 다.
그래서 10m 와 20m 를 **따로** 낸다 — 결론이 갈리는 지점이다.

덩어리 판정은 라벨 규칙과 같은 경로를 쓴다
------------------------------------------
화소별 NDCI 에 그냥 임계를 걸면 센서잡음이 덩어리로 잡혀 개수가 수십만 개가 된다.
`algae_rule` 과 동일하게 **7px 박스평균 → 임계 → 열기 → 400px 미만 제거** 후 잰다.

출력  data/03_derived/satellite_gap/수역폭_위성화소_실측.json
"""

import json
import math
import os
import sys
import warnings

import cv2
import numpy as np
import rasterio
from rasterio.enums import Resampling

warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW  # noqa: E402

OUT = os.path.join(DERIVED, "satellite_gap")

# (표기, 지상해상도 m) — GOCI-II 는 동북아 관측 기준 250m
SENSORS = [("Sentinel-2 10m", 10.0), ("Sentinel-2 20m", 20.0),
           ("Landsat 8/9 30m", 30.0), ("GOCI-II 250m", 250.0)]

NDCI_THR = 0.10        # 식② 운영 임계 (K-water 설명서 기준)
NDCI_BOX = 7           # 평활 창 — algae_rule.NDCI_BOX 와 같은 값
ALGAE_MIN = 400        # 이보다 작은 조각은 잡음 — algae_rule.ALGAE_MIN 과 같은 값
PATCH_MIN_M2 = 100     # 통계에서 '덩어리'로 셀 최소 면적


def gsd_m(src):
    """EPSG:4326 GeoTIFF 의 화소 한 변을 미터로."""
    return abs(src.transform.a) * 111320 * math.cos(math.radians(src.bounds.bottom))


def water_mask(date):
    p = os.path.join(RAW, date, "Analysis", "ndwi_b.tif")
    if not os.path.isfile(p):
        return None, None
    with rasterio.open(p) as s:
        w = s.read(1)
        return (np.isfinite(w) & (w > 0)), gsd_m(s)


def algae_patches(date, shape, water, g):
    """식② NDCI 판정을 라벨 규칙과 같은 경로로 정리해 연결성분을 낸다."""
    p = os.path.join(RAW, date, "Analysis", "All.tif")
    if not os.path.isfile(p):
        return None
    with rasterio.open(p) as s:
        a = s.read(out_shape=(s.count, shape[0], shape[1]),
                   resampling=Resampling.average).astype(np.float32)
        if s.nodata is not None:
            a[a == s.nodata] = np.nan
    with np.errstate(all="ignore"):
        ndci = (a[3] - a[2]) / (a[3] + a[2])
    nd = cv2.blur(np.nan_to_num(ndci, nan=-1.0).astype(np.float32), (NDCI_BOX, NDCI_BOX))
    m = (water & (nd > NDCI_THR)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN,
                         cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    n0, lab0, st0, _ = cv2.connectedComponentsWithStats(m, 8)
    keep = np.zeros(n0, bool)
    keep[1:] = st0[1:, cv2.CC_STAT_AREA] >= ALGAE_MIN
    m = keep[lab0].astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(m, 8)
    if n <= 1:
        return None
    areas = st[1:, cv2.CC_STAT_AREA] * g * g                      # m²
    span = np.maximum(st[1:, cv2.CC_STAT_WIDTH], st[1:, cv2.CC_STAT_HEIGHT]) * g
    out = {
        "개수": int(n - 1),
        f"{PATCH_MIN_M2}m2이상": int((areas >= PATCH_MIN_M2).sum()),
        "면적_m2": {"중앙": round(float(np.median(areas)), 1),
                    "p90": round(float(np.percentile(areas, 90)), 1),
                    "최대": round(float(areas.max()), 1)},
        "최대폭_m_중앙": round(float(np.median(span)), 1),
        "면적%": round(float(m.astype(bool).sum() / max(1, water.sum()) * 100), 2),
    }
    for name, res in SENSORS:
        out[f"{name}_1화소미만_덩어리%"] = round(float((areas < res * res).mean() * 100), 1)
    return out


def run(date):
    water, g = water_mask(date)
    if water is None or water.sum() < 1000:
        return None

    # ① 거리변환 → 폭(m). 물 화소마다 가장 가까운 물가까지 거리 ×2
    dist = cv2.distanceTransform(water.astype(np.uint8), cv2.DIST_L2, 5) * g
    widths = dist[water] * 2.0

    res = {"촬영일": date, "GSD_m": round(g, 4), "물 화소": int(water.sum()),
           "수면적_km2": round(float(water.sum() * g * g / 1e6), 4),
           "수역폭_m": {"p10": round(float(np.percentile(widths, 10)), 1),
                        "중앙": round(float(np.median(widths)), 1),
                        "p90": round(float(np.percentile(widths, 90)), 1),
                        "최대": round(float(widths.max()), 1)},
           "센서별": {}}

    # ②③ 위성 화소로 덮었을 때 — 순수 수화소 비율
    H, W = water.shape
    for name, m in SENSORS:
        k = max(1, int(round(m / g)))                 # 위성 1화소 = 우리 k×k
        h2, w2 = H // k * k, W // k * k
        if h2 == 0 or w2 == 0:
            continue
        frac = water[:h2, :w2].reshape(h2 // k, k, w2 // k, k).mean(axis=(1, 3))
        touched = frac > 0                            # 물이 조금이라도 걸친 화소
        pure = frac >= 0.99                           # 물로만 채워진 화소
        res["센서별"][name] = {
            "위성화소_변_우리화소수": k,
            "물이_걸친_화소": int(touched.sum()),
            "순수_수화소": int(pure.sum()),
            "순수_비율%": round(float(pure.sum() / max(1, touched.sum()) * 100), 1),
            "수역폭이_1화소_미만인_물_비율%": round(float((widths < m).mean() * 100), 1),
            "수역폭이_3화소_미만인_물_비율%": round(float((widths < m * 3).mean() * 100), 1),
        }

    # ④ 녹조 덩어리
    pat = algae_patches(date, water.shape, water, g)
    if pat:
        res["녹조덩어리"] = pat
    return res


def main():
    dates = sys.argv[1:] or sorted(
        d for d in os.listdir(RAW)
        if os.path.isfile(os.path.join(RAW, d, "Analysis", "ndwi_b.tif")))
    os.makedirs(OUT, exist_ok=True)
    out = []
    for i, d in enumerate(dates, 1):
        try:
            r = run(d)
        except Exception as e:
            print(f"[{i}/{len(dates)}] {d} 실패 {type(e).__name__}: {e}", flush=True)
            continue
        if not r:
            continue
        out.append(r)
        s2 = r["센서별"].get("Sentinel-2 20m", {})
        print(f"[{i}/{len(dates)}] {d} 수면 {r['수면적_km2']:.2f}km² · "
              f"폭중앙 {r['수역폭_m']['중앙']:.0f}m · "
              f"S2-20m 순수 {s2.get('순수_비율%')}% · "
              f"덩어리 {r.get('녹조덩어리', {}).get('개수', '-')}", flush=True)
    p = os.path.join(OUT, "수역폭_위성화소_실측.json")
    json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("→", p, len(out), "일")


if __name__ == "__main__":
    main()
