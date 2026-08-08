#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Chl-a 분포도 산출 — 학습된 Chl-a 모델(train_chla)을 22년 드론 프레임에 적용.

파이프라인:
  ① 원본 5밴드 프레임(radiance) → 물영역(NDWI>0 & 식생아님 NDVI<0.3)
  ② AI Hub 도메인 정렬: 물픽셀 밴드분포를 AI Hub 정답점 밴드분포에 선형정렬(median/std)
     — 낱장 프레임은 radiance(스케일 다름) & 모델은 AI Hub 반사율로 학습됨 → 도메인 다리.
  ③ 정렬 반사율에서 13 스펙트럴 피처(5밴드+8지수) 계산 → chla_model 적용(log공간→expm1)
  ④ Chl-a 분포도 렌더(컬러바) — 육지=투명

★정직한 한계: 절대 Chl-a는 '이 비행 물이 AI Hub 평균조건과 유사'라는 가정에 의존(도메인 정렬).
  → 공간 패턴(어디가 높은가)은 신뢰, 절대값은 근사. 정밀 절대값은 비행별 실측 앵커 필요.
  또한 낱장 프레임은 비정사(좌표 없음) → 지도가 아닌 프레임 단위 분포 이미지.

사용:  python scripts/chla_map.py 20220819 0104
"""
import os, sys, argparse, warnings
import numpy as np
import pandas as pd
import joblib
from scipy import ndimage
warnings.filterwarnings("ignore")
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
for _f in ("AppleGothic", "Apple SD Gothic Neo"):
    try:
        matplotlib.font_manager.findfont(_f, fallback_to_default=False)
        matplotlib.rcParams["font.family"] = _f; break
    except Exception:
        continue
matplotlib.rcParams["axes.unicode_minus"] = False

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from green_algae_from_frames import load_rad, DATA_ROOT, ORDER   # ORDER=[Blue,Green,Red,Rededge,Nir]

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트
MODEL = os.path.join(PROJ, "data", "03_derived", "chla_model", "chla_model.pkl")
CSV = os.path.join(PROJ, "data", "03_derived", "매칭표_2022.csv")
OUT = os.path.join(PROJ, "data", "03_derived", "Chla_분포도")
BANDS = ["b1_blue", "b2_green", "b3_red", "b4_rededge", "b5_nir"]


def indices(B, G, R, RE, NIR):
    """매칭표와 동일 정의(행 역산 검증). 순서 = ndci,ndwi,ndvi,ndre,gndvi,re_r,r_g,nir_r."""
    e = 1e-9
    return [(RE - R) / (RE + R + e), (G - NIR) / (G + NIR + e), (NIR - R) / (NIR + R + e),
            (NIR - RE) / (NIR + RE + e), (NIR - G) / (NIR + G + e),
            RE / (R + e), R / (G + e), NIR / (R + e)]


def st(x):
    lo, hi = np.nanpercentile(x, 2), np.nanpercentile(x, 98)
    return np.clip((x - lo) / (hi - lo + 1e-9), 0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date"); ap.add_argument("cid")
    a = ap.parse_args()
    model = joblib.load(MODEL)
    ref = pd.read_csv(CSV)
    # AI Hub 물픽셀 밴드 median/std (정렬 목표)
    aim = {b: (ref[b].median(), ref[b].std()) for b in BANDS}

    dd = os.path.join(DATA_ROOT, a.date)
    B, G, R, RE, NIR = [load_rad(dd, a.cid, b) for b in ORDER]
    ndwi = (G - NIR) / (G + NIR + 1e-9)
    ndvi = (NIR - R) / (NIR + R + 1e-9)
    water = (ndwi > 0) & (ndvi < 0.3)
    if water.sum() < 500:
        sys.exit(f"[에러] 물영역 너무 작음({water.sum()}px)")

    # ② 도메인 정렬: 각 밴드 물픽셀을 AI Hub 분포로 (median/std 매핑)
    raw = {"b1_blue": B, "b2_green": G, "b3_red": R, "b4_rededge": RE, "b5_nir": NIR}
    aligned = {}
    for b in BANDS:
        w = raw[b][water]
        mu, sd = np.median(w), w.std() + 1e-9
        aim_mu, aim_sd = aim[b]
        aligned[b] = (raw[b] - mu) / sd * aim_sd + aim_mu    # → AI Hub 반사율 도메인
    Ba, Ga, Ra, REa, NIRa = (aligned["b1_blue"], aligned["b2_green"], aligned["b3_red"],
                             aligned["b4_rededge"], aligned["b5_nir"])

    # ③ 13 피처 → 모델 → Chl-a
    idx = indices(Ba, Ga, Ra, REa, NIRa)
    feats = np.stack([Ba, Ga, Ra, REa, NIRa] + idx, -1)        # (H,W,13)
    H, W = water.shape
    chla = np.full((H, W), np.nan, np.float32)
    wf = feats[water]
    pred = np.expm1(model.predict(wf))
    chla[water] = np.clip(pred, 0, None)
    # 경미한 공간 스무딩(픽셀 잡음 완화 — 물영역만, 5x5 중앙값). 육지는 NaN 유지.
    filled = np.where(water, chla, np.nanmedian(chla[water]))
    sm = ndimage.median_filter(filled, size=5)
    chla = np.where(water, sm, np.nan)

    # ④ 렌더
    os.makedirs(OUT, exist_ok=True)
    rgb = np.dstack([st(R), st(G), st(B)])
    vmax = float(np.nanpercentile(chla, 98))
    fig, ax = plt.subplots(1, 2, figsize=(16, 6.5))
    ax[0].imshow(rgb); ax[0].set_title(f"{a.date}_{a.cid} 원본 RGB", fontsize=13); ax[0].axis("off")
    im = ax[1].imshow(chla, cmap="turbo", vmin=0, vmax=vmax)
    ax[1].imshow(rgb, alpha=np.where(np.isnan(chla), 0.55, 0.0))  # 육지 살짝 비침
    ax[1].set_title(f"Chl-a 분포 (㎍/L, 상대패턴·절대값 근사)", fontsize=13); ax[1].axis("off")
    cb = plt.colorbar(im, ax=ax[1], fraction=0.046, pad=0.04); cb.set_label("Chl-a (㎍/L)")
    med = float(np.nanmedian(chla))
    plt.suptitle(f"녹조(Chl-a) 분포도 · 물영역 {100*water.mean():.0f}% · 중앙 {med:.1f} ㎍/L · "
                 f"범위 0~{vmax:.1f}", fontsize=12)
    plt.tight_layout()
    fp = os.path.join(OUT, f"chla분포_{a.date}_{a.cid}.png")
    plt.savefig(fp, dpi=110, bbox_inches="tight"); plt.close()
    print(f"[Chl-a] {a.date}_{a.cid}: 물 {100*water.mean():.0f}% · Chl-a 중앙 {med:.2f} "
          f"p95 {np.nanpercentile(chla,95):.2f} ㎍/L (실측 chla 범위 0.6~28 대조)")
    print(f"  저장: {fp}")


if __name__ == "__main__":
    main()
