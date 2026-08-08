#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Stage3 — 새 비행 프레임 → Chl-a 분포도 + 불확실성 밴드 (v2 파이프라인).  개발: 팀원

Stage0(패널보정+DOS) → Stage1(offset-강건 특징) → Stage2(GBM) → Stage3(분포도+conformal CI).
v1(map_v2 아님)의 '도메인 정렬' 대신 **물리 패널보정**으로 도메인 다리 → 이론적으로 더 정합.

사용:  export ALGAE_FRAMES=/프레임경로
       python scripts/chla_v2/map_v2.py 20220819 0104 --panel 0000 0001 0002
※ 로컬 미실행(설계·구현까지). 패널 인증반사율(radiometric.PANEL_REFLECTANCE)·DLS는 실물 확인 후 교체.
"""
import os, sys, argparse, warnings
import numpy as np
import pandas as pd
warnings.filterwarnings("ignore")
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
for _f in ("AppleGothic", "Apple SD Gothic Neo", "NanumGothic"):
    try:
        matplotlib.font_manager.findfont(_f, fallback_to_default=False)
        matplotlib.rcParams["font.family"] = _f; break
    except Exception:
        continue
matplotlib.rcParams["axes.unicode_minus"] = False
from sklearn.ensemble import HistGradientBoostingRegressor

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))  # src/scripts/chla_v2/ -> 프로젝트 루트
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))     # scripts/ (green_algae_from_frames)
import features as F
import radiometric as RC
from green_algae_from_frames import load_rad, DATA_ROOT, ORDER   # ORDER=[Blue,Green,Red,Rededge,Nir]

CSV = os.path.join(PROJ, "data", "03_derived", "매칭표_2022.csv")
OUT = os.path.join(PROJ, "data", "03_derived", "Chla_분포도_v2")
BANDS = ["b1_blue", "b2_green", "b3_red", "b4_rededge", "b5_nir"]


def st(x):
    lo, hi = np.nanpercentile(x, 2), np.nanpercentile(x, 98)
    return np.clip((x - lo) / (hi - lo + 1e-9), 0, 1)


def fit_final():
    """매칭표 전체로 최종 모델 적합(offset-강건 특징) + SAM 기준 + conformal 반폭."""
    df = pd.read_csv(CSV).dropna(subset=["chla"])
    R = df[BANDS].values.astype(float); y = df["chla"].values.astype(float)
    ref_hi, ref_lo = F.anchor_spectra(R, y)
    X, names = F.build(R, ref_hi, ref_lo)
    m = HistGradientBoostingRegressor(max_iter=400, learning_rate=0.05, l2_regularization=1.0,
                                      random_state=0).fit(X, np.log1p(y))
    resid = np.abs(y - np.expm1(m.predict(X)))
    return m, ref_hi, ref_lo, float(np.quantile(resid, 0.9))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date"); ap.add_argument("cid")
    ap.add_argument("--panel", nargs="+", default=["0000", "0001", "0002"], help="패널 프레임 cid")
    a = ap.parse_args()
    dd = os.path.join(DATA_ROOT, a.date)

    # Stage0 — 패널 empirical-line + DOS
    pr = RC.extract_panel_radiance(dd, a.panel, load_rad, ORDER)
    if pr is None:
        sys.exit("[에러] 패널 radiance 추출 실패 — --panel 프레임(캘리브레이션 반사판) 확인")
    E = RC.panel_irradiance(pr)
    B, G, R_, RE, NIR = [load_rad(dd, a.cid, b) for b in ORDER]
    rad = np.stack([B, G, R_, RE, NIR], -1)                     # (H,W,5)
    refl = RC.to_reflectance(rad, E)                            # 반사율
    ndwi = (refl[..., 1] - refl[..., 4]) / (refl[..., 1] + refl[..., 4] + 1e-9)
    ndvi = (refl[..., 4] - refl[..., 2]) / (refl[..., 4] + refl[..., 2] + 1e-9)
    water = (ndwi > 0) & (ndvi < 0.3)
    if water.sum() < 500:
        sys.exit(f"[에러] 물영역 작음({int(water.sum())}px)")
    refl, dark = RC.dos_correct(refl, water)                    # 가법 offset 제거

    # Stage1·2 — 특징 + 모델
    m, ref_hi, ref_lo, half = fit_final()
    X, _ = F.build(refl[water], ref_hi, ref_lo)
    chla = np.full(water.shape, np.nan, np.float32)
    chla[water] = np.clip(np.expm1(m.predict(X)), 0, None)

    # Stage3 — 렌더(분포 + 불확실성 ±half)
    os.makedirs(OUT, exist_ok=True)
    rgb = np.dstack([st(R_), st(G), st(B)])
    vmax = float(np.nanpercentile(chla, 98))
    fig, ax = plt.subplots(1, 3, figsize=(21, 6.5))
    ax[0].imshow(rgb); ax[0].set_title(f"{a.date}_{a.cid} RGB", fontsize=13); ax[0].axis("off")
    im = ax[1].imshow(chla, cmap="turbo", vmin=0, vmax=vmax)
    ax[1].set_title(f"Chl-a 분포 (㎍/L) · 패널보정+DOS", fontsize=13); ax[1].axis("off")
    plt.colorbar(im, ax=ax[1], fraction=0.046, pad=0.04).set_label("Chl-a (㎍/L)")
    ax[2].imshow(np.where(np.isnan(chla), np.nan, half), cmap="Greys", vmin=0, vmax=vmax)
    ax[2].set_title(f"불확실성 ±{half:.1f} ㎍/L (90% conformal)", fontsize=13); ax[2].axis("off")
    plt.suptitle(f"Chl-a 분포도 v2 (교차비행 설계) · 중앙 {np.nanmedian(chla):.1f} ㎍/L  |  개발: 팀원", fontsize=13)
    plt.tight_layout()
    fp = os.path.join(OUT, f"chla_v2_{a.date}_{a.cid}.png")
    plt.savefig(fp, dpi=110, bbox_inches="tight"); plt.close()
    print(f"[v2] {a.date}_{a.cid}: Chl-a 중앙 {np.nanmedian(chla):.2f} ㎍/L (±{half:.1f}) · 저장 {fp}")


if __name__ == "__main__":
    main()
