# -*- coding: utf-8 -*-
"""녹조 분포도 산출 방법 비교 — 기관 실물을 기준선으로.

    python src/analysis/compare_three_methods.py [촬영일 ...]

비교 대상 4가지
---------------
  기관 실물   `Analysis/greenalgae.tif` — K-water 가 실제 납품한 Chl-a 분포도(mg/m³)
  식① 회남     자연로그 14항 경험식 재현 (기관 운영 알고리즘 계열)
  식② NDCI     K-water 설명서가 제시한 대표 지수, 임계 0.10
  UNet 모델    팀 5,000장 학습 모델

⚠️ 물마스크는 방법의 일부다 (2026-08-10 팩트체크 — 대표 지적으로 정정)
------------------------------------------------------------------
K-water 설명서 처리 흐름 = *"① 반사율 원본 → ② NDWI 수체 분리 → ③ **물 영역에**
녹조 지수 → ④ 결과 표출"*. 실측으로도 확인했다 — 납품 `greenalgae.tif` 의 양성 화소
**100.00%** 가 기관 물마스크 `ndwi_b.tif` 안에 있다(4개 촬영일 전부).

따라서 **주 비교는 물마스크를 적용한 운영 조건**에서 한다.
마스크를 벗긴 값은 "지수 자체가 육지를 구분하는가" 를 보는 **보조 진단**일 뿐이며,
그것을 기존식의 오탐률로 제시하면 기관 방식을 왜곡하는 것이다.

왜 All.tif 격자인가
-------------------
- 식① 회남은 **절대반사율에서만 정당하다.** 밴드 게인이 어긋나면 결과가 무작위가 된다
  (실측: 밴드별 배율 오차 주입 시 Spearman −0.007 ~ 0.754, 상위10% IoU 0.005 ~ 0.236)
- 식② NDCI 는 두 밴드 비율의 단조함수라 **밴드 배율에 완전 불변**(ρ = 1.000)
- 모델만 학습 스케일(상대반사율)에 묶여 있다 → 촬영일별 실측 배율로 정합해 먹인다
- 그리고 기관 실물이 이 격자에만 존재한다

측정 축
-------
① 기관 실물 재현도 : 각 방법이 기관 분포도와 얼마나 겹치는가 (IoU · Recall · Precision)
② 스컴 캐치        : 물에 둘러싸인 NDWI≤0 구멍 — 물마스크가 놓치는 표면 집적
③ 위험구역         : 물 대비 녹조 면적 · 촬영일 간 심각도 순위
④ (보조) 육지 반응 : 마스크를 벗겼을 때 지수가 육지를 얼마나 양성으로 내는가
"""

import argparse
import json
import math
import os
import sys
import warnings

import numpy as np
import rasterio
from rasterio.enums import Resampling

warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW, ROOT  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "apps", "algae_labeler", "tools"))
sys.path.insert(0, os.path.join(ROOT, "src"))
import algae_rule  # noqa: E402

BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]
NDCI_THR = 0.10          # 식② 운영 임계 (K-water 설명서 기준)
SCUM_MAX = 200_000       # 이 크기 이하의 물속 구멍을 스컴 후보로 본다 (algae_rule.HOLE_MAX 와 동일)
TILE, OVERLAP = 512, 64


# ── 지표 ────────────────────────────────────────────────────────────────
def honam(b, g, r, re_, n):
    """K-water 제공 식① — 자연로그 14항. 절대반사율 전제."""
    with np.errstate(all="ignore"):
        s = b + r + g + n
        return 2.7182818284 ** (
            102.948
            - 24.4753 * np.log(b) - 90.6903 * np.log(g) + 57.8104 * np.log(r)
            + 2.722 * np.log(re_) + 54.183 * np.log(n)
            + 49.9631 * ((n - r) / (n + r)) + 4.8174 * ((n - re_) / (n + re_))
            - 116.6939 * ((n - g) / (n + g)) - 4.8862 * (n / g)
            - 76.5456 * ((n - b) / (n + b))
            - 139.2102 * (b / s) - 299.3518 * (r / s) + 28.6047 * (g / s))


def ndci_of(a):
    with np.errstate(all="ignore"):
        return (a[3] - a[2]) / (a[3] + a[2])


def ndwi_of(a):
    with np.errstate(all="ignore"):
        return (a[1] - a[4]) / (a[1] + a[4])


def ndvi_of(a):
    with np.errstate(all="ignore"):
        return (a[4] - a[2]) / (a[4] + a[2])


# ── 입력 ────────────────────────────────────────────────────────────────
def load_alltif(date, long_side=0):
    """long_side=0 이면 원본 해상도 그대로.

    ⚠️ 축소하면 모델이 무너진다 (실측 20220831, 물 대비 녹조%):
        원본 0.26m 32.3% · 0.44m 59.7% · 0.87m 86.6% · 1.75m 98.9%
    같은 날 프레임에서의 모델 예측이 30.8% 이므로 **원본 해상도만 학습 조건과 정합**한다.
    식② NDCI 는 해상도에 거의 무관(13.1~14.4%)이라 이 제약은 모델 때문에 생긴다.
    """
    p = os.path.join(RAW, date, "Analysis", "All.tif")
    with rasterio.open(p) as s:
        sc = min(1.0, long_side / max(s.width, s.height)) if long_side else 1.0
        h, w = max(1, int(s.height * sc)), max(1, int(s.width * sc))
        a = s.read(out_shape=(s.count, h, w), resampling=Resampling.average).astype(np.float32)
        if s.nodata is not None:
            a[a == s.nodata] = np.nan
        gsd_m = abs(s.transform.a) * 111320 * math.cos(math.radians(s.bounds.bottom)) / sc
    a[a <= 0] = np.nan                      # 로그식이 음수·0 에서 정의되지 않는다
    return a, gsd_m * 100                   # cm/px


def load_official(date, shape):
    """기관 납품 산출물 — greenalgae.tif(Chl-a mg/m³) · ndwi_b.tif(물마스크).

    둘 다 All.tif 와 같은 지리 범위지만 격자가 다를 수 있어 out_shape 로 맞춘다.
    마스크는 nearest — 라벨·마스크에 보간 금지.
    """
    ana = os.path.join(RAW, date, "Analysis")
    h, w = shape

    def rd(name, mask_like=False):
        p = os.path.join(ana, name)
        if not os.path.isfile(p):
            return None
        with rasterio.open(p) as s:
            v = s.read(1, out_shape=(h, w),
                       resampling=Resampling.nearest if mask_like else Resampling.average
                       ).astype(np.float32)
            if s.nodata is not None:
                v[v == s.nodata] = np.nan
        return v

    ga = rd("greenalgae.tif")
    nw = rd("ndwi_b.tif", mask_like=True)
    water = None
    if nw is not None:
        # ndwi_b 는 촬영일에 따라 0/1 또는 0/255 로 저장돼 있다
        water = (nw > 0.5) if np.nanmax(nw) > 1.5 else (nw > 0)
    return ga, water


def frame_band_median(date, n_sample=24):
    """같은 촬영일 프레임(학습 입력 스케일)의 물 화소 밴드 중앙값."""
    import glob
    xs = sorted(glob.glob(os.path.join(ROOT, "data", "02_interim", date, "*_x.npy")))
    if not xs:
        return None, 0
    step = max(1, len(xs) // n_sample)
    acc = []
    for p in xs[::step][:n_sample]:
        x = np.load(p).astype(np.float64)
        if x.shape[0] != 5:
            x = np.moveaxis(x, -1, 0)
        vp = p.replace("_x.npy", "_valid.npy")
        v = np.load(vp).astype(bool) if os.path.isfile(vp) else np.ones(x.shape[1:], bool)
        w = (ndwi_of(x) > 0) & v & np.all(np.isfinite(x) & (x > 0), axis=0)
        if w.sum() < 5000:
            continue
        acc.append([np.median(x[i][w]) for i in range(5)])
    if not acc:
        return None, 0
    return np.median(np.array(acc), axis=0), len(acc)


# ── 모델 ────────────────────────────────────────────────────────────────
def model_prob(a_model, lm, device="cuda"):
    """(5,H,W) 학습 스케일 입력 → 녹조 확률 (H,W). 타일 추론 + 중앙 크롭 이어붙이기."""
    import torch
    _, H, W = a_model.shape
    x = lm.normalize(np.nan_to_num(a_model, nan=0.0))
    out = np.zeros((H, W), np.float32)
    cnt = np.zeros((H, W), np.float32)
    step = TILE - OVERLAP
    for y in range(0, max(H - OVERLAP, 1), step):
        for xx in range(0, max(W - OVERLAP, 1), step):
            y1, x1 = min(y + TILE, H), min(xx + TILE, W)
            y0, x0 = max(0, y1 - TILE), max(0, x1 - TILE)
            t = x[:, y0:y1, x0:x1]
            ph, pw = TILE - t.shape[1], TILE - t.shape[2]
            if ph or pw:
                t = np.pad(t, ((0, 0), (0, ph), (0, pw)), mode="reflect")
            with torch.no_grad():
                pr = lm.predict_prob(t, device=device)
            out[y0:y1, x0:x1] += pr[:y1 - y0, :x1 - x0]
            cnt[y0:y1, x0:x1] += 1.0
    return out / np.maximum(cnt, 1e-6)


# ── 영역 정의 ────────────────────────────────────────────────────────────
def regions(a, gsd):
    """물 / 육지 / 스컴후보 / 육지 세부(식생·비식생)를 나눈다."""
    import cv2
    finite = np.all(np.isfinite(a), axis=0)
    nw = ndwi_of(a)
    water = (nw > 0) & finite
    land = (~water) & finite

    # 물에 둘러싸인 NDWI≤0 구멍 = 스컴 후보 (NIR 급증으로 물마스크를 벗어난 표면 집적)
    holes = (~water) & finite
    n, lab, st, _ = cv2.connectedComponentsWithStats(holes.astype(np.uint8), 8)
    scum = np.zeros_like(water)
    H, W = water.shape
    for i in range(1, n):
        area = st[i, cv2.CC_STAT_AREA]
        if area > SCUM_MAX:
            continue
        x0, y0, ww, hh = (st[i, cv2.CC_STAT_LEFT], st[i, cv2.CC_STAT_TOP],
                          st[i, cv2.CC_STAT_WIDTH], st[i, cv2.CC_STAT_HEIGHT])
        if x0 == 0 or y0 == 0 or x0 + ww >= W or y0 + hh >= H:
            continue                        # 화면 가장자리에 닿은 것은 육지일 수 있다
        scum |= (lab == i)
    veg = land & (ndvi_of(a) > 0.2)         # 식생 — NDCI 가 가장 크게 반응하는 육지
    return dict(finite=finite, water=water, land=land, scum=scum,
                veg=veg, land_other=land & ~veg)


def frame_reference(date, lm, n_sample=20, device="cuda"):
    """같은 촬영일 프레임(= 학습 조건 그대로)에서의 모델·식② 예측.

    All.tif 산출이 학습 조건과 정합하는지 검증하는 기준선이다.
    """
    import glob
    xs = sorted(glob.glob(os.path.join(ROOT, "data", "02_interim", date, "*_x.npy")))
    if not xs:
        return None
    step = max(1, len(xs) // n_sample)
    pm, p2 = [], []
    for p in xs[::step][:n_sample]:
        x = np.load(p).astype(np.float32)
        if x.shape[0] != 5:
            x = np.moveaxis(x, -1, 0)
        vp = p.replace("_x.npy", "_valid.npy")
        v = np.load(vp).astype(bool) if os.path.isfile(vp) else np.ones(x.shape[1:], bool)
        w = (ndwi_of(x) > 0) & v & np.all(np.isfinite(x), axis=0)
        if w.sum() < 5000:
            continue
        prob = lm.predict_prob(lm.normalize(np.nan_to_num(x)), device=device)
        pm.append(algae_rule.clean(prob > lm.tau, w)[w].mean() * 100)
        p2.append(algae_rule.algae_mask(np.nan_to_num(ndci_of(x), nan=-1), w, NDCI_THR)[w].mean() * 100)
    if not pm:
        return None
    return {"프레임 수": len(pm),
            "모델 물대비%": round(float(np.mean(pm)), 3),
            "모델 프레임간 범위": [round(float(np.min(pm)), 2), round(float(np.max(pm)), 2)],
            "식② 물대비%": round(float(np.mean(p2)), 3)}


# ── 촬영일 1개 처리 ──────────────────────────────────────────────────────
def run_date(date, long_side, device="cuda"):
    from models import load_model

    a, gsd = load_alltif(date, long_side)
    reg = regions(a, gsd)

    # 물마스크는 기관 것을 쓴다 — 기관 파이프라인의 일부이므로 재현이 아니라 그대로 채택
    ga, off_water = load_official(date, a.shape[1:])
    water = (off_water & reg["finite"]) if off_water is not None else reg["water"]
    land = (~water) & reg["finite"]
    if water.sum() < 10_000:
        raise RuntimeError(f"{date}: 물 화소 부족 {water.sum()}")

    # 식② NDCI — 절대·상대 무관 (밴드 배율 불변)
    nd = ndci_of(a)
    m2 = algae_rule.algae_mask(np.nan_to_num(nd, nan=-1), water, NDCI_THR)
    m2_raw = algae_rule.algae_mask(np.nan_to_num(nd, nan=-1), reg["finite"], NDCI_THR)

    # 기준 면적 q% = 식②의 운영 면적. 위치 비교는 전 방법을 이 면적에 맞춘 뒤 한다
    q = float(m2[water].mean() * 100)

    def by_area(score, region, pct):
        """region 안에서 상위 pct% 가 되도록 이진화."""
        v = score[region]
        v = v[np.isfinite(v)]
        if v.size == 0 or not (0 < pct < 100):
            return np.zeros_like(region), float("nan")
        t = float(np.percentile(v, 100 - pct))
        s = np.nan_to_num(score, nan=-np.inf, posinf=np.inf)
        return algae_rule.clean(s > t, region), t

    # 식① 회남
    h = honam(*a)
    m1, thr1 = by_area(h, water, q)
    m1_raw, _ = by_area(h, reg["finite"], q)

    # 모델 — 촬영일별 실측 배율로 학습 스케일에 정합
    lm = load_model("unet", "best", device=device)
    fmed, n_fr = frame_band_median(date)
    amed = np.array([np.nanmedian(a[i][water]) for i in range(5)])
    gain = amed / fmed if fmed is not None else np.ones(5)
    prob = model_prob(a / gain[:, None, None], lm, device=device)
    m3 = algae_rule.clean(prob > lm.tau, water)          # 운영 임계 τ
    m3_raw = algae_rule.clean(prob > lm.tau, reg["finite"])
    m3_area, _ = by_area(prob, water, q)                 # 면적 정합본(위치 비교용)

    # 기관 실물
    m0 = m0_area = None
    if ga is not None:
        m0_area, thr0 = by_area(ga, water, q)
        m0 = m0_area
    else:
        thr0 = float("nan")

    def frac(m, r):
        return float(m[r].mean() * 100) if (m is not None and r.sum()) else float("nan")

    res = {
        "촬영일": date, "GSD_cm": round(gsd, 2), "격자": list(a.shape[1:]),
        "물마스크 출처": "기관 ndwi_b.tif" if off_water is not None else "우리 NDWI>0",
        "물 비율%": round(float(water[reg["finite"]].mean() * 100), 3),
        "밴드배율(All÷프레임)": {b: round(float(g), 4) for b, g in zip(BANDS, gain)},
        "배율 표본 프레임": n_fr,
        "기준 면적 q%": round(q, 3),
        "임계": {"식② NDCI": NDCI_THR, "모델 tau": lm.tau,
                "식① (면적정합)": round(float(thr1), 4),
                "기관 Chl-a (면적정합, mg/m³)": round(float(thr0), 3) if ga is not None else None},
        "방법": {},
    }

    # 운영 조건 면적 (각자 자기 임계)
    oper = {"식② NDCI": m2, "UNet 모델": m3}
    for k, m in oper.items():
        res["방법"].setdefault(k, {})["물 대비 녹조%(운영 임계)"] = round(frac(m, water), 3)
    if ga is not None:
        gv = ga[water]
        gv = gv[np.isfinite(gv)]
        res["기관 Chl-a 분포(물 영역, mg/m³)"] = {
            "중앙": round(float(np.median(gv)), 2),
            "p90": round(float(np.percentile(gv, 90)), 2),
            "p99": round(float(np.percentile(gv, 99)), 2),
            "최대": round(float(gv.max()), 2),
            "≥10 면적%": round(float((gv >= 10).mean() * 100), 3),
            "≥15 면적%": round(float((gv >= 15).mean() * 100), 3),
            "≥25 면적%": round(float((gv >= 25).mean() * 100), 3),
        }

    # ① 기관 실물 재현도 — 면적을 q% 로 맞춘 뒤 위치만 비교
    if m0 is not None:
        rep = {}
        for k, m in (("식① 회남", m1), ("식② NDCI", m2), ("UNet 모델", m3_area)):
            inter = float((m & m0 & water).sum())
            u = float(((m | m0) & water).sum())
            pos_m = float((m & water).sum())
            pos_0 = float((m0 & water).sum())
            rep[k] = {
                "IoU": round(inter / u, 4) if u else None,
                "Recall(기관 양성 중 잡은 %)": round(inter / pos_0 * 100, 2) if pos_0 else None,
                "Precision(자기 양성 중 기관과 겹친 %)": round(inter / pos_m * 100, 2) if pos_m else None,
            }
        res["① 기관 실물 재현도(면적 q% 정합)"] = rep

    # ② 스컴 · ③ 위험구역 · ④ 육지 반응(보조)
    for k, (m_op, m_raw) in (("식② NDCI", (m2, m2_raw)), ("UNet 모델", (m3, m3_raw)),
                             ("식① 회남", (m1, m1_raw))):
        d = res["방법"].setdefault(k, {})
        d["② 스컴후보 검출%(운영)"] = round(frac(m_op, reg["scum"]), 3)
        d["④ 육지 반응%(마스크 벗김·보조진단)"] = round(frac(m_raw, land), 3)
        d["   └ 식생에서%"] = round(frac(m_raw, reg["veg"]), 3)
        d["   └ 비식생 육지에서%"] = round(frac(m_raw, reg["land_other"]), 3)
    if m0 is not None:
        res["방법"].setdefault("기관 실물", {})["② 스컴후보 검출%(운영)"] = round(frac(m0, reg["scum"]), 3)
        res["방법"]["기관 실물"]["④ 육지 반응%(마스크 벗김·보조진단)"] = 0.0
        res["방법"]["기관 실물"]["   └ 주석"] = "기관 산출물은 물마스크 안에만 존재한다(실측 100.00%)"

    res["스컴후보 화소"] = int(reg["scum"].sum())
    res["식생 화소"] = int(reg["veg"].sum())

    # 방법 간 일치도(면적 q% 정합 · 물 영역)
    pair = {}
    P = {"식① 회남": m1, "식② NDCI": m2, "UNet 모델": m3_area}
    if m0 is not None:
        P = {"기관 실물": m0, **P}
    ks = list(P)
    for i in range(len(ks)):
        for j in range(i + 1, len(ks)):
            x1, x2 = P[ks[i]] & water, P[ks[j]] & water
            u = (x1 | x2).sum()
            pair[f"{ks[i]} ∩ {ks[j]}"] = round(float((x1 & x2).sum() / u), 4) if u else None
    res["교집합 IoU(물·면적정합)"] = pair

    # 학습 조건(프레임)과 정합하는지 검증 — All.tif 산출을 믿어도 되는지의 근거
    ref = frame_reference(date, lm, device=device)
    if ref:
        ref["All.tif − 프레임 차(모델, %p)"] = round(
            res["방법"]["UNet 모델"]["물 대비 녹조%(운영 임계)"] - ref["모델 물대비%"], 3)
        ref["All.tif − 프레임 차(식②, %p)"] = round(
            res["방법"]["식② NDCI"]["물 대비 녹조%(운영 임계)"] - ref["식② 물대비%"], 3)
    res["프레임 기준 대조"] = ref

    arrays = {"a": a, "water": water, "land": land, "scum": reg["scum"],
              "ndci": nd, "prob": prob,
              "m1": m1, "m2": m2, "m3": m3, "m3a": m3_area,
              "m1r": m1_raw, "m2r": m2_raw, "m3r": m3_raw}
    if m0 is not None:
        arrays["m0"] = m0
        arrays["ga"] = np.nan_to_num(ga, nan=0.0)
    return res, arrays


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*", default=["20220831", "20220920", "20230919", "20231012"])
    ap.add_argument("--long-side", type=int, default=0,
                    help="0 = 원본 해상도(권장). 축소하면 모델 예측이 무너진다 — load_alltif 주석 참조")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--viz-side", type=int, default=2000, help="저장하는 시각화 배열의 긴 변")
    ap.add_argument("--out", default=os.path.join(DERIVED, "compare3"))
    ap.add_argument("--force", action="store_true",
                    help="이미 결과가 있는 촬영일도 다시 계산한다")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    jp = os.path.join(args.out, "결과.json")

    # 촬영일당 수 분이 걸린다. 끝까지 모아서 한 번에 쓰면 중간에 끊길 때 전부 날아간다
    # (실제로 24일 실행이 17일째에 끊겨 16일치를 잃었다) → **촬영일마다 이어붙여 저장**한다.
    allres = []
    if os.path.isfile(jp):
        try:
            allres = json.load(open(jp, encoding="utf-8"))
        except Exception:
            allres = []
    done = {r["촬영일"] for r in allres}

    for d in args.dates:
        if d in done and not args.force:
            print(f"[{d}] 이미 있음 — 건너뜀 (--force 로 재계산)", flush=True)
            continue
        print(f"[{d}] 처리 중 …", flush=True)
        try:
            res, arr = run_date(d, args.long_side, args.device)
        except Exception as e:
            print(f"  실패: {type(e).__name__}: {e}")
            continue
        allres = [r for r in allres if r["촬영일"] != d] + [res]
        allres.sort(key=lambda r: r["촬영일"])
        # 시각화용 축소본만 저장한다 (원본 격자는 촬영일당 수백 MB).
        # 마스크는 nearest 로 줄인다 — 라벨·마스크에 보간 금지
        H = arr["water"].shape[0]
        st = max(1, int(np.ceil(max(arr["water"].shape) / args.viz_side)))
        sm = {k: v[::st, ::st] for k, v in arr.items() if k != "a"}
        sm["rgb"] = np.stack([arr["a"][2, ::st, ::st], arr["a"][1, ::st, ::st],
                              arr["a"][0, ::st, ::st]]).astype(np.float32)
        np.savez_compressed(os.path.join(args.out, f"{d}_viz.npz"), **sm)
        with open(jp, "w", encoding="utf-8") as f:          # ← 촬영일마다 갱신
            json.dump(allres, f, ensure_ascii=False, indent=1)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        print(f"  ✔ 누적 {len(allres)}일 저장", flush=True)

    print(f"\n저장 → {jp}  (총 {len(allres)}일)")


if __name__ == "__main__":
    main()
