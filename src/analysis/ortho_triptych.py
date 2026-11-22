# -*- coding: utf-8 -*-
"""촬영일별 정사영상 3방식 나란히 — NDCI 규칙식 · Chl-a(K-water 납품 분포도) · AI(unet-s42).

    python src/analysis/ortho_triptych.py                # 굽기가 끝난 촬영일 전부
    python src/analysis/ortho_triptych.py 20230907 …     # 지정한 촬영일만
    python src/analysis/ortho_triptych.py --maxdim 1200  # 패널 긴 변 화소 (기본 1800)
    python src/analysis/ortho_triptych.py --set two      # NDCI vs AI 두 패널만 → 정사영상_NDCI_vs_AI/

    실행 환경은 team-final 의 가상환경이다 (greenalgae 패키지가 거기서 검증됐다):
        .worktrees/team-final/.venv/Scripts/python.exe src/analysis/ortho_triptych.py
    굽기 폴더가 다른 곳에 있으면(예: 시연 초기화가 _시연백업/ 으로 옮긴 날) ALGAE_OUT 으로 가리킨다:
        ALGAE_OUT=.worktrees/team-final/_시연백업/20220831/greenalgae/out … ortho_triptych.py 20220831

입력
    <team>/greenalgae/out/<날짜>/  map_rgb_view.tif(원본 RGB) · score.tif(NDCI) · ai.tif(unet-s42)
                                   ← 녹조누리 v1 굽기. <team> = .worktrees/team-final (ALGAE_TEAM_ROOT 로 덮어씀)
    <raw>/<날짜>/Analysis/         greenalgae.tif(Chl-a mg/m³) · ndwi_b.tif(물마스크)
                                   ← K-water 납품 실물. <raw> = 녹조누리 활성 지역의 raw 폴더
출력
    data/03_derived/정사영상_3방식_비교/<날짜>.png   패널 3개 가로 배치 + 눈금   (--set three · 기본)
    data/03_derived/정사영상_NDCI_vs_AI/<날짜>.png   NDCI · AI 두 패널            (--set two)

왜 Chl-a 는 K-water 실물인가
    우리 굽기의 chla.tif(회남 13항 로그회귀)는 v1 반사율에서 물 화소가 전부 1e-6 µg/L 언저리로
    죽는다(24일 전부 실측 p99 ≤ 0.005 · 눈금 0~200). 그림으로 띄우면 "녹조 없음" 으로 읽히므로
    K-water 가 같은 촬영일에 납품한 Chl-a 분포도를 우리 격자에 워핑해 얹는다.

색·눈금은 녹조누리 서비스(`greenalgae/service/grade.py`)와 같다 — NDCI·AI 는 고정 구간
−0.15~0.35 · Chl-a 는 K-water colorbar 와 같은 0~60 mg/m³. 세 패널의 원본 RGB 배경과 범위는
같으므로 다른 것은 "같은 물에서 어디를 어떻게 칠하나" 뿐이다.
"""
from __future__ import annotations

import argparse
import io
import os
import sys

import numpy as np

from _paths import DERIVED, ROOT

TEAM_ROOT = os.environ.get("ALGAE_TEAM_ROOT", os.path.join(ROOT, ".worktrees", "team-final"))
if TEAM_ROOT not in sys.path:
    sys.path.insert(0, TEAM_ROOT)

from greenalgae import paths as gp                                # noqa: E402
from greenalgae.service import grade                              # noqa: E402
from greenalgae.service.index import raster as sraster            # noqa: E402

CHLA_RANGE = (0.0, 60.0)          # K-water Analysis/colorbar.png 의 눈금
CHLA_TICKS = (0, 10, 20, 30, 40, 50, 60)

# (제목, 판정 id, 눈금 id)  — 제목은 무엇을 그렸는지만 (해석·주장 없음)
P_NDCI = ("NDCI  (규칙식 NDWI+NDCI)", "ndci", "ndci")
P_CHLA = ("Chl-a mg/m³  (K-water 납품 분포도)", "chla_kwater", "chla_kwater")
P_AI = ("AI U-Net  unet-s42  (값 = NDCI)", "ai", "ai")

SETS = {
    "three": ((P_NDCI, P_CHLA, P_AI), os.path.join(DERIVED, "정사영상_3방식_비교")),
    "two": ((P_NDCI, P_AI), os.path.join(DERIVED, "정사영상_NDCI_vs_AI")),
}


# ── 읽기 ────────────────────────────────────────────────────────────
def _decode(png):
    from PIL import Image
    return Image.open(io.BytesIO(png)).convert("RGBA")


def _fit(img, size):
    """겹칠 그림을 배경 크기에 맞춘다 (값 경계가 섞이면 안 되므로 nearest)."""
    from PIL import Image
    return img if img.size == size else img.resize(size, Image.NEAREST)


def _kwater_chla(date, bounds, shape):
    """K-water 납품 Chl-a 를 우리 4326 격자(bounds·shape) 위로. (값 float32, 물 bool)"""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject

    ana = os.path.join(gp.RAW_ROOT, date, "Analysis")
    g_p, w_p = os.path.join(ana, "greenalgae.tif"), os.path.join(ana, "ndwi_b.tif")
    for p in (g_p, w_p):
        if not os.path.exists(p):
            raise FileNotFoundError(p)
    w, s, e, n = bounds
    dst_t = from_bounds(w, s, e, n, shape[1], shape[0])
    val = np.full(shape, np.nan, np.float32)
    wet = np.zeros(shape, np.uint8)
    with rasterio.open(g_p) as src:
        reproject(source=rasterio.band(src, 1), destination=val,
                  dst_transform=dst_t, dst_crs="EPSG:4326",
                  src_nodata=None, dst_nodata=np.nan, resampling=Resampling.nearest)
    with rasterio.open(w_p) as src:
        # ndwi_b.tif 는 uint16 · 물 = 65535 (2026-09-07 실측)
        reproject(source=(src.read(1) == 65535).astype(np.uint8), destination=wet,
                  src_transform=src.transform, src_crs=src.crs,
                  dst_transform=dst_t, dst_crs="EPSG:4326", resampling=Resampling.nearest)
    return val, wet > 0


def _chla_overlay(val, wet):
    """서비스 grade_png 와 같은 규칙 — 연속 색 · 낮을수록 옅게 · 물 밖은 투명."""
    from PIL import Image
    m = wet & np.isfinite(val)
    lo, hi = CHLA_RANGE
    t = np.clip((np.where(m, val, 0.0) - lo) / (hi - lo), 0.0, 1.0)
    rgb = grade.ramp_rgb(t)
    al = np.where(m, grade.ALPHA_LO + (grade.ALPHA_HI - grade.ALPHA_LO) * t, 0.0)
    arr = np.dstack([(np.clip(rgb, 0, 1) * 255).astype(np.uint8), (al * 255).astype(np.uint8)])
    return Image.fromarray(arr, "RGBA")


def _layers(date, maxdim, want):
    """(배경 RGBA, {id: 겹칠 RGBA}) — 패널들이 같은 경계·같은 크기다. want = 필요한 판정 id 집합."""
    png, b_rgb, _src = sraster.rgb_png(date, maxdim=maxdim)
    if png is None:
        raise FileNotFoundError("원본 RGB 가 없습니다: %s" % gp.out_dir(date))
    base = _decode(png)
    over = {}
    for mid in [m for m in ("ndci", "ai") if m in want]:
        if not sraster.has(date, mid):
            raise FileNotFoundError(sraster.path_of(date, mid))
        png, b = sraster.grade_png(date, mid, maxdim)
        if np.max(np.abs(np.subtract(b, b_rgb))) > 1e-5:
            raise ValueError("%s %s 경계가 RGB 와 다릅니다: %s vs %s" % (date, mid, b, b_rgb))
        over[mid] = _fit(_decode(png), base.size)
    if "chla_kwater" in want:
        val, wet = _kwater_chla(date, b_rgb, (base.size[1], base.size[0]))
        # K-water 정사영상이 우리보다 넓은 날이 있다 — 패널들의 범위를 같게 두려고
        # 우리 원본 RGB 가 있는 곳(배경 alpha>0)만 남긴다.
        wet &= np.asarray(base)[..., 3] > 0
        over["chla_kwater"] = _chla_overlay(val, wet)
    return base, over


# ── 그리기 ──────────────────────────────────────────────────────────
def _cmap():
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list(
        "grade", [(x, tuple(c / 255.0 for c in rgb)) for x, rgb in grade.RAMP])


def _scale(sid):
    """(lo, hi, ticks, 소수자리)"""
    if sid == "chla_kwater":
        return CHLA_RANGE[0], CHLA_RANGE[1], list(CHLA_TICKS), 0
    lo, hi = grade.value_range(sid)
    return lo, hi, [lo, *grade.breaks(sid), hi], 2


def draw(date, base, over, panels, out_path, dpi=150):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize
    from matplotlib.cm import ScalarMappable
    from PIL import Image

    plt.rcParams["font.family"] = "Malgun Gothic"
    plt.rcParams["axes.unicode_minus"] = False

    w_px, h_px = base.size
    pw = 7.0                                    # 패널 폭 (inch)
    ph = pw * h_px / w_px
    n = len(panels)
    fig, axes = plt.subplots(1, n, figsize=(pw * n + 0.4, ph + 1.3), dpi=dpi, layout="constrained")
    fig.patch.set_facecolor("white")
    cmap = _cmap()
    for ax, (title, mid, sid) in zip(np.atleast_1d(axes), panels):
        img = Image.alpha_composite(base, over[mid])
        ax.imshow(np.asarray(img))
        ax.set_title(title, fontsize=12, pad=8)
        ax.set_axis_off()
        lo, hi, ticks, nd = _scale(sid)
        cb = fig.colorbar(ScalarMappable(norm=Normalize(lo, hi), cmap=cmap), ax=ax,
                          orientation="horizontal", fraction=0.045, pad=0.03, aspect=35)
        cb.set_ticks(ticks)
        cb.set_ticklabels([("%%.%df" % nd) % t for t in ticks])
        cb.ax.tick_params(labelsize=9)
    fig.suptitle("%s-%s-%s   %s" % (date[:4], date[4:6], date[6:], gp.REGION_NAME), fontsize=15)
    fig.savefig(out_path, dpi=dpi, facecolor="white")
    plt.close(fig)


def run(dates, maxdim, set_id="three", log=print):
    panels, out_dir = SETS[set_id]
    gp.ensure(out_dir)
    want = {mid for _, mid, _ in panels}
    done = []
    for d in dates:
        out = os.path.join(out_dir, d + ".png")
        base, over = _layers(d, maxdim, want)
        draw(d, base, over, panels, out)
        log("%s → %s (%d×%d)" % (d, os.path.relpath(out, ROOT), *base.size))
        done.append(out)
    return done


def main():
    gp.use_stdout_utf8()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dates", nargs="*", help="촬영일 YYYYMMDD (없으면 굽기 끝난 날 전부)")
    ap.add_argument("--maxdim", type=int, default=1800, help="패널 긴 변 화소 (기본 1800)")
    ap.add_argument("--set", default="three", choices=sorted(SETS), help="패널 구성 (기본 three)")
    a = ap.parse_args()
    dates = a.dates or sorted(gp.bakeable_dates())
    if not dates:
        raise SystemExit("구운 촬영일이 없습니다: %s" % gp.SRC_OUT)
    run(dates, a.maxdim, a.set)


if __name__ == "__main__":
    main()
