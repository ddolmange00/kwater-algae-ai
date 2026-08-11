# -*- coding: utf-8 -*-
"""★ B안 — 로우 프레임에 모델을 돌리고, **그 결과를 정사영상으로 합성**한다.

    uv run python src/scripts/infer_frames_ortho.py --date 20221021
    uv run python src/scripts/infer_frames_ortho.py --date 20221021 --wsurf 115 --res 0.5

왜 A안(정사영상 → 모델)이 아니라 B안인가 — 실측 근거
====================================================
    합성이 정보를 깎는다      ODM 정사영상 규칙 IoU 0.2739 vs All.tif 0.4333 (63%)
                            모자이크 이음매로 |∇NDCI| 꼬리비 7.8배 (All.tif 4.4배)
    A안은 이미 실패했다       정사영상으로 학습 v1 0.1924 · v2 0.2099 < 규칙 0.2739
    모델이 이미 프레임을 먹는다  1차 학습 입력 = 880×1200×5 상대반사율 (재학습 불필요)
    겹침이 자산이 된다        지점당 5.8장 관측 → 확률 평균 시 잡음 1/√5.8
                            + 관측 간 표준편차 = **신뢰도 지도**가 공짜로 나온다

★ 그리고 `ortho_direct.py` 가 반사율에서 겪던 문제가 **확률맵에서는 사라진다**
    방사 배율 오차   확률은 0~1 이라 무관
    육지 이중상      물만 그리므로 무관
    미세질감 소실    확률맵은 원래 부드럽다
    → 남는 과제는 수면 평면 높이 하나뿐이다.

입력 (전부 이미 있는 것)
------------------------
    data/02_interim/<날짜>/IMG_xxxx_x.npy       (5,880,1200) float16 상대반사율
                          IMG_xxxx_valid.npy    (880,1200)   bool
    data/03_derived/_odm_work/<날짜>/opensfm/reconstruction.json   SfM 자세
    runs/base_6ch/best.pt                        smp.Unet(resnet34) 6채널

⚠ 전처리 규약을 학습과 **똑같이** 맞춘다 (train_seg.py 참조)
    ① 5밴드를 그 프레임의 유효화소로 밴드별 표준화  (x − μ)/σ
    ② NDCI 는 **원본 반사율**로 계산해 **표준화하지 않고** 6번째 채널로 붙인다 (0 이 물리 기준)
    ③ 밴드순서 [Blue, Green, Red, RedEdge, NIR] → NDCI = (idx3 − idx2)/(idx3 + idx2)

⚠ 좌표 규약 — 전처리가 밴드정합 후 **40px crop** 했다
    전처리 (880,1200) 의 (0,0) = 원본 (960,1280) 의 (40,40)
    카메라 모델은 원본 기준이므로 표본 추출 시 40 을 빼준다.

출력 (data/03_derived/pred_frames/)
    <날짜>_prob.tif    1 확률평균 · 2 관측표준편차(신뢰도) · 3 관측수 · 4~6 RGB(표시용)
    <날짜>_grade.png   등급 분포도 (연속 확률 → 관심/경계/심각)
    <날짜>_prob.json   요약
"""
import argparse
import glob
import json
import os
import sys
import time

import numpy as np
import rasterio
from rasterio.transform import Affine

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import ortho_direct as od                                      # noqa: E402  투영 엔진 재사용

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJ = od.PROJ
INTERIM = os.path.join(PROJ, "data", "02_interim")
OUT = os.path.join(PROJ, "data", "03_derived", "pred_frames")
CROP = 40                       # 전처리가 잘라낸 가장자리 (원본 960×1280 → 880×1200)
DEFAULT_CKPT = os.path.join(PROJ, "runs", "base_6ch", "best.pt")

GRID_M = 9.2                    # 판정 격자 (정합오차 2.4m 를 견디는 최소 크기)
CELL_WATER_MIN = 0.5            # 셀이 물로 인정되는 최소 물화소 비율

# 등급 — **셀 단위 녹조 비율**을 그날 물 셀 분포의 분위수로 나눈다 (+ 절대 하한)
#
# ⚠ 화소 확률을 그대로 등급화하면 안 된다 (실측): Dice+Focal 로 학습한 모델은 출력이
#   사실상 이진이라 p95=0.001 · p99=0.855 처럼 0 과 1 로 몰린다 — 계단이 안 생긴다.
#   9.2m 셀 안에서 **모델이 양성으로 본 비율**을 셀 값으로 쓰면 자연히 연속량이 된다.
#   ("이 구역의 몇 %가 녹조인가" — 사람이 읽기에도 이쪽이 자연스럽다)
GRADES = [("심각", 95.0, (0.90, 0.10, 0.08)),
          ("경계", 90.0, (0.98, 0.55, 0.10)),
          ("관심", 70.0, (0.99, 0.88, 0.30))]
CELL_FLOOR = 0.05               # 셀의 5% 도 녹조가 아니면 등급을 매기지 않는다
PROB_BIN = 0.5                  # 화소를 양성으로 볼 확률 임계


def build_input(x_raw, valid, channels=6):
    """학습과 동일한 규약으로 모델 입력을 만든다."""
    x = np.asarray(x_raw, np.float32)
    v = valid & np.isfinite(x).all(0)
    if not v.any():
        return None
    mu = x[:, v].mean(1)[:, None, None]
    sd = x[:, v].std(1)[:, None, None] + 1e-6
    xs = (x - mu) / sd
    if channels > 5:
        red, rededge = x[2], x[3]                 # 원본 반사율에서 (표준화 전)
        den = rededge + red
        ndci = np.zeros_like(den)
        m = np.abs(den) > 1e-9
        ndci[m] = (rededge[m] - red[m]) / den[m]
        xs = np.concatenate([xs, np.clip(ndci, -1, 1)[None]], 0)
    return np.nan_to_num(xs[:channels], nan=0.0, posinf=0.0, neginf=0.0)


def infer_frame(model, dev, xin):
    """패딩 → 추론 → 확률 (원 크기로 되돌림)."""
    import torch
    c, h, w = xin.shape
    ph, pw = (-h) % 32, (-w) % 32
    if ph or pw:
        xin = np.pad(xin, ((0, 0), (0, ph), (0, pw)), mode="reflect")
    t = torch.from_numpy(xin[None]).to(dev)
    with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16,
                                         enabled=dev.type == "cuda"):
        p = torch.sigmoid(model(t)).squeeze().float().cpu().numpy()
    return p[:h, :w]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--ckpt", default=DEFAULT_CKPT)
    ap.add_argument("--channels", type=int, default=None, help="기본 = 체크포인트 값")
    ap.add_argument("--wsurf", default="auto")
    ap.add_argument("--res", type=float, default=0.5, help="출력 해상도 m/px")
    ap.add_argument("--sweep-range", default="85,150,5")
    ap.add_argument("--limit", type=int, default=0, help="캡처 N개만 (시험용)")
    a = ap.parse_args()

    import torch
    import segmentation_models_pytorch as smp

    # ── 자세 ────────────────────────────────────────────────────────────
    cam, shots, ref = od.load_recon(a.date)
    M, res_fit = od.enu_to_utm_affine(ref["latitude"], ref["longitude"])
    print(f"■ {a.date} · SfM 자세 {len(shots)}장 · 카메라 {cam['width']}×{cam['height']}")

    # ── 모델 ────────────────────────────────────────────────────────────
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(a.ckpt, map_location=dev, weights_only=False)
    ch = a.channels or ck.get("args", {}).get("channels", 6)
    enc = ck.get("args", {}).get("encoder", "resnet34")
    model = smp.Unet(enc, encoder_weights=None, in_channels=ch, classes=1).to(dev)
    model.load_state_dict(ck["model"]); model.eval()
    print(f"  모델 {os.path.basename(os.path.dirname(a.ckpt))} · {enc} · {ch}채널 "
          f"· 학습 val IoU {ck.get('best', float('nan')):.4f} · {dev}")

    # ── 수면 평면 ────────────────────────────────────────────────────────
    if a.wsurf == "auto":
        lo, hi, st = [float(v) for v in a.sweep_range.split(",")]
        print(f"\n수면 평면 탐색 (평면 스윕 스테레오) {lo}~{hi} m")
        wsurf, _ = od.sweep_planes(a.date, shots, cam, np.arange(lo, hi + 1e-9, st),
                                   True, 0.5, 14, 2)
        if wsurf is None:
            print("탐색 실패"); return
        print(f"  → z = {wsurf:.1f} m")
    else:
        wsurf = float(a.wsurf)

    # ── 프레임별 추론 → 지상 투영·평균 ───────────────────────────────────
    names = sorted(shots)
    if a.limit:
        names = names[::max(len(names) // a.limit, 1)][:a.limit]

    corners = [c for c in (od.footprint(shots[n], cam, wsurf) for n in names) if c is not None]
    corners = np.concatenate(corners)
    e0, n0 = corners.min(0) - 20
    e1, n1 = corners.max(0) + 20
    W = int(np.ceil((e1 - e0) / a.res)); H = int(np.ceil((n1 - n0) / a.res))
    print(f"\n추론·합성 · 캡처 {len(names)} · 격자 {W}×{H} @ {a.res} m/px · 평면 z={wsurf:.1f}")

    S = np.zeros((H, W), np.float32)       # Σ w·p
    S2 = np.zeros((H, W), np.float32)      # Σ w·p²
    WT = np.zeros((H, W), np.float32)      # Σ w
    WATER = np.zeros((H, W), np.float32)   # Σ w·물여부  (프레임 NDWI 기준)
    RGB = np.zeros((3, H, W), np.float32)
    RGBW = np.zeros((H, W), np.float32)

    ge = e0 + (np.arange(W) + 0.5) * a.res
    gn = n1 - (np.arange(H) + 0.5) * a.res
    t0 = time.time()
    used = 0
    for fi, name in enumerate(names):
        stem = name.rsplit("_", 1)[0]
        xp = os.path.join(INTERIM, a.date, f"{stem}_x.npy")
        vp = os.path.join(INTERIM, a.date, f"{stem}_valid.npy")
        if not (os.path.exists(xp) and os.path.exists(vp)):
            continue
        x_raw = np.load(xp)
        valid = np.load(vp)
        # 물마스크 = 전처리가 만든 draft(NDCI). 물이 아닌 곳은 NaN 이다.
        dp = os.path.join(INTERIM, a.date, f"{stem}_draft.npy")
        water_f = np.isfinite(np.load(dp)).astype(np.float32) if os.path.exists(dp) \
            else np.ones(valid.shape, np.float32)
        xin = build_input(x_raw, valid, ch)
        if xin is None:
            continue
        prob = infer_frame(model, dev, xin)                    # (880,1200)
        s = shots[name]

        cs = od.footprint(s, cam, wsurf)
        if cs is None or len(cs) < 3:
            continue
        i0 = max(int((n1 - cs[:, 1].max()) / a.res) - 2, 0)
        i1 = min(int((n1 - cs[:, 1].min()) / a.res) + 2, H)
        j0 = max(int((cs[:, 0].min() - e0) / a.res) - 2, 0)
        j1 = min(int((cs[:, 0].max() - e0) / a.res) + 2, W)
        if i1 - i0 < 2 or j1 - j0 < 2:
            continue

        EE, NN = np.meshgrid(ge[j0:j1], gn[i0:i1])
        u, v, okp, cosang = od.project(EE, NN, wsurf, s["R"], s["C"], cam)
        uc, vc = u - CROP, v - CROP                            # 전처리 crop 보정
        pv, oks = od.bilinear(prob, uc, vc)
        w = od.edge_feather(uc, vc, prob.shape[1], prob.shape[0]) * np.clip(cosang, 0, 1) ** 4
        w = np.where(okp & oks & np.isfinite(pv), w, 0.0).astype(np.float32)
        if not w.any():
            continue
        pv = np.where(w > 0, pv, 0.0).astype(np.float32)
        S[i0:i1, j0:j1] += w * pv
        S2[i0:i1, j0:j1] += w * pv * pv
        WT[i0:i1, j0:j1] += w
        wv, _ = od.bilinear(water_f, uc, vc)
        WATER[i0:i1, j0:j1] += w * np.where(w > 0, wv, 0.0)

        for bi, band in enumerate((2, 1, 0)):                  # Red, Green, Blue
            bv, _ = od.bilinear(np.asarray(x_raw[band], np.float32), uc, vc)
            RGB[bi, i0:i1, j0:j1] += w * np.where(w > 0, bv, 0.0)
        RGBW[i0:i1, j0:j1] += w
        used += 1
        if fi % 25 == 0 or fi == len(names) - 1:
            print(f"    {fi+1}/{len(names)}  {time.time()-t0:.0f}s", flush=True)

    if used == 0:
        print("사용된 캡처가 0 — 전처리 산출(_x.npy)이 있는지 확인할 것"); return

    prob_mean = np.divide(S, WT, out=np.zeros_like(S), where=WT > 0)
    var = np.divide(S2, WT, out=np.zeros_like(S2), where=WT > 0) - prob_mean ** 2
    prob_std = np.sqrt(np.maximum(var, 0))
    rgb = np.divide(RGB, RGBW[None], out=np.zeros_like(RGB), where=RGBW[None] > 0)
    cov = WT > 0
    print(f"\n  캡처 {used}장 사용 · 피복 {cov.mean()*100:.1f}% · "
          f"화소당 겹침 중앙 {np.median(WT[cov]):.2f}")

    # ── 등급 ────────────────────────────────────────────────────────────
    # ── 9.2m 격자로 묶는다 — 셀 값 = 그 셀 물화소 중 모델이 양성으로 본 비율 ──
    water = np.divide(WATER, WT, out=np.zeros_like(WATER), where=WT > 0) > 0.5
    pos = cov & water & (prob_mean >= PROB_BIN)
    k = max(int(round(GRID_M / a.res)), 1)
    H2, W2 = (H // k) * k, (W // k) * k
    shp = (H2 // k, k, W2 // k, k)
    n_w = water[:H2, :W2].reshape(shp).sum(axis=(1, 3), dtype=np.float32)
    n_p = pos[:H2, :W2].reshape(shp).sum(axis=(1, 3), dtype=np.float32)
    cell_valid = (n_w / (k * k)) >= CELL_WATER_MIN
    cell_val = np.divide(n_p, n_w, out=np.zeros_like(n_p), where=n_w > 0)   # 셀 녹조 비율

    # 낮은 등급부터 칠하고 높은 등급이 덮어쓴다 → 0 정상 · 1 관심 · 2 경계 · 3 심각
    cv_ = cell_val[cell_valid]
    cell_grade = np.zeros(cell_val.shape, np.uint8)
    info_g = {}
    for gi, (gname, pct, _) in enumerate(reversed(GRADES)):    # 관심 → 경계 → 심각
        cut = max(float(np.percentile(cv_, pct)) if cv_.size else 1.0, CELL_FLOOR)
        m = cell_valid & (cell_val >= cut)
        cell_grade[m] = gi + 1
        info_g[gname] = {"cut": round(cut, 4), "cells": int(m.sum()),
                         "km2": round(float(m.sum()) * (k * a.res) ** 2 / 1e6, 4)}
    print(f"  물 셀 {int(cell_valid.sum()):,} · 셀 녹조비율 중앙 "
          f"{float(np.median(cv_)) if cv_.size else 0:.3f} · p95 "
          f"{float(np.percentile(cv_, 95)) if cv_.size else 0:.3f}")

    grade = np.zeros((H, W), np.uint8)                       # 화소로 펴서 저장·표시
    grade[:H2, :W2] = np.repeat(np.repeat(cell_grade, k, 0), k, 1)
    grade[~water] = 0

    os.makedirs(OUT, exist_ok=True)
    A = Affine(M[0, 0] * a.res, -M[0, 1] * a.res, M[0, 0] * e0 + M[0, 1] * n1 + M[0, 2],
               M[1, 0] * a.res, -M[1, 1] * a.res, M[1, 0] * e0 + M[1, 1] * n1 + M[1, 2])
    tif = os.path.join(OUT, f"{a.date}_prob.tif")
    prof = dict(driver="GTiff", width=W, height=H, count=7, dtype="float32",
                crs=od.UTM, transform=A, compress="deflate", tiled=True, BIGTIFF="IF_SAFER")
    with rasterio.open(tif, "w", **prof) as dst:
        for i, (arr, nm) in enumerate(((prob_mean, "prob_mean"), (prob_std, "prob_std"),
                                       (WT, "obs_weight"), (rgb[0], "R"), (rgb[1], "G"),
                                       (rgb[2], "B"), (cov.astype(np.float32), "alpha"))):
            dst.write(arr.astype(np.float32), i + 1)
            dst.set_band_description(i + 1, nm)
    print(f"  → {tif}")

    # ── 그림 ────────────────────────────────────────────────────────────
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    for fam in ("Malgun Gothic", "AppleGothic", "NanumGothic"):
        try:
            matplotlib.font_manager.findfont(fam, fallback_to_default=False)
            matplotlib.rcParams["font.family"] = fam
            matplotlib.rcParams["axes.unicode_minus"] = False
            break
        except Exception:
            continue
    f = max(max(H, W) // 1500, 1)
    dn = lambda z: z[::f, ::f]
    cv = dn(cov)
    disp = np.dstack([dn(rgb[0]), dn(rgb[1]), dn(rgb[2])])
    q = disp[cv]
    lo, hi = (np.percentile(q, [2, 98]) if q.size else (0, 1))
    disp = np.clip((disp - lo) / max(hi - lo, 1e-9), 0, 1)
    disp[~cv] = 1.0
    ov = disp.copy()
    g = dn(grade)
    for gi, (gname, _, col) in enumerate(GRADES):
        ov[g == (len(GRADES) - gi)] = col
    pm = np.where(cv, dn(prob_mean), np.nan)

    fig, ax = plt.subplots(1, 3, figsize=(24, 8))
    ax[0].imshow(disp); ax[0].set_title(f"{a.date} · 촬영 당시 RGB (프레임 {used}장 합성)")
    im = ax[1].imshow(pm, cmap="turbo", vmin=0, vmax=1)
    ax[1].set_title("모델 확률 (연속) — 평균")
    fig.colorbar(im, ax=ax[1], fraction=0.035)
    ax[2].imshow(ov)
    ax[2].set_title("등급  " + " · ".join(
        f"{n} {info_g[n]['cells']:,}" for n, _, _ in GRADES))
    for x_ in ax:
        x_.axis("off")
    fig.tight_layout()
    png = os.path.join(OUT, f"{a.date}_grade.png")
    fig.savefig(png, dpi=95, bbox_inches="tight")
    plt.close(fig)
    print(f"  → {png}")

    js = {"date": a.date, "ckpt": a.ckpt, "channels": ch, "wsurf": wsurf, "res": a.res,
          "captures_used": used, "coverage": round(float(cov.mean()), 4),
          "overlap_median": round(float(np.median(WT[cov])), 2),
          "prob_median": round(float(np.median(prob_mean[cov])), 4),
          "water_cells": int(cell_valid.sum()),
          "grades": info_g, "sec": round(time.time() - t0, 1)}
    json.dump(js, open(os.path.join(OUT, f"{a.date}_prob.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"\n  등급: " + " · ".join(
        f"{n} 컷 {info_g[n]['cut']:.3f} → {info_g[n]['cells']:,}화소" for n, _, _ in GRADES))
    print(f"  소요 {time.time()-t0:.0f}초")


if __name__ == "__main__":
    main()
