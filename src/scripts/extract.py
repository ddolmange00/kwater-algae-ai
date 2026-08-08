#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""새(라벨 없는) 드론 사진 한 장 → 녹조 추출 원샷.  개발: 팀원 (K-water 드론 녹조탐지 AI)

라벨 없이 프레임만 넣으면 한 번에:
  ① 녹조 영역(픽셀 마스크)  — 규칙(물 NDWI>0 & 식생아님 NDVI<0.3 & NDCI>0)
  ② Chl-a 분포(㎍/L)         — 학습 모델(train_chla) + AI Hub 도메인 정렬
  → RGB | 녹조 | Chl-a 3분할 PNG 로 저장.

사용:
  export ALGAE_FRAMES=/새사진_경로          # 없으면 로컬 기본
  python scripts/extract.py 20220819 0104   # 날짜 캡처번호
"""
import os, sys, argparse, warnings
import numpy as np
import pandas as pd
import joblib
from scipy import ndimage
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from green_algae_from_frames import load_rad, DATA_ROOT, ORDER

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트
MODEL = os.path.join(PROJ, "data", "03_derived", "chla_model", "chla_model.pkl")
CSV = os.path.join(PROJ, "data", "03_derived", "매칭표_2022.csv")
OUT = os.path.join(PROJ, "data", "03_derived", "녹조추출")
BANDS = ["b1_blue", "b2_green", "b3_red", "b4_rededge", "b5_nir"]
NDVI_VEG = 0.3


def st(x):
    lo, hi = np.nanpercentile(x, 2), np.nanpercentile(x, 98)
    return np.clip((x - lo) / (hi - lo + 1e-9), 0, 1)


def indices(B, G, R, RE, NIR):
    e = 1e-9
    return [(RE - R) / (RE + R + e), (G - NIR) / (G + NIR + e), (NIR - R) / (NIR + R + e),
            (NIR - RE) / (NIR + RE + e), (NIR - G) / (NIR + G + e),
            RE / (R + e), R / (G + e), NIR / (R + e)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date"); ap.add_argument("cid")
    a = ap.parse_args()
    dd = os.path.join(DATA_ROOT, a.date)
    B, G, R, RE, NIR = [load_rad(dd, a.cid, b) for b in ORDER]

    # 공통 물영역 + 녹조 마스크(규칙)
    ndwi = (G - NIR) / (G + NIR + 1e-9)
    ndvi = (NIR - R) / (NIR + R + 1e-9)
    ndci = (RE - R) / (RE + R + 1e-9)
    water = (ndwi > 0) & (ndvi < NDVI_VEG)
    algae = water & (ndci > 0)
    if water.sum() < 500:
        sys.exit(f"[에러] 물영역 너무 작음({int(water.sum())}px) — 물이 많은 캡처로 시도")

    # Chl-a (모델 + AI Hub 도메인 정렬)
    chla = np.full(water.shape, np.nan, np.float32)
    if os.path.exists(MODEL) and os.path.exists(CSV):
        model = joblib.load(MODEL)
        ref = pd.read_csv(CSV)
        raw = {"b1_blue": B, "b2_green": G, "b3_red": R, "b4_rededge": RE, "b5_nir": NIR}
        al = {}
        for b in BANDS:
            w = raw[b][water]; mu, sd = np.median(w), w.std() + 1e-9
            al[b] = (raw[b] - mu) / sd * ref[b].std() + ref[b].median()
        Ba, Ga, Ra, REa, NIRa = (al["b1_blue"], al["b2_green"], al["b3_red"], al["b4_rededge"], al["b5_nir"])
        feats = np.stack([Ba, Ga, Ra, REa, NIRa] + indices(Ba, Ga, Ra, REa, NIRa), -1)
        pred = np.clip(np.expm1(model.predict(feats[water])), 0, None)
        chla[water] = pred
        filled = np.where(water, chla, np.nanmedian(chla[water]))
        chla = np.where(water, ndimage.median_filter(filled, 5), np.nan)
        chla_note = f"중앙 {np.nanmedian(chla):.1f} ㎍/L"
    else:
        chla_note = "모델 없음 → train_chla.py 먼저 실행"

    # 렌더 3분할
    os.makedirs(OUT, exist_ok=True)
    rgb = np.dstack([st(R), st(G), st(B)])
    ov = rgb.copy(); ov[algae] = [1, 0, 0]
    fig, ax = plt.subplots(1, 3, figsize=(21, 6.5))
    ax[0].imshow(rgb); ax[0].set_title(f"{a.date}_{a.cid} 원본 RGB", fontsize=13); ax[0].axis("off")
    ax[1].imshow(ov); ax[1].set_title(f"녹조 영역(빨강) · 물 {100*water.mean():.0f}% · 녹조 {100*algae.sum()/max(water.sum(),1):.0f}%(물대비)", fontsize=12); ax[1].axis("off")
    if np.isfinite(chla).any():
        vmax = float(np.nanpercentile(chla, 98))
        im = ax[2].imshow(chla, cmap="turbo", vmin=0, vmax=vmax)
        plt.colorbar(im, ax=ax[2], fraction=0.046, pad=0.04).set_label("Chl-a (㎍/L)")
    ax[2].set_title(f"Chl-a 분포 · {chla_note}", fontsize=13); ax[2].axis("off")
    plt.suptitle("드론 사진 → 녹조 추출  |  개발: 팀원", fontsize=13)
    plt.tight_layout()
    fp = os.path.join(OUT, f"녹조추출_{a.date}_{a.cid}.png")
    plt.savefig(fp, dpi=110, bbox_inches="tight"); plt.close()
    print(f"[녹조추출] {a.date}_{a.cid}: 물 {100*water.mean():.0f}% · {chla_note}")
    print(f"  저장: {fp}")


if __name__ == "__main__":
    main()
