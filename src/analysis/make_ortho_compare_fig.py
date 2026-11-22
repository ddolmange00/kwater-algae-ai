# -*- coding: utf-8 -*-
"""우리 정사영상 ↔ ODM 정사영상 — 같은 자리 확대 대조 그림.

    uv run python src/analysis/make_ortho_compare_fig.py --date 20221021

    → 자료/발표그림/기획/22_우리_vs_ODM_확대.png

왜 다시 그리나
--------------
기존 `캡처/검증_정사영상_우리_vs_ODM.png` 는 화면을 얇은 띠(1105x175)로 잘못 잘라
발표장에서 아무것도 안 보였다. 두 래스터에서 **같은 지리 창**을 직접 잘라 다시 굽는다.

공정성
------
- 두 산출물 모두 **원본 해상도가 0.25 m 급인 촬영일**만 쓴다 (우리 0.250 · ODM 0.244).
- 같은 UTM 창을 같은 출력 픽셀 격자로 재표본해 **같은 크기·같은 위치**로 놓는다.
- 색은 패널별로 같은 방식(세 밴드 공통 1~99 분위 + 감마)으로 편다.
  두 산출물은 스케일이 달라 절대값 비교가 목적이 아니고, 여기서 보는 것은 **기하**다.

그림 안에는 데이터와 데이터 이름만 넣는다 — 해석은 슬라이드가 맡는다.
"""

import argparse
import os
import sys

import numpy as np
import rasterio
from PIL import Image, ImageDraw, ImageFont
from rasterio.warp import Resampling, reproject

Image.MAX_IMAGE_PIXELS = None
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _paths import DERIVED, ROOT  # noqa: E402

OUT = os.path.join(ROOT, "자료", "발표그림", "기획")
PANEL = 1150          # 패널 한 변 픽셀
PAD, TOP, GAP = 18, 58, 34


def font(size):
    for p in (r"C:\Windows\Fonts\malgunbd.ttf", r"C:\Windows\Fonts\malgun.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def crop(path, rgb_idx, alpha_idx, win, size):
    """win = (x0, y0, x1, y1) UTM 창을 size x size 격자로 잘라 온다."""
    dst_t = rasterio.transform.from_bounds(*win, size, size)
    with rasterio.open(path) as src:
        out = np.zeros((len(rgb_idx) + (1 if alpha_idx else 0), size, size), np.float32)
        for i, b in enumerate(list(rgb_idx) + ([alpha_idx] if alpha_idx else [])):
            reproject(rasterio.band(src, b), out[i],
                      src_transform=src.transform, src_crs=src.crs,
                      dst_transform=dst_t, dst_crs=src.crs,
                      resampling=Resampling.bilinear,
                      src_nodata=np.nan, dst_nodata=np.nan)
    return out


def stretch(px, valid):
    v = px[:, valid].ravel()
    v = v[np.isfinite(v)]
    if v.size == 0:
        return np.zeros(px.shape[1:] + (3,), np.uint8)
    lo, hi = np.percentile(v, 1), np.percentile(v, 99)
    d = np.clip((np.nan_to_num(px) - lo) / max(hi - lo, 1e-9), 0, 1) ** 0.85 * 255
    img = np.moveaxis(d, 0, -1).astype(np.uint8)
    img[~valid] = 245                       # 자료 없는 곳은 밝은 회색
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="20221021")
    ap.add_argument("--span", type=float, default=400.0, help="창 한 변 (m)")
    ap.add_argument("--cx", type=float, default=None)
    ap.add_argument("--cy", type=float, default=None)
    a = ap.parse_args()

    ours = os.path.join(DERIVED, "ortho", f"{a.date}_ortho.tif")
    odm = os.path.join(DERIVED, "ortho_odm", f"{a.date}_odm.tif")
    for p in (ours, odm):
        if not os.path.exists(p):
            sys.exit(f"없음: {p}")

    with rasterio.open(ours) as d:
        b = d.bounds
        res_ours = d.res[0]
    with rasterio.open(odm) as d:
        res_odm = d.res[0]

    cx = a.cx if a.cx is not None else (b.left + b.right) / 2
    cy = a.cy if a.cy is not None else (b.bottom + b.top) / 2
    h = a.span / 2
    win = (cx - h, cy - h, cx + h, cy + h)
    print(f"창 {win} · {a.span:.0f} m · 우리 {res_ours:.3f} m/px · ODM {res_odm:.3f} m/px")

    # 우리: (Blue, Green, Red, RedEdge, NIR, count, alpha) → RGB = 3,2,1 · alpha = 7
    o = crop(ours, (3, 2, 1), 7, win, PANEL)
    ok_o = np.nan_to_num(o[3]) > 0.05

    # ODM: (Red, Green, Blue, NIR, Rededge, alpha) → RGB = 1,2,3 · alpha = 6
    m = crop(odm, (1, 2, 3), 6, win, PANEL)
    ok_m = np.nan_to_num(m[3]) > 0.05
    img_m = stretch(m[:3], ok_m)

    # ── 색 맞추기 (표시용) ──
    # 우리 반사율은 밴드 이득이 균일하지 않아 그대로 그리면 화면이 통째로 초록으로 뜬다.
    # 이 그림에서 볼 것은 **기하(위치·형태)** 이므로, 겹치는 자리의 ODM 색통계에
    # 밴드별 평균·표준편차를 맞춰 색 차이가 기하 비교를 가리지 않게 한다.
    # (분광값 자체의 우열은 이 그림이 아니라 슬라이드의 표가 말한다)
    both = ok_o & ok_m
    if both.sum() > 5000:
        adj = np.zeros_like(o[:3])
        for i in range(3):
            om, os_ = o[i][both].mean(), o[i][both].std()
            mm, ms = m[i][both].mean(), m[i][both].std()
            adj[i] = (o[i] - om) / max(os_, 1e-12) * ms + mm
        img_o = stretch(adj, ok_o)
        print(f"색 정합 — 겹치는 유효화소 {both.sum():,}개 기준")
    else:
        img_o = stretch(o[:3], ok_o)

    Wt = PAD * 2 + PANEL * 2 + GAP
    Ht = TOP + PANEL + PAD + 30
    canvas = Image.new("RGB", (Wt, Ht), "white")
    canvas.paste(Image.fromarray(img_o), (PAD, TOP))
    canvas.paste(Image.fromarray(img_m), (PAD + PANEL + GAP, TOP))

    dr = ImageDraw.Draw(canvas)
    f1, f2 = font(34), font(26)
    dr.text((PAD, 14), f"우리 정사영상 · {res_ours:.2f} m/px", font=f1, fill=(17, 17, 17))
    dr.text((PAD + PANEL + GAP, 14), f"ODM 정사영상 · {res_odm:.2f} m/px", font=f1, fill=(17, 17, 17))

    # 축척 막대 — 100 m
    bar = int(100 / a.span * PANEL)
    for x0 in (PAD, PAD + PANEL + GAP):
        y = TOP + PANEL - 34
        dr.rectangle([x0 + 22, y, x0 + 22 + bar, y + 9], fill=(17, 17, 17))
        dr.text((x0 + 22, y - 32), "100 m", font=f2, fill=(17, 17, 17))

    dr.text((PAD, TOP + PANEL + 12),
            f"{a.date} · 동일 UTM 창 {a.span:.0f} x {a.span:.0f} m · EPSG:32652",
            font=f2, fill=(120, 120, 120))

    os.makedirs(OUT, exist_ok=True)
    p = os.path.join(OUT, "22_우리_vs_ODM_확대.png")
    canvas.save(p)
    print(f"저장 {p}  {canvas.size}  비율 {canvas.size[0]/canvas.size[1]:.2f}")


if __name__ == "__main__":
    main()
