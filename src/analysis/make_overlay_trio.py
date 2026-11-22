# -*- coding: utf-8 -*-
"""위성 배경 위에 우리 산출물을 얹은 대조 3종을 굽는다.

    uv run python src/analysis/make_overlay_trio.py --date 20230914

만드는 것 (전부 같은 화각 · 같은 크기라 그대로 겹쳐 비교된다)

    자료/발표그림/위성오버레이/<날짜>_1_위성만.png       위성 영상만
    자료/발표그림/위성오버레이/<날짜>_2_우리정사영상.png  위성 + 우리 정사영상(자연색)
    자료/발표그림/위성오버레이/<날짜>_3_클로로필.png      위성 + 우리 Chl-a 히트맵

왜 이렇게 만드나
----------------
위성 배경은 이미 `baseline24/<날짜>/vsat.jpg` 로 **기관 All.tif 격자(EPSG:4326)** 에
정합돼 구워져 있다. 우리 산출물은 `algae/<날짜>/` 에 **EPSG:32652 · 1 m 격자**로 있다.
그래서 타일을 다시 받지 않고, 우리 것을 그 4326 격자로 재투영해 얹는다.

그림 안에는 데이터만 넣는다 — 제목·설명·화살표는 슬라이드가 맡는다.
"""

import argparse
import os
import sys

import numpy as np
import rasterio
from PIL import Image
from rasterio.warp import Resampling, reproject

Image.MAX_IMAGE_PIXELS = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _paths import DERIVED, RAW, ROOT  # noqa: E402

OUT_DIR = os.path.join(ROOT, "자료", "발표그림", "위성오버레이")

# 클로로필 램프 — 낮음(짙은 청록) → 중간(노랑) → 높음(적색)
RAMP = np.array([
    (  8,  48,  70),
    ( 14, 104, 120),
    ( 60, 168, 128),
    (168, 208,  84),
    (247, 208,  62),
    (240, 138,  44),
    (208,  46,  38),
], dtype=np.float32)


def ramp_lut(n=256):
    """RAMP 를 n 단계로 선형 보간한 LUT (n, 3) uint8."""
    xs = np.linspace(0, len(RAMP) - 1, n)
    lo = np.floor(xs).astype(int)
    hi = np.clip(lo + 1, 0, len(RAMP) - 1)
    t = (xs - lo)[:, None]
    return (RAMP[lo] * (1 - t) + RAMP[hi] * t).astype(np.uint8)


def to_grid(path, bands, dst_shape, dst_transform, dst_crs, resampling):
    """path 의 지정 밴드를 목표 격자로 재투영한다."""
    with rasterio.open(path) as src:
        out = np.zeros((len(bands),) + dst_shape, dtype=np.float32)
        for i, b in enumerate(bands):
            reproject(
                source=rasterio.band(src, b),
                destination=out[i],
                src_transform=src.transform, src_crs=src.crs,
                dst_transform=dst_transform, dst_crs=dst_crs,
                resampling=resampling,
                src_nodata=np.nan, dst_nodata=np.nan,
            )
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="20230914")
    ap.add_argument("--width", type=int, default=2600, help="출력 가로 픽셀")
    ap.add_argument("--alpha", type=float, default=0.85, help="히트맵 불투명도")
    a = ap.parse_args()

    algae = os.path.join(DERIVED, "algae", a.date)
    vsat_p = os.path.join(DERIVED, "baseline24", a.date, "vsat.jpg")
    alltif = os.path.join(RAW, a.date, "Analysis", "All.tif")
    for p in (algae, vsat_p, alltif):
        if not os.path.exists(p):
            sys.exit(f"없음: {p}")

    # ── 목표 격자 = All.tif(EPSG:4326) 를 --width 로 축소한 것 ──
    with rasterio.open(alltif) as ref:
        scale = a.width / ref.width
        H = int(round(ref.height * scale))
        dst_shape = (H, a.width)
        dst_transform = ref.transform * ref.transform.scale(
            ref.width / a.width, ref.height / H)
        dst_crs = ref.crs

    # ── ① 위성만 ──
    sat = Image.open(vsat_p).convert("RGB").resize((a.width, H), Image.LANCZOS)
    base = np.asarray(sat, dtype=np.float32)

    os.makedirs(OUT_DIR, exist_ok=True)
    p1 = os.path.join(OUT_DIR, f"{a.date}_1_위성만.png")
    sat.save(p1)
    print(f"① {p1}  {a.width}x{H}")

    # ── 판정 래스터 — b2 chla_kwater(µg/L) · b8 water · b9 alpha ──
    sc = to_grid(os.path.join(algae, "score.tif"), [2, 8, 9],
                 dst_shape, dst_transform, dst_crs, Resampling.bilinear)
    water_hint = np.nan_to_num(sc[1], nan=0.0) > 0.5

    # ── ② 위성 + 우리 정사영상(자연색) ──
    rgb = to_grid(os.path.join(algae, "map_rgb.tif"), [1, 2, 3, 4],
                  dst_shape, dst_transform, dst_crs, Resampling.bilinear)
    cov = np.nan_to_num(rgb[3], nan=0.0)                      # alpha
    px = np.nan_to_num(rgb[:3], nan=0.0)
    ok = cov > 0.05
    if ok.sum() == 0:
        sys.exit("우리 정사영상이 위성 격자와 겹치지 않는다")
    # ── 표시용 색 보정 (분석값은 건드리지 않는다 · 이 그림 안에서만) ──
    # 우리 반사율은 절대 스케일이 실제의 1/50~1/100 이고 밴드 이득도 균일하지 않아
    # (장비별 보정계수 미확정의 잔여 영향) 그대로 그리면 화면이 통째로 초록으로 뜬다.
    # 그렇다고 gray-world 를 걸면 화면의 대부분인 식생 때문에 반대로 자홍색이 된다.
    #
    # 그래서 **겹치는 자리의 위성 영상 색통계에 맞춘다** — 밴드별 평균·표준편차를
    # 위성 쪽에 정합시키는 선형 사상. 배경과 이어 붙었을 때 색이 튀지 않고,
    # 밴드 사이 상대 관계(물의 초록 초과분)는 그대로 남는다.
    land = ok & ~water_hint
    ref = land if land.sum() > 5000 else ok       # 색 기준은 육지에서 잡는다
    disp = np.zeros_like(px)
    for i in range(3):
        sm, ss = base[..., i][ref].mean(), base[..., i][ref].std()
        om, os_ = px[i][ref].mean(), px[i][ref].std()
        disp[i] = (px[i] - om) / max(os_, 1e-12) * ss + sm
    over = np.clip(np.moveaxis(disp, 0, -1), 0, 255)
    w = np.clip(cov, 0, 1)[..., None]
    img2 = base * (1 - w) + over * w
    p2 = os.path.join(OUT_DIR, f"{a.date}_2_우리정사영상.png")
    Image.fromarray(img2.astype(np.uint8)).save(p2)
    print(f"② {p2}  겹친 면적 {ok.mean()*100:.1f}%")

    # ── ③ 위성 + 우리 Chl-a 히트맵 ──
    chla = np.nan_to_num(sc[0], nan=0.0)
    valid = (np.nan_to_num(sc[2], nan=0.0) > 0.05) & water_hint
    if valid.sum() == 0:
        sys.exit("물 화소가 없다")

    v = chla[valid]
    lo, hi = np.percentile(v, 2), np.percentile(v, 98)
    print(f"   Chl-a 물화소 {valid.sum():,} · p2 {lo:.2f} · 중앙 {np.median(v):.2f} · p98 {hi:.2f} µg/L")
    t = np.clip((chla - lo) / max(hi - lo, 1e-9), 0, 1)
    lut = ramp_lut()
    heat = lut[(t * 255).astype(np.uint8)].astype(np.float32)

    w3 = (valid[..., None] * a.alpha)
    img3 = base * (1 - w3) + heat * w3
    p3 = os.path.join(OUT_DIR, f"{a.date}_3_클로로필.png")
    Image.fromarray(img3.astype(np.uint8)).save(p3)
    print(f"③ {p3}")


if __name__ == "__main__":
    main()
