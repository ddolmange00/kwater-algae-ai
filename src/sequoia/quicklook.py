# -*- coding: utf-8 -*-
"""서비스 산출물(out/<date>) 한 장 요약 그림: RGB · 규칙식 NDCI · AI 확률 · AI 녹조."""
import os, sys
import numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
import rasterio
plt.rcParams["font.family"] = "Malgun Gothic"; plt.rcParams["axes.unicode_minus"] = False

def main(day, png, title=""):
    with rasterio.open(os.path.join(day, "map_rgb_view.tif")) as s:
        rgb = np.moveaxis(s.read([1, 2, 3]).astype(float), 0, -1)
    with rasterio.open(os.path.join(day, "score.tif")) as s:
        nd, water = s.read(1), s.read(4)
    with rasterio.open(os.path.join(day, "ai_prob.tif")) as s:
        names = list(s.descriptions); a = s.read()
    prob = a[names.index("ai_prob")]
    wet = a[names.index("ai_wet")] if "ai_wet" in names else None
    w = (wet > 0.5) if wet is not None else (water > 0.5)
    fig, ax = plt.subplots(2, 2, figsize=(15, 9.5))
    v = np.isfinite(rgb).all(-1) & (rgb.sum(-1) > 0)
    lo, hi = np.nanpercentile(rgb[v], [2, 98])
    ax[0, 0].imshow(np.clip((rgb - lo) / (hi - lo), 0, 1)); ax[0, 0].set_title("보기용 RGB (Blue = 4밴드 예측값)")
    ww = (water > 0.5) & np.isfinite(nd)
    im = ax[0, 1].imshow(np.where(ww, nd, np.nan), cmap="RdYlGn_r", vmin=-0.15, vmax=0.3)
    plt.colorbar(im, ax=ax[0, 1], fraction=0.03); ax[0, 1].set_title("규칙식 NDCI (NDWI 물)")
    im = ax[1, 0].imshow(np.where(w & np.isfinite(prob), prob, np.nan), cmap="magma", vmin=0, vmax=1)
    plt.colorbar(im, ax=ax[1, 0], fraction=0.03); ax[1, 0].set_title("AI 녹조 확률 (모델 수면)")
    m = np.full(prob.shape, np.nan); m[w & np.isfinite(prob)] = 0; m[w & (prob > 0.9)] = 1
    ax[1, 1].imshow(m, cmap="RdYlGn_r", vmin=0, vmax=1); ax[1, 1].set_title("AI 녹조 판정 (확률 > 0.90)")
    for x in ax.ravel(): x.axis("off")
    fig.suptitle(title); plt.tight_layout(); plt.savefig(png, dpi=85)
    print("저장", png)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
