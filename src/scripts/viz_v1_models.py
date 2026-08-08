# -*- coding: utf-8 -*-
"""1차 학습모델 예측 시각화 — 눈으로 확인해야 보이는 문제를 잡기 위한 패널.

    python src/scripts/viz_v1_models.py 20220831 20230919 --n 4

캡처마다 5분할 패널을 만든다.
    RGB · NDCI · 규칙(NDCI>0.10) · UNet · AttUNet
"""

import argparse
import glob
import os
import sys
import warnings

import numpy as np

warnings.filterwarnings("ignore")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJ, "src"))
sys.path.insert(0, os.path.join(PROJ, "apps", "algae_labeler", "tools"))

from models import load_model            # noqa: E402
import algae_rule                        # noqa: E402

# 한글 깨짐 방지 — 윈도우 기본 폰트
for cand in ("Malgun Gothic", "NanumGothic", "Gulim"):
    if any(cand in f.name for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams["font.family"] = cand
        break
matplotlib.rcParams["axes.unicode_minus"] = False

INTERIM = os.path.join(PROJ, "data", "02_interim")
OUT = os.path.join(PROJ, "data", "05_models", "1차_학습결과", "평가", "그림")


def stretch(a, lo=1, hi=99):
    """퍼센타일 스트레치 — 물이 어두워 그냥 그리면 새까맣게 나온다."""
    v = a[np.isfinite(a)]
    if v.size == 0:
        return np.zeros_like(a)
    p, q = np.percentile(v, [lo, hi])
    return np.clip((a - p) / (q - p + 1e-9), 0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="+")
    ap.add_argument("--n", type=int, default=4, help="촬영일당 패널 수")
    a = ap.parse_args()

    models = {n: load_model(n, "best") for n in ("unet", "attunet")}
    os.makedirs(OUT, exist_ok=True)

    for date in a.dates:
        fs = sorted(glob.glob(os.path.join(INTERIM, date, "*_x.npy")))
        # 물이 많은 캡처를 녹조 많은 순으로 골라 대표성 확보
        cand = []
        for f in fs:
            d = np.load(f.replace("_x.npy", "_draft.npy"))
            reg = np.isfinite(d)
            if reg.mean() > 0.4:
                cand.append((float(np.nanmean(d > 0.1)), f, reg, d))
        cand.sort(reverse=True, key=lambda t: t[0])
        picks = cand[: a.n]

        for k, (_, f, reg, draft) in enumerate(picks, 1):
            x = np.load(f).astype(np.float32)
            ndci = np.nan_to_num(draft, nan=-1.0)
            rule = algae_rule.algae_mask(ndci, reg, 0.10)

            preds = {}
            for n, lm in models.items():
                xn = lm.normalize(x)
                h, w = xn.shape[1:]
                ph, pw = (-h) % 16, (-w) % 16
                xp = np.pad(xn, ((0, 0), (0, ph), (0, pw)), mode="reflect")
                preds[n] = lm.predict_prob(xp)[:h, :w]

            rgb = np.dstack([stretch(x[2]), stretch(x[1]), stretch(x[0])])   # R,G,B
            fig, ax = plt.subplots(1, 5, figsize=(23, 5.2))
            ax[0].imshow(rgb); ax[0].set_title("RGB (자연색)")
            im = ax[1].imshow(np.where(reg, ndci, np.nan), cmap="RdYlGn", vmin=-0.1, vmax=0.3)
            ax[1].set_title("NDCI (물만)")
            plt.colorbar(im, ax=ax[1], fraction=0.046)
            ax[2].imshow(rgb); ax[2].imshow(np.ma.masked_where(~rule, rule),
                                            cmap="autumn", alpha=0.6)
            ax[2].set_title(f"규칙 NDCI>0.10  ({rule.mean():.1%})")
            for i, n in enumerate(("unet", "attunet")):
                m = (preds[n] > models[n].tau) & reg
                ax[3 + i].imshow(rgb)
                ax[3 + i].imshow(np.ma.masked_where(~m, m), cmap="winter", alpha=0.6)
                ax[3 + i].set_title(f"{n}  τ={models[n].tau}  ({m.mean():.1%})")
            for b in ax:
                b.axis("off")
            cap = os.path.basename(f)[:-6]
            fig.suptitle(f"{date} · {cap} · 물 {reg.mean():.0%}", fontsize=13)
            fig.tight_layout()
            p = os.path.join(OUT, f"{date}_{cap}.png")
            fig.savefig(p, dpi=90, bbox_inches="tight")
            plt.close(fig)
            print("저장:", p)

    # 확률 히스토그램 — 포화 여부를 한눈에
    fig, ax = plt.subplots(1, 2, figsize=(12, 4))
    for i, n in enumerate(("unet", "attunet")):
        f = picks[0][1]
        lm = models[n]
        xn = lm.normalize(np.load(f).astype(np.float32))
        h, w = xn.shape[1:]
        xp = np.pad(xn, ((0, 0), (0, (-h) % 16), (0, (-w) % 16)), mode="reflect")
        p = lm.predict_prob(xp)[:h, :w].ravel()
        ax[i].hist(p, bins=50, log=True, color="steelblue")
        ax[i].set_title(f"{n} 예측 확률 분포 (log scale)")
        ax[i].set_xlabel("녹조 확률")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "확률분포.png"), dpi=100)
    print("저장:", os.path.join(OUT, "확률분포.png"))


if __name__ == "__main__":
    main()
