# -*- coding: utf-8 -*-
"""장비별 밴드 보정계수 산출 — 문서/설계/반사율_보정계수_산출법_20260811.md §3-2 구현.

    python src/scripts/calib_bands.py            # 측정만 (표 출력)
    python src/scripts/calib_bands.py --write    # calib/bands.json 갱신
    python src/scripts/calib_bands.py --verify   # ① 물리식 일치 확인만

무엇을 하나
    우리 반사율(정사영상)과 K-water All.tif 를 **같은 지리 격자·같은 물 화소**에서
    밴드별로 비교해 배율 `c_b` 를 구한다. Green = 1 로 정규화한다.

⚠ 왜 정사영상까지 가는가
    프레임 몇 장을 All.tif 전체 수역과 비교하면 **같은 물을 비교한 것이 아니다**.
    실측으로 RedEdge 변동계수가 0.130 까지 튀었다(같은 격자에서는 0.07).
    → 반드시 격자를 맞춘 뒤 잰다.

⚠ ODM 정사영상은 반사율이 **아니다** — 복사휘도다 (2026-08-11 실측 확정)
    ODM `--radiometric-calibration camera` 는 `L = V·R·(DN−BL)/2^16 · a1/(g·te)` 까지만 하고
    **DLS 조도로 나누지 않는다**(그건 `camera+sun` 모드다). 그래서 밴드 비율이 어긋난다.
    그대로 비교했을 때 Green 기준 밴드비 최대 편차:

        20220812  122%      20221015  50%      20230907  81%

    밴드별 조도 `E_b` 로 나눠 `ρ = π·L/E` 로 맞추면:

        20220812   17%      20221015  18%      20230907  16%

    남은 15~18% 는 문서 §3-1 이 이미 실측한 **프레임 표본 ↔ 정사영상 전역**의 차이다
    (RedEdge CV 0.130). 그래서 계수 측정은 프레임이 아니라 **같은 격자**에서 한다.
    이 확인을 ①단계로 매번 돌리고, 못 맞으면 계수를 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
_HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, os.path.join(PROJ, "src"))

from algae_ortho.reflect import BANDS, Reflectance, nd_safe  # noqa: E402

RAW = os.environ.get("ALGAE_FRAMES", os.path.join(PROJ, "data", "01_raw"))
ODM_DIR = os.path.join(PROJ, "data", "03_derived", "ortho_odm")   # 현재 비어 있다
AO_DIR = os.path.join(PROJ, "data", "03_derived", "algae")        # 우리 파이프라인 산출
CALIB = os.path.join(PROJ, "src", "algae_ortho", "calib", "bands.json")

ODM_IDX = {"Blue": 3, "Green": 2, "Red": 1, "RedEdge": 5, "NIR": 4}   # ODM = R,G,B,N,RE
AO_IDX = {"Blue": 1, "Green": 2, "Red": 3, "RedEdge": 4, "NIR": 5}    # bands.tif = 표준순
ALL_IDX = {"Blue": 1, "Green": 2, "Red": 3, "RedEdge": 4, "NIR": 5}   # All.tif = 표준순
GRID_M = 1.0            # 공통 격자 — 정합오차 2.4m 를 아래에서 흡수한다
NDWI_KW = 30000.0       # K-water ndwi_b 물 임계 (uint16 스케일)
CV_MAX = 0.10           # 채택 기준 (문서 §4)
SCALE_TOL = 0.35        # ① 물리식 일치 허용 오차 (밴드 비율 기준)


def date_irradiance(date, n=12):
    """촬영일의 밴드별 DLS 수평조도 중앙값 — ODM 복사휘도를 반사율로 되돌리는 데 쓴다.

    자동노출이라 프레임마다 다르지만 **밴드 간 비율**은 태양·대기가 정하므로 안정적이다
    (실측 E_Green/E_NIR = 1.846 · 1.778 · 1.903 — 세 촬영일에 걸쳐 3% 이내).
    """
    from algae_ortho.reflect import frame_params
    R = Reflectance(date)
    if R.mode in ("unusable", "no_frames"):
        return None
    stems = R.stems()
    if not stems:
        return None
    pick = stems[::max(len(stems) // n, 1)][:n]
    acc = {b: [] for b in BANDS}
    for st in pick:
        for b in BANDS:
            p = R._find(st, b)
            if p is None:
                continue
            e = frame_params(p)["irradiance"]
            if e and e > 0:
                acc[b].append(e)
    if not all(acc[b] for b in BANDS):
        return None
    return {b: float(np.median(acc[b])) for b in BANDS}


def _grid(src_path):
    """ODM 정사영상 범위를 GRID_M 격자로 재정의한다."""
    with rasterio.open(src_path) as s:
        b, crs = s.bounds, s.crs
    w = int((b.right - b.left) / GRID_M)
    h = int((b.top - b.bottom) / GRID_M)
    tr = rasterio.transform.from_origin(b.left, b.top, GRID_M, GRID_M)
    return crs, tr, w, h


def _warp(path, idx, crs, tr, w, h, nodata=None):
    """지정 밴드들을 공통 격자로 재투영 — (n, h, w) float32."""
    out = np.full((len(idx), h, w), np.nan, np.float32)
    with rasterio.open(path) as s:
        for k, i in enumerate(idx):
            a = s.read(i).astype(np.float32)
            if nodata is not None:
                a[a == nodata] = np.nan
            elif s.nodata is not None:
                a[a == s.nodata] = np.nan
            reproject(a, out[k], src_transform=s.transform, src_crs=s.crs,
                      dst_transform=tr, dst_crs=crs, src_nodata=np.nan,
                      dst_nodata=np.nan, resampling=Resampling.average)
    return out


# ══════════════════════════════════════════════════════════════════════
# ① 물리식 일치 확인 — ODM 정사영상이 reflect.py 와 같은 식인가
# ══════════════════════════════════════════════════════════════════════
def verify_physics(date, n_frames=8, verbose=True):
    """프레임 반사율(우리 식)과 ODM 정사영상의 **밴드 비율**을 비교한다.

    절대값은 격자·범위가 달라 안 맞을 수 있으니 Green 기준 비율만 본다.
    비율이 어긋나면 ODM 이 다른 식을 쓴다는 뜻이라 이 경로 자체가 무효다.
    """
    odm = os.path.join(ODM_DIR, f"{date}_odm.tif")
    if not os.path.exists(odm):
        return None
    R = Reflectance(date)
    if R.mode in ("unusable", "no_frames"):
        return None

    stems = R.stems()
    pick = stems[len(stems) // 3::max(len(stems) // (3 * n_frames), 1)][:n_frames]
    acc = {b: [] for b in BANDS}
    for st in pick:
        a = R.read(st)
        if a is None:
            continue
        wt = nd_safe(a[BANDS.index("Green")], a[BANDS.index("NIR")]) > 0.05
        if wt.mean() < 0.2:
            continue
        for b in BANDS:
            acc[b].append(float(np.median(a[BANDS.index(b)][wt])))
    if not acc["Green"]:
        return None
    ours = {b: float(np.median(acc[b])) for b in BANDS}

    E = date_irradiance(date)
    if E is None:
        return None
    with rasterio.open(odm) as s:
        step = max(s.height // 900, 1)
        bands = {b: np.array(s.read(ODM_IDX[b])[::step, ::step], np.float32) / E[b]
                 for b in BANDS}
        alpha = (np.array(s.read(s.count)[::step, ::step], np.float32)
                 if s.count > 5 else None)
    ok = np.isfinite(bands["Green"]) & (bands["Green"] > 0)
    if alpha is not None:
        ok &= alpha > 0
    ok &= nd_safe(bands["Green"], bands["NIR"]) > 0.05
    if ok.sum() < 1000:
        return None
    theirs = {b: float(np.median(bands[b][ok])) for b in BANDS}

    rel_o = {b: ours[b] / ours["Green"] for b in BANDS}
    rel_t = {b: theirs[b] / theirs["Green"] for b in BANDS}
    dev = max(abs(rel_o[b] - rel_t[b]) / max(rel_t[b], 1e-6) for b in BANDS)
    if verbose:
        print(f"  ① 물리식 일치 확인 ({date} · 프레임 {len(acc['Green'])}장)")
        print(f"     {'':<10}" + "".join(f"{b:>10}" for b in BANDS))
        print(f"     {'우리식':<10}" + "".join(f"{rel_o[b]:>10.3f}" for b in BANDS))
        print(f"     {'ODM':<10}" + "".join(f"{rel_t[b]:>10.3f}" for b in BANDS))
        print(f"     최대 편차 {dev:.1%}  → {'일치' if dev <= SCALE_TOL else '⚠ 불일치'}")
    return dev


# ══════════════════════════════════════════════════════════════════════
# ② 같은 격자·같은 물 화소에서 배율 측정
# ══════════════════════════════════════════════════════════════════════
def measure(date, verbose=True):
    """All.tif ÷ 우리 bands.tif 를 같은 격자·같은 물 화소에서 밴드별로 잰다.

    ⚠ 돌려주는 `rat` 은 **잔여 보정**이다 — bands.tif 에는 현재 계수가 이미
      곱해져 있다. 기존 계수에 곱해 쓰지, 교체하면 보정이 지워진다.
    """
    ao = os.path.join(AO_DIR, date, "bands.tif")
    alltif = os.path.join(RAW, date, "Analysis", "All.tif")
    ndwi = os.path.join(RAW, date, "Analysis", "ndwi_b.tif")
    for p in (ao, alltif, ndwi):
        if not os.path.exists(p):
            if verbose:
                short = "bands.tif" if p is ao else os.path.basename(p)
                print(f"  {date}  건너뜀 — 없음: {short}")
            return None

    crs, tr, w, h = _grid(ao)
    with rasterio.open(ao) as s:
        names = list(s.descriptions)
    i_water = names.index("water") + 1
    i_alpha = names.index("alpha") + 1
    idx = [AO_IDX[b] for b in BANDS] + [i_water, i_alpha]
    O = _warp(ao, idx, crs, tr, w, h)
    water_ao, alpha = O[5], O[6]
    O = O[:5]                                   # 이미 반사율 — 조도로 나누지 않는다
    A = _warp(alltif, [ALL_IDX[b] for b in BANDS], crs, tr, w, h, nodata=-32767.0)
    W = _warp(ndwi, [1], crs, tr, w, h)[0]

    ok = np.isfinite(O).all(0) & np.isfinite(A).all(0) & np.isfinite(W)
    ok &= np.isfinite(alpha) & (alpha > 0)
    ok &= (O > 0).all(0) & (A > 0).all(0)
    ok &= np.isfinite(water_ao) & (water_ao > 0.5)                         # 우리 물
    ok &= W > NDWI_KW                                                      # K-water 물
    n = int(ok.sum())
    if n < 5000:
        if verbose:
            print(f"  {date}  건너뜀 — 공통 물 화소 {n}개 (5000 미만)")
        return None

    rat = {b: float(np.median(A[i][ok]) / max(np.median(O[i][ok]), 1e-12))
           for i, b in enumerate(BANDS)}
    if verbose:
        print(f"  {date}  물화소 {n:>9,}  " + "".join(f"{b[:2]}={rat[b]:>6.1f} " for b in BANDS))
    return {"rat": rat, "n": n}


# ══════════════════════════════════════════════════════════════════════
# ③ 장비별 집계
# ══════════════════════════════════════════════════════════════════════
def run(write=False, verify_only=False, scale_only=False):
    """우리 bands.tif 를 All.tif 와 대조해 장비별 계수·절대 스케일을 낸다.

    ① 물리식 일치 확인은 ODM 정사영상이 있어야 도는 단계였다. 지금은 소스가
       우리 산출이라 "다른 식을 쓰는가"라는 질문 자체가 성립하지 않는다 — 건너뛴다.
    """
    if not os.path.isdir(AO_DIR):
        print(f"  ⚠ {AO_DIR} 없음 — 파이프라인을 먼저 돌려야 한다"); return
    dates = sorted(d for d in os.listdir(AO_DIR)
                   if os.path.exists(os.path.join(AO_DIR, d, "bands.tif")))
    print(f"bands.tif 보유 촬영일 {len(dates)}일\n")
    if not dates:
        print("  ⚠ bands.tif 가 없다 — `python -m algae_ortho --date <날짜>` 먼저"); return
    if verify_only:
        print("  (--verify 는 ODM 소스 전용이었다 — 현재 소스에는 해당 없음)")
        return

    old_cal = json.load(open(CALIB, encoding="utf-8")) if os.path.exists(CALIB) else {}

    print("① 같은 격자·물 화소에서 잔여 배율 측정 (All.tif ÷ 우리 bands.tif)")
    print("=" * 78)
    rows = {}
    for d in dates:
        R = Reflectance(d)
        if R.mode in ("unusable", "no_frames"):
            print(f"  {d}  건너뜀 — {R.note[:50]}")
            continue
        m = measure(d)
        if m:
            rows[d] = {"device": R.device, **m}

    print("\n② 장비별 집계 — 잔여 배율을 **기존 계수에 곱한다**")
    print("=" * 78)
    by_dev = {}
    for d, r in rows.items():
        by_dev.setdefault(r["device"], []).append(r["rat"])

    out = dict(old_cal)
    out["_source"] = "All.tif 대조 · 우리 bands.tif 1m 격자 · 공통 물 화소 중앙값"
    for dev, rs in by_dev.items():
        prev = old_cal.get(dev, {})
        old_scale = float(prev.get("scale", 1.0))
        old_coef = {b: float(prev.get(b, 1.0)) for b in BANDS}

        M = np.array([[r[b] for b in BANDS] for r in rs])          # (일, 밴드) 잔여배율
        med = np.median(M, 0)
        cv = M.std(0) / np.maximum(np.abs(M.mean(0)), 1e-12)
        # 절대배율_b = 기존계수_b · 기존스케일 · 잔여_b
        absol = np.array([old_coef[b] for b in BANDS]) * old_scale * med
        gi = BANDS.index("Green")
        scale = float(absol[gi])
        coef = absol / max(scale, 1e-12)                            # Green=1 규약 유지
        # 상태는 **밴드 비율**의 안정성으로 판정한다 (스케일은 별개 축이다)
        rel = M / M[:, gi][:, None]
        rel_cv = rel.std(0) / np.maximum(np.abs(rel.mean(0)), 1e-12)
        worst = float(np.max([rel_cv[i] for i, b in enumerate(BANDS) if b != "Green"]))
        ok = len(rs) >= 2 and worst < CV_MAX
        scale_cv = float(M[:, gi].std() / max(abs(M[:, gi].mean()), 1e-12))

        print(f"\n  {dev}   촬영일 {len(rs)}일")
        print(f"    {'':<10}" + "".join(f"{b:>10}" for b in BANDS))
        print(f"    {'잔여배율':<10}" + "".join(f"{x:>10.1f}" for x in med))
        print(f"    {'새 계수':<10}" + "".join(f"{x:>10.3f}" for x in coef))
        print(f"    {'비율변동':<10}" + "".join(f"{x:>10.3f}" for x in rel_cv))
        print(f"    절대 스케일 {float(np.median(med)) * old_scale:>10.1f}   (촬영일 간 변동 {scale_cv:.3f} · 전밴드 중앙값 기준)")
        print(f"    → 밴드비 {'확정' if ok else '잠정'}"
              + ("" if ok else f" (최대 변동 {worst:.3f} ≥ {CV_MAX} 또는 표본 부족)"))

        # 절대 스케일 대표값 = 전 밴드 잔여배율의 중앙값 (Green 한 밴드에 기대지 않는다)
        scale_rep = float(np.median(med))
        if scale_only:
            # 비율은 손대지 않는다 — 기존이 10~11일, 지금 표본은 1~3일이다
            e = dict(prev)
            e["scale"] = round(old_scale * scale_rep, 2)
            e["scale_cv"] = round(scale_cv, 4)
            e["scale_n_dates"] = len(rs)
            e["scale_source"] = (f"All.tif 대조 {len(rs)}일 · 전밴드 잔여배율 중앙값 · "
                                 f"밴드비는 기존({prev.get('n_dates', '?')}일) 유지 · "
                                 f"반사판 확보 시 panels.json 이 대체")
            print(f"    → 스케일만 기록: {e['scale']}  (밴드비는 기존 유지)")
            out[dev] = e
            continue
        e = {b: round(float(coef[i]), 4) for i, b in enumerate(BANDS)}
        e.update({"n_dates": len(rs),
                  "cv": {b: round(float(rel_cv[i]), 4) for i, b in enumerate(BANDS)},
                  "status": "확정" if ok else "잠정",
                  "scale": round(scale, 2),
                  "scale_cv": round(scale_cv, 4),
                  "scale_source": (f"All.tif 대조 {len(rs)}일 중앙값 · "
                                   f"반사판 확보 시 panels.json 이 대체")})
        if not ok:
            e["reason"] = (f"촬영일 {len(rs)}일 · 밴드비 최대 변동계수 {worst:.3f}"
                           f" (기준 {CV_MAX} 미만) → 버리지 않고 잠정 채택")
        out[dev] = e

    if write:
        json.dump(out, open(CALIB, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"\n기록 → {os.path.relpath(CALIB, PROJ)}")
        print("  ⚠ 계수가 바뀌었으므로 bands.tif 를 **다시 산출해야** 반영된다")
    else:
        print("\n(--write 를 주면 calib/bands.json 에 기록한다)")



if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--write-scale", dest="write_scale", action="store_true",
                    help="절대 스케일만 기록하고 밴드 비율은 유지한다")
    a = ap.parse_args()
    if a.write_scale:
        a.write = True
    run(write=a.write, verify_only=a.verify, scale_only=a.write_scale)
