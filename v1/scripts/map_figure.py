# -*- coding: utf-8 -*-
"""매핑 결과 표출용 합성 그림: 자연색 RGB | 녹조지수 분포 + 히스토그램.

map_scene.py 산출(GeoTIFF)과 원본 All.tif로 전문가용 2패널 그림을 만든다.
사용: python v1/scripts/map_figure.py --date 20230814 --model unet64
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.mapping import read_multiband_geotiff

ROOT = r"D:\수자원공사_프로젝트"
VMIN, VMAX = -0.2, 0.3


def find_alltif(date):
    for yr in ("2023", "2022"):
        p = os.path.join(ROOT, f"(대청회남) {yr}년 다중분광영상", date, "Analysis", "All.tif")
        if os.path.exists(p):
            return p
    raise FileNotFoundError(date)


def stretch(b, lo=2, hi=98):
    a, z = np.nanpercentile(b, [lo, hi])
    return np.clip((b - a) / max(z - a, 1e-6), 0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="20230814")
    ap.add_argument("--model", default="unet64")
    ap.add_argument("--ds", type=int, default=4, help="표출 다운샘플 배수")
    a = ap.parse_args()

    import tifffile
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    fp = r"C:\Windows\Fonts\malgun.ttf"
    if os.path.exists(fp):
        fm.fontManager.addfont(fp); plt.rcParams["font.family"] = fm.FontProperties(fname=fp).get_name()
    plt.rcParams["axes.unicode_minus"] = False

    out = os.path.join(ROOT, "maps", f"{a.date}_{a.model}")
    gtif = os.path.join(out, f"greenalgae_{a.date}_{a.model}.tif")
    idx = tifffile.imread(gtif).astype(np.float32)
    idx = np.where(idx <= -9990, np.nan, idx)[::a.ds, ::a.ds]

    bands, valid, geo = read_multiband_geotiff(find_alltif(a.date))
    bands = bands[:, ::a.ds, ::a.ds]; valid = valid[::a.ds, ::a.ds]
    rgb = np.dstack([stretch(np.where(valid, bands[2], np.nan)),
                     stretch(np.where(valid, bands[1], np.nan)),
                     stretch(np.where(valid, bands[0], np.nan))])
    rgb = np.nan_to_num(rgb, nan=1.0)   # 배경 흰색

    fig = plt.figure(figsize=(17, 9), dpi=130)
    gs = fig.add_gridspec(1, 3, width_ratios=[1, 1, 0.5], wspace=0.08)
    ax0 = fig.add_subplot(gs[0]); ax0.imshow(rgb); ax0.set_title("자연색 RGB", fontsize=14, fontweight="bold"); ax0.axis("off")
    ax1 = fig.add_subplot(gs[1])
    im = ax1.imshow(np.ma.masked_invalid(idx), cmap="turbo", vmin=VMIN, vmax=VMAX)
    ax1.set_title("녹조지수 분포 (U-Net)", fontsize=14, fontweight="bold"); ax1.axis("off")
    cb = fig.colorbar(im, ax=ax1, fraction=0.04, pad=0.02); cb.set_label("녹조지수 (NDCI)", fontsize=10)

    ax2 = fig.add_subplot(gs[2])
    wv = idx[np.isfinite(idx)]
    ax2.hist(wv, bins=60, range=(VMIN, VMAX), color="#1F7A4D", alpha=0.85)
    ax2.axvline(np.median(wv), color="#C0392B", lw=1.5, label=f"중앙 {np.median(wv):.3f}")
    ax2.axvline(np.percentile(wv, 90), color="#E67E22", lw=1.2, ls="--", label=f"P90 {np.percentile(wv,90):.3f}")
    ax2.set_title("녹조지수 분포(물)", fontsize=13, fontweight="bold")
    ax2.set_xlabel("NDCI"); ax2.legend(fontsize=9, frameon=False)
    ax2.spines[["top", "right"]].set_visible(False)

    fig.suptitle(f"대청호 회남 녹조 매핑 · {a.date} · {a.model}", fontsize=16, fontweight="bold", y=0.98)
    p = os.path.join(out, f"composite_{a.date}_{a.model}.png")
    fig.savefig(p, bbox_inches="tight", facecolor="white"); plt.close(fig)
    print("saved", p)


if __name__ == "__main__":
    main()
