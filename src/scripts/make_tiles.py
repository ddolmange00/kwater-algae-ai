# -*- coding: utf-8 -*-
"""정사영상 → 학습용 512 타일 데이터셋 (촬영일 단위 분할).

    # 계획만 (아무것도 쓰지 않는다)
    uv run python src/scripts/make_tiles.py --dates 20230814,20221019 --dry

    # 실제 생성 + 눈으로 볼 PNG 6장
    uv run python src/scripts/make_tiles.py --dates 20230814,20221019 --viz 6

    # 전체 24일 (ODM 배경작업이 끝난 뒤에)
    uv run python src/scripts/make_tiles.py

산출 (make_dataset.py 와 같은 형식 — train_seg.py 가 그대로 읽는다)
    x.f16      (N, 7, 512, 512) float16
    y.u8       (N,    512, 512) uint8   0=정상 / 1=심각 / 255=학습제외
    stats.f32  (N, 7, 2)        float32 (평균 0, 표준편차 1 고정 — 아래 "정규화" 참조)
    index.json 타일 목록 · 촬영일 분할 · 촬영일별 컷값/분위수 · 생성조건
    viz/*.png  눈으로 확인할 타일 그림


라벨 정의 — 조사 B 가 검증한 것을 **그대로** 쓴다
------------------------------------------------
    격자        36 화소 정사각 (= 9.2~9.4 m. 조사 B 는 이걸 "10 m" 라 불렀다 — §주의 참조)
    유효 셀     셀 안 물화소(ndwi_b > 30000) 비율 >= 50%
    셀 대표값   그 셀의 **물화소만** 골라 greenalgae 평균
    컷값 C_d    max( 그날 유효셀의 90 분위 , 10.0 )      ← 촬영일마다 다시 잰다
    라벨        셀값 >= C_d → 1 · 미만 → 0 · 유효하지 않은 셀 → 255

왜 화소가 아니라 격자인가
    우리 ODM 정사영상과 K-water All.tif 의 정합오차가 약 2 m 다. 라벨을 2 m 밀어놓고
    원본과 겹쳐보면 **화소 단위 라벨은 IoU 0.22~0.45** 로 절반 이상이 바뀐다 —
    어떤 모델도 못 넘는 천장이 0.3 대라는 뜻이다. 36 화소 격자면 0.880 으로 올라간다.

왜 "그날 상위 10%" 와 "절대 10 이상" 을 **동시에** 거는가
    - 절대컷만: 24일 중 5일이 수면의 30~98% 를 심각으로 찍는다. "판정영역 전부 심각"
      이라고 찍는 사소한 예측기의 IoU 가 0.196 까지 뛰어 벤치마크가 무의미해진다.
    - 상위 10% 만: 컷값이 날짜마다 0.014 ~ 76.3 (5,429배) 로 흔들린다. 값 30 인 셀이
      어떤 날은 양성, 어떤 날은 음성 — 140 m 타일만 보는 모델에겐 모순 라벨이다.
      실제로 날짜를 모르는 예측기의 달성 가능 최대 IoU 가 0.292 로 막힌다.
    - 둘 다: 사소한 예측기 IoU 0.061 (구조상 0.10 을 못 넘는다) · 학습 상한 0.704.
      촬영일을 하나씩 빼고 24회 재계산해도 컷은 전부 10.0, 상한 0.688~0.736 으로 안 흔들린다.

★ 이 라벨은 물가에 몰려 있다 — 성능을 비교할 기준선이 0.061 이 아니다 (이 스크립트에서 실측)
    셀에서 뭍까지의 거리별 양성률을 24일 전부 재보니 물가에 강하게 붙어 있다.
        20230814  물가 1칸 33.0% · 2칸 25.5% · 3칸 14.4% · 4~6칸 2.7% · 7칸+ 0.0%
        20231012  물가 1칸 27.7% · 2칸 28.2% · 3칸 18.4% · 4~6칸 8.0% · 7칸+ 0.8%
    그래서 **"물가에서 3칸(28 m) 이내는 전부 심각"** 이라는, 녹조를 하나도 안 보는
    예측기가 이미 IoU 0.096(24일 매크로) / 0.115(양성 있는 20일)를 낸다.
    조사 B 가 기준선으로 쓴 "판정영역 전부 양성" 0.051 / 0.061 의 약 1.9배다.
    → **모델 성능을 보고할 때 이 물가 기준선을 같이 놓아야 한다.** 안 그러면
      "물가를 찾는 법"만 배운 모델을 성공으로 읽는다.
    → 학습 상한 0.704 와는 여전히 6배 차이라 라벨을 못 쓸 정도는 아니다.
    ※ 이게 실제 물가 집적(바람에 밀린 스컴)인지 greenalgae 의 물가 인공물인지는 **미확인**이다.
      효과가 3~6칸(28~55 m)까지 뻗어 화소 혼합으로 설명하기엔 넓고, 20230907 은
      최대가 1칸이 아니라 3칸이라 단순 경계 인공물로 보이진 않는다 — 그러나 안 재봤다.

★ 이 라벨이 주장하지 **않는** 것
    "농도 기준 초과 구역"이 아니다. greenalgae 값은 실측 Chl-a 와 절대값이 안 맞는다
    (20221005: greenalgae 중앙 0.54 vs 실측 5.21). 장면 **내부**의 실측 타당성도
    2022년 8일에서 약하게만 확인됐다 (날짜내 Spearman: 피코시아닌 +0.237 · Chl-a +0.010).
    실제로 10% 를 심각으로 찍는 2023년 12일에는 대조할 실측이 아예 없다 → **미확인**.
    발표에서는 "촬영일별 수면 상위 10% 심각구역" 이라고만 말한다.


정규화 — 절대반사율을 그대로 넣지 않는다
--------------------------------------
같은 물인데도 촬영일 사이 반사율이 통째로 흔들린다 (실측: 물화소 Red 중앙값이
20220831 0.1334 vs 20230814 0.0264 — 5배). 절대값을 넣으면 모델이 "밝은 날/어두운 날"
을 배우고 장면 내부의 대비를 못 배운다.

    채널 0~4  5밴드를 **그 장면의 물화소 p2~p98** 로 0~1 에 맞춘다 (장면별 정규화)
              클립은 [-0.5, 1.5]. 0~1 로 잘라버리면 sun glint 같은 극단 밝기가
              전부 1 로 뭉개져 오탐 판별 신호(과제 지표 ③)를 잃는다.
    채널 5    NDCI = (RedEdge - Red) / (RedEdge + Red)   ← **원본 반사율**로 계산
    채널 6    NDWI = (Green   - NIR) / (Green   + NIR)   ← **원본 반사율**로 계산

지수 2개를 정규화하지 않는 이유가 핵심이다. 라벨의 절대 하한(>=10) 부분은 장면 상대가
아니라 절대 수준이다. 5밴드를 장면별로 정규화해버리면 "이 장면은 통째로 하한 미만"
이라는 정보가 입력에서 사라진다. 지수는 0 이 물리적 기준이라 정규화하지 않고 넣으면
그 절대 수준이 남는다.

train_seg.py 는 stats.f32 가 있으면 (x - 평균)/표준편차 를 한다. 여기서는 이미
정규화가 끝났으므로 **평균 0 · 표준편차 1** 을 써서 그 단계를 항등식으로 만든다.
(train_seg.py 를 안 고치고 재정규화를 끄는 방법이다.)


타일 간격 — 학습용은 --stride 256 을 쓸 것 (실측)
------------------------------------------------
양성이 물가에 붙어 있어서, 물 비율 30% 컷으로 겹치지 않게(간격 512) 자르면 물가의
좁은 띠가 통째로 빠진다. 장면의 심각 화소를 타일이 얼마나 덮는지 실측:

    간격 512 · 컷 0.30   20230814  81.4%   20221019  93.2%   (타일 45 / 58장)
    간격 512 · 컷 0.05   20230814  96.1%   20221019 100.0%   (타일 61 / 70장)
    간격 256 · 컷 0.30   20230814 100.0%   20221019  98.5%   (타일 176 / 216장)
    간격 256 · 컷 0.15   20230814 100.0%   20221019 100.0%   (타일 212 / 247장)

기본값은 조사 B 의 규약(간격 512 · 컷 0.30)을 그대로 두되, **학습 데이터는
`--stride 256`** 으로 만든다. 용량은 4배(2일 실측 392장 → 24일 약 4,700장 = 19 GB)
지만 양성을 안 버린다.
검증·시험용은 겹치면 성능이 부풀 수 있으니 간격 512 를 쓴다.

§주의 — 조사 B 의 "10 m" 는 실제로 9.2 m 다
------------------------------------------
좌표계가 EPSG:4326 이라 해상도가 도(degree) 단위다. 실측 환산:
    20220831  위도 2.3005e-6 deg → 0.255 m/화소 · 20230814 → 0.261 m/화소
조사 B 는 0.274 m/화소로 가정해 36 화소를 "10 m" 라 불렀다. 실제는 9.2~9.4 m 다.
격자를 10 m 로 맞추려면 39~38 화소가 되는데, **B 가 검증한 수치(안정성 0.880,
사소한 예측기 0.061, LODO 24회)는 전부 36 화소로 잰 것**이라 여기서는 36 을 유지한다.
바꾸려면 그 검증부터 다시 해야 한다.
(부수 정정: 512 화소 타일 = 140 m 가 아니라 131 m. 정합오차 7 화소 = 1.9 m 가 아니라 1.8 m.)
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import rasterio
from rasterio.windows import Window

if hasattr(sys.stdout, "reconfigure"):        # 윈도우 콘솔(cp949)에서 한글이 깨지지 않게
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
from make_dataset import SPLIT, split_of      # 촬영일 분할은 한 곳에서만 정의한다

PROJ = os.path.dirname(os.path.dirname(_HERE))
RAW = os.path.join(PROJ, "data", "01_raw")
OUT_DEFAULT = os.path.join(PROJ, "data", "06_dataset", "tiles_v1")

# ── 조사 B 가 확정한 상수 (바꾸면 B 의 검증이 무효가 된다) ──────────────────
GRID = 36              # 격자 한 변 (화소)
WATER_DN = 30000       # ndwi_b.tif 물 임계. boundary.tif 는 쓰지 않는다 (ndwi_b 와 교집합 0%)
CELL_WATER_MIN = 0.5   # 셀 유효 조건 = 물화소 비율
CUT_PCT = 90.0         # 장면 분위 컷
CUT_FLOOR = 10.0       # 절대 하한 컷
# ────────────────────────────────────────────────────────────────────────

TILE = 512
C = 7                  # 5밴드(정규화) + NDCI + NDWI
CH = ["blue_n", "green_n", "red_n", "rededge_n", "nir_n", "ndci", "ndwi"]
IGNORE = 255
NODATA = -32767.0
PCT_LO, PCT_HI = 2.0, 98.0
CLIP_LO, CLIP_HI = -0.5, 1.5


def anal(date, name):
    return os.path.join(RAW, date, "Analysis", name)


# ── 장면 1개 처리 ─────────────────────────────────────────────────────────
def scene_label(ga, water):
    """greenalgae + 물마스크 → 화소 단위 라벨(0/1/255) 과 그 장면의 컷값.

    격자로 판정한 뒤 다시 화소로 펴서 돌려준다. 이렇게 하면 train_seg.py 를
    안 고쳐도 되고, 셀이 전부 같은 넓이라 화소 IoU = 격자 IoU 가 된다.
    (단 셀 안의 비물 화소는 255 로 빼므로 아주 조금 어긋난다 — 물이 아닌 곳을
     학습에 넣지 않는 쪽이 중요하다.)
    """
    h, w = ga.shape
    H2, W2 = (h // GRID) * GRID, (w // GRID) * GRID
    wt = water[:H2, :W2]
    shp = (H2 // GRID, GRID, W2 // GRID, GRID)

    n = wt.reshape(shp).sum(axis=(1, 3), dtype=np.float32)                       # 셀당 물화소 수
    s = np.where(wt, ga[:H2, :W2], 0.0).reshape(shp).sum(axis=(1, 3), dtype=np.float32)
    val = np.divide(s, n, out=np.zeros_like(s), where=n > 0)                     # 물화소 평균
    valid = (n / (GRID * GRID)) >= CELL_WATER_MIN

    if not valid.any():
        raise RuntimeError("유효 셀이 0개다 — 물마스크나 입력을 확인할 것")
    p90 = float(np.percentile(val[valid], CUT_PCT))
    cut = max(p90, CUT_FLOOR)
    cell = (val >= cut) & valid

    blk = np.where(valid, cell.astype(np.uint8), np.uint8(IGNORE)).astype(np.uint8)
    lab = np.full((h, w), IGNORE, np.uint8)
    lab[:H2, :W2] = np.repeat(np.repeat(blk, GRID, 0), GRID, 1)
    lab[~water] = IGNORE                     # 셀은 유효해도 물이 아닌 화소는 학습에서 뺀다

    info = {
        "cells_valid": int(valid.sum()),
        "cell_p90": round(p90, 4),
        "cut": round(cut, 4),
        "cut_by": "p90" if p90 >= CUT_FLOOR else "floor",
        "cells_pos": int(cell.sum()),
        "cell_pos_rate": round(float(cell.sum()) / int(valid.sum()), 6),
        "px_water": int(water.sum()),
        "px_pos": int((lab == 1).sum()),
        "px_valid": int((lab != IGNORE).sum()),
    }
    return lab, info


def tile_boxes(lab, stride, min_valid):
    """라벨이 있는 화소 비율이 min_valid 이상인 512 타일의 좌상단 좌표."""
    h, w = lab.shape
    ys = list(range(0, max(h - TILE, 0) + 1, stride))
    xs = list(range(0, max(w - TILE, 0) + 1, stride))
    if h >= TILE and ys[-1] != h - TILE:
        ys.append(h - TILE)                  # 오른쪽·아래 가장자리를 버리지 않게 한 장 더
    if w >= TILE and xs[-1] != w - TILE:
        xs.append(w - TILE)
    out = []
    for y in ys:
        for x in xs:
            t = lab[y:y + TILE, x:x + TILE]
            if t.shape != (TILE, TILE):
                continue
            f = float((t != IGNORE).mean())
            if f >= min_valid:
                out.append((y, x, round(f, 4), int((t == 1).sum())))
    return out


# ── 소스 (K-water All.tif / 우리 ODM 정사영상) ────────────────────────────
ODM_DIR = os.path.join(PROJ, "data", "03_derived", "ortho_odm")
# 밴드 순서가 소스마다 다르다. **Blue,Green,Red,RedEdge,NIR 순으로 맞춰** 읽는다.
#   All.tif  1 Blue · 2 Green · 3 Red · 4 RedEdge · 5 NIR
#   ODM      1 Red  · 2 Green · 3 Blue · 4 NIR    · 5 RedEdge (+6 alpha)
BAND_ORDER = {"all": [1, 2, 3, 4, 5], "odm": [3, 2, 1, 5, 4]}


def source_path(date, source):
    return (anal(date, "All.tif") if source == "all"
            else os.path.join(ODM_DIR, f"{date}_odm.tif"))


def plan_scene(date, stride, min_valid, source="all"):
    """장면 1개의 라벨·컷값·타일 목록. (--dry 도 여기까지만 돈다)

    ⚠️ **우리 ODM 격자는 K-water 격자와 다르다**(오프셋 실측 중앙 2.4m).
    그래서 source="odm" 이면
      · 물마스크를 **ODM 자체에서** NDWI 로 계산하고 (ndwi_b 를 쓰면 격자가 어긋난다)
      · 라벨은 K-water 격자에서 만들어 **ODM 격자로 재투영**한다.
    """
    if source == "all":
        with rasterio.open(anal(date, "ndwi_b.tif")) as s:
            water = s.read(1) > WATER_DN
        with rasterio.open(anal(date, "greenalgae.tif")) as s:
            ga = np.nan_to_num(s.read(1), nan=0.0, posinf=0.0, neginf=0.0)
        if ga.shape != water.shape:
            raise RuntimeError(f"{date}: greenalgae {ga.shape} != ndwi_b {water.shape}")
        lab, info = scene_label(ga, water)
        del ga, water
    else:
        from rasterio.warp import reproject
        from rasterio.enums import Resampling
        # ① K-water 격자에서 라벨을 만든다 (규약은 동일)
        with rasterio.open(anal(date, "ndwi_b.tif")) as s:
            w_kw = s.read(1) > WATER_DN
        with rasterio.open(anal(date, "greenalgae.tif")) as s:
            ga = np.nan_to_num(s.read(1), nan=0.0, posinf=0.0, neginf=0.0)
            g_tr, g_crs = s.transform, s.crs
        lab_kw, info = scene_label(ga, w_kw)
        del ga, w_kw
        # ② ODM 격자로 재투영
        sp = source_path(date, "odm")
        with rasterio.open(sp) as s:
            shp, o_tr, o_crs, ncnt = (s.height, s.width), s.transform, s.crs, s.count
            g = s.read(2).astype(np.float32)          # ODM 밴드2 = Green
            n = s.read(4).astype(np.float32)          # ODM 밴드4 = NIR
            alpha = s.read(ncnt) if ncnt >= 6 else None
        lab = np.full(shp, IGNORE, np.uint8)
        reproject(lab_kw, lab, src_transform=g_tr, src_crs=g_crs,
                  dst_transform=o_tr, dst_crs=o_crs, resampling=Resampling.nearest,
                  src_nodata=IGNORE, dst_nodata=IGNORE)
        del lab_kw
        # ③ ODM 자체 물마스크로 한 번 더 거른다 (재투영 경계의 잡음 제거)
        d = g + n
        nd = np.where(np.abs(d) > 1e-9, (g - n) / np.where(d == 0, 1, d), -1.0)
        w_odm = (nd > 0) & np.isfinite(g) & (g != NODATA)
        if alpha is not None:
            w_odm &= alpha > 0
        lab[~w_odm] = IGNORE
        info["px_water_odm"] = int(w_odm.sum())
        info["px_pos"] = int((lab == 1).sum())
        info["px_valid"] = int((lab != IGNORE).sum())
        del g, n, d, nd, w_odm

    boxes = tile_boxes(lab, stride, min_valid)
    info["tiles"] = len(boxes)
    info["tiles_pos"] = sum(1 for b in boxes if b[3] > 0)
    return lab, info, boxes


def scene_bands(date, boxes, lab, source="all"):
    """밴드를 한 장씩 읽어 ① 물화소 p2~p98 을 재고 ② 선택된 타일만 잘라 온다.

    All.tif 전체(5밴드 float32 = 약 0.9 GB)를 통째로 안 올리려고 밴드 단위로 돈다.
    분위수는 2칸씩 건너뛴 부분표본으로 잰다 (1/4 화소, 1,100만 점 — 충분하다).
    """
    q = np.zeros((5, 2), np.float32)
    raw = np.zeros((len(boxes), 5, TILE, TILE), np.float32)
    order = BAND_ORDER[source]               # Blue,Green,Red,RedEdge,NIR 순으로 맞춰 읽는다
    with rasterio.open(source_path(date, source)) as s:
        if (s.height, s.width) != lab.shape:
            raise RuntimeError(f"{date}: {source} {(s.height, s.width)} != 라벨 {lab.shape}")
        wsub = (lab != IGNORE)[::2, ::2]     # 라벨이 있는 곳 = 물 = 정규화 기준
        for b in range(5):
            a = s.read(order[b])
            v = a[::2, ::2][wsub]
            v = v[np.isfinite(v) & (v != NODATA)]
            q[b] = np.percentile(v, [PCT_LO, PCT_HI]) if v.size else (0.0, 1.0)
            for i, (y, x, _, _) in enumerate(boxes):
                raw[i, b] = a[y:y + TILE, x:x + TILE]
            del a, v
    return raw, q


def to_channels(raw, q):
    """원시 반사율 타일 → 7채널 입력. 동시에 nodata 화소 위치를 돌려준다."""
    bad = ~np.isfinite(raw) | (raw == NODATA)
    r = np.where(bad, 0.0, raw)
    lo, hi = q[:, 0][None, :, None, None], q[:, 1][None, :, None, None]
    nb = np.clip((r - lo) / np.maximum(hi - lo, 1e-9), CLIP_LO, CLIP_HI)

    def nd(a, b):                                       # (a-b)/(a+b), 분모 0 방어
        d = a + b
        o = np.zeros_like(d)
        m = np.abs(d) > 1e-9
        o[m] = (a[m] - b[m]) / d[m]
        return np.clip(o, -1.0, 1.0)

    ndci = nd(r[:, 3], r[:, 2])                         # RedEdge - Red
    ndwi = nd(r[:, 1], r[:, 4])                         # Green   - NIR
    return (np.concatenate([nb, ndci[:, None], ndwi[:, None]], 1).astype(np.float16),
            bad.any(axis=1))


# ── 눈으로 보는 확인 ───────────────────────────────────────────────────────
def save_viz(out, date, boxes, pick, x, y, cut):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    vd = os.path.join(out, "viz")
    os.makedirs(vd, exist_ok=True)
    with rasterio.open(anal(date, "greenalgae.tif")) as s:
        for k in pick:
            y0, x0, vf, npos = boxes[k]
            ga = np.nan_to_num(s.read(1, window=Window(x0, y0, TILE, TILE)),
                               nan=0.0, posinf=0.0, neginf=0.0)
            rgb = np.stack([np.clip(x[k, 2], 0, 1), np.clip(x[k, 1], 0, 1),
                            np.clip(x[k, 0], 0, 1)], -1).astype(np.float32)
            lb = y[k]
            fig, ax = plt.subplots(1, 4, figsize=(17, 4.6))
            ax[0].imshow(rgb); ax[0].set_title("RGB (scene p2~p98)")
            ax[1].imshow(ga, vmin=0, vmax=max(cut * 1.6, 1e-3), cmap="viridis")
            ax[1].set_title(f"greenalgae (cut={cut:.2f})")
            o = rgb.copy()
            o[lb == 1] = [1.0, 0.1, 0.1]                  # 심각 = 빨강
            o[lb == IGNORE] = o[lb == IGNORE] * 0.25      # 학습제외 = 어둡게
            ax[2].imshow(o); ax[2].set_title(f"label  pos={npos} ({100*npos/TILE**2:.2f}%)")
            ax[3].imshow(x[k, 5].astype(np.float32), vmin=-0.2, vmax=0.5, cmap="RdYlGn")
            ax[3].set_title("NDCI")
            for a_ in ax:
                a_.set_xticks([]); a_.set_yticks([])
            # 제목은 영문으로 — matplotlib 기본 폰트에 한글이 없어 네모로 깨진다
            fig.suptitle(f"{date}  y{y0} x{x0}  valid(water) {vf*100:.0f}%")
            fig.tight_layout()
            fig.savefig(os.path.join(vd, f"{date}_y{y0:05d}_x{x0:05d}.png"), dpi=85)
            plt.close(fig)


# ── main ─────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--dates", default="", help="쉼표 구분. 비우면 data/01_raw 전부")
    ap.add_argument("--stride", type=int, default=TILE,
                    help=f"타일 간격(화소). 기본 {TILE} = 겹치지 않음(조사 B 규약). "
                         f"학습용은 256 을 쓸 것 — 512 면 물가 양성의 7~19%%를 버린다")
    ap.add_argument("--min-valid", type=float, default=0.30,
                    help="타일 채택 기준 = 라벨 있는(물) 화소 비율. 조사 B 규약 0.30")
    ap.add_argument("--viz", type=int, default=0, help="촬영일마다 PNG N장 저장")
    ap.add_argument("--force", action="store_true", help="기존 산출물을 덮어쓴다")
    ap.add_argument("--dry", action="store_true", help="계획만 출력하고 아무것도 쓰지 않는다")
    ap.add_argument("--source", choices=["all", "odm"], default="all",
                    help="입력 정사영상. all=K-water All.tif · odm=우리가 raw 로 만든 것. "
                         "라벨은 어느 쪽이든 K-water greenalgae 기준이며, odm 이면 우리 격자로 재투영한다")
    a = ap.parse_args()

    dates = ([d.strip() for d in a.dates.split(",") if d.strip()] if a.dates
             else sorted(d for d in os.listdir(RAW)
                         if d[:2] == "20" and os.path.isdir(os.path.join(RAW, d))))
    for d in dates:
        for f in ("greenalgae.tif", "ndwi_b.tif"):        # 라벨은 항상 K-water 기준
            if not os.path.exists(anal(d, f)):
                print(f"[중단] 없다: {anal(d, f)}"); sys.exit(1)
        sp = source_path(d, a.source)
        if not os.path.exists(sp):
            print(f"[중단] 없다: {sp}"); sys.exit(1)

    idx_path = os.path.join(a.out, "index.json")
    if os.path.exists(idx_path) and not a.dry and not a.force:
        print(f"[중단] 이미 있다: {idx_path}\n       덮어쓰려면 --force")
        sys.exit(1)

    print(f"촬영일 {len(dates)}일 · 격자 {GRID}px · 타일 {TILE}px/간격 {a.stride} "
          f"· 채택기준 유효화소>={a.min_valid:.0%}")
    print(f"라벨 컷 = max(장면 P{CUT_PCT:.0f}, {CUT_FLOOR})  (조사 B)")
    print(f"\n{'촬영일':<10} {'분할':<5} {'유효셀':>7} {'P90':>8} {'컷':>8} {'셀양성':>7} "
          f"{'타일':>5} {'양성타일':>8} {'화소양성%':>9}")
    print("-" * 84)

    t0 = time.time()
    scenes, plans = {}, []
    for d in dates:
        lab, info, boxes = plan_scene(d, a.stride, a.min_valid, a.source)
        info["split"] = split_of(d)
        scenes[d] = info
        plans.append((d, lab, boxes))
        pp = 100.0 * info["px_pos"] / max(info["px_valid"], 1)
        print(f"{d:<10} {info['split']:<5} {info['cells_valid']:>7,} {info['cell_p90']:>8.3f} "
              f"{info['cut']:>8.3f} {info['cells_pos']:>7,} {info['tiles']:>5} "
              f"{info['tiles_pos']:>8} {pp:>8.2f}%", flush=True)

    n = sum(len(b) for _, _, b in plans)
    gb = n * (C * TILE * TILE * 2 + TILE * TILE) / 1e9
    cnt = {}
    for d in dates:
        cnt[scenes[d]["split"]] = cnt.get(scenes[d]["split"], 0) + scenes[d]["tiles"]
    print("-" * 84)
    print(f"타일 {n:,}장 · x.f16 {n*C*TILE*TILE*2/1e9:.2f} GB + y.u8 {n*TILE*TILE/1e9:.2f} GB "
          f"= {gb:.2f} GB → {a.out}")
    print(f"분할  train {cnt.get('train',0):,} · val {cnt.get('val',0):,} · test {cnt.get('test',0):,}")
    if a.dry:
        print(f"\n(--dry — 아무것도 쓰지 않았다 · {time.time()-t0:.0f}s)")
        return
    if n == 0:
        print("\n[중단] 타일이 0장이다"); sys.exit(1)

    os.makedirs(a.out, exist_ok=True)
    xm = np.lib.format.open_memmap(os.path.join(a.out, "x.f16"), mode="w+",
                                   dtype=np.float16, shape=(n, C, TILE, TILE))
    ym = np.lib.format.open_memmap(os.path.join(a.out, "y.u8"), mode="w+",
                                   dtype=np.uint8, shape=(n, TILE, TILE))

    rows, i = [], 0
    for d, lab, boxes in plans:
        raw, q = scene_bands(d, boxes, lab, a.source)
        x, bad = to_channels(raw, q)
        del raw
        yb = np.stack([lab[y0:y0 + TILE, x0:x0 + TILE] for y0, x0, _, _ in boxes])
        yb[bad] = IGNORE                                  # All.tif 결측 화소도 학습에서 뺀다
        scenes[d]["pct_lo"] = [round(float(v), 6) for v in q[:, 0]]
        scenes[d]["pct_hi"] = [round(float(v), 6) for v in q[:, 1]]
        for k, (y0, x0, vf, _) in enumerate(boxes):
            xm[i + k] = x[k]
            ym[i + k] = yb[k]
            rows.append({"i": i + k, "date": d, "frame": f"{d}_y{y0:05d}_x{x0:05d}",
                         "split": scenes[d]["split"], "y0": y0, "x0": x0,
                         "algae": round(float((yb[k] == 1).mean()), 6),
                         "ignore": round(float((yb[k] == IGNORE).mean()), 6)})
        if a.viz:
            pos = [k for k in range(len(boxes)) if boxes[k][3] > 0]
            neg = [k for k in range(len(boxes)) if boxes[k][3] == 0]
            pick = ([pos[j] for j in np.linspace(0, len(pos) - 1, min(a.viz, len(pos))).astype(int)]
                    if pos else [])
            need = a.viz - len(pick)
            if need > 0 and neg:
                pick += [neg[j] for j in np.linspace(0, len(neg) - 1, min(need, len(neg))).astype(int)]
            save_viz(a.out, d, boxes, sorted(set(pick)), x, yb, scenes[d]["cut"])
        i += len(boxes)
        print(f"  [{i:>5}/{n}] {d} 완료  ({time.time()-t0:.0f}s)", flush=True)
        del x, yb, bad

    xm.flush(); del xm
    ym.flush(); del ym

    # train_seg.py 의 프레임별 표준화를 항등식으로 만든다 (이미 장면별 정규화가 끝났다)
    st = np.zeros((n, C, 2), np.float32); st[:, :, 1] = 1.0
    sp = os.path.join(a.out, "stats.f32")
    np.save(sp, st)
    if not os.path.exists(sp) and os.path.exists(sp + ".npy"):
        os.replace(sp + ".npy", sp)

    json.dump({
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "kind": "tiles",
        "source": RAW,
        "shape": {"n": n, "c": C, "h": TILE, "w": TILE},
        "channels": CH,
        "stride": a.stride,
        "min_valid": a.min_valid,
        "split_dates": {"val": [d for d in dates if split_of(d) == "val"],
                        "test": [d for d in dates if split_of(d) == "test"],
                        "train": [d for d in dates if split_of(d) == "train"]},
        "label_rule": (f"격자 {GRID}px · 유효셀=물화소비율>={CELL_WATER_MIN} · "
                       f"셀값=물화소 greenalgae 평균 · 컷=max(장면P{CUT_PCT:.0f},{CUT_FLOOR}) "
                       f"(조사 B). 화소로 되편 뒤 비물 화소는 255"),
        "input_rule": (f"밴드 0~4 = 장면 물화소 p{PCT_LO:.0f}~p{PCT_HI:.0f} 정규화, "
                       f"클립[{CLIP_LO},{CLIP_HI}] · 채널 5=NDCI · 6=NDWI (원본 반사율로 계산, "
                       f"정규화하지 않음). stats.f32 는 평균0/표준편차1 = 재정규화 끄기"),
        "warning": ("greenalgae 절대농도는 실측과 안 맞는다. 이 라벨은 '촬영일별 수면 상위 10% "
                    "심각구역'이지 농도 기준 초과가 아니다. 2023년 12일은 대조할 실측이 없다"),
        "scenes": scenes,
        "frames": rows,
    }, open(idx_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print(f"\n[완료] {time.time()-t0:.0f}s")
    for f in ("x.f16", "y.u8", "stats.f32", "index.json"):
        p = os.path.join(a.out, f)
        if os.path.exists(p):
            print(f"  {f:<12} {os.path.getsize(p)/1e6:9.1f} MB")
    ya = np.array([r["algae"] for r in rows]); yi = np.array([r["ignore"] for r in rows])
    print(f"  타일당 심각 화소 평균 {ya.mean()*100:.2f}% · 심각 있는 타일 "
          f"{int((ya>0).sum())}/{n} ({100*(ya>0).mean():.1f}%) · 제외 화소 평균 {yi.mean()*100:.1f}%")


if __name__ == "__main__":
    main()
