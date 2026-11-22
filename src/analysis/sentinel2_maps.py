# -*- coding: utf-8 -*-
"""Sentinel-2 NDCI 녹조분포도 이미지 추출.

`sentinel2_compare.py` 가 쓰는 것과 **완전히 같은** 정의로 격자를 다시 만들어
지도 이미지로 낸다(NDCI = (RedEdge1 − Red)/(RedEdge1 + Red), 20 m, 수면 = SCL 6).
비교 스크립트가 저장한 .npz 는 마스킹된 1차원 값이라 지도를 그릴 수 없어서 재계산한다.

같은 날 드론 촬영이 있으면 오른쪽에 드론 NDCI 를 같은 격자·같은 색눈금으로 나란히 붙인다.

사용:
    uv run python src/analysis/sentinel2_maps.py            # 사용가능한 S2 6일 전량
    uv run python src/analysis/sentinel2_maps.py 20230909   # 한 날짜만

산출:
    자료/발표그림/위성/S2_NDCI_<S2일>.png
    data/03_derived/s2_compare/maps/S2_NDCI_<S2일>.tif   (20 m, 좌표 포함)
"""

import json
import os
import sys

import numpy as np
import rasterio
from matplotlib.colors import LinearSegmentedColormap

from _deckstyle import *  # 폰트·흰 배경  (noqa: F401,F403)
from _paths import DERIVED, ROOT
from sentinel2_compare import AOI, OUT, SCL_WATER, _window_read, drone_aoi, s2_aoi, stac_scenes

FIGDIR = os.path.join(ROOT, "자료", "발표그림", "위성")
TIFDIR = os.path.join(OUT, "maps")

# 색눈금은 날짜마다 바뀌면 안 된다 — 6일을 나란히 놓고 비교해야 하므로 고정한다.
VMIN, VMAX = -0.20, 0.40
CMAP = LinearSegmentedColormap.from_list(
    "algae", ["#1B3A5C", "#2E7BA6", "#7FBFA8", "#D9E36B", "#E8A33D", "#C2352B"])
LAND = "#E6E4DF"   # 수면이 아닌 곳 (육지·구름·그림자)


_SCENES = {}


def scenes():
    """STAC 조회는 한 번만 — 날짜마다 다시 부르지 않는다."""
    if not _SCENES:
        _SCENES.update(stac_scenes())
    return _SCENES


def s2_rgb(feat):
    """참값 색상 미리보기.

    ⚠ 스트레치는 **3밴드 공통**으로 건다. 밴드별로 따로 걸면 균일한 구름면에서
      각 밴드가 제 노이즈를 최대로 늘려 무지개 얼룩이 생긴다(구름은 흰색이어야 한다).
    """
    ch, prof0 = [], None
    for name in ("red", "green", "blue"):
        a = feat["assets"][name]
        arr, prof = _window_read(a["href"])
        v = arr.astype("f4") * a.get("raster:bands", [{}])[0].get("scale", 1e-4)
        v[arr == 0] = np.nan
        ch.append(v)
        prof0 = prof0 or prof
    # 장면별 스트레치는 쓰지 않는다 — 구름장면에서 대비를 억지로 늘려 파랗게 만든다.
    # (20230904 실측: 구름 반사율 R 0.542 / G 0.584 / B 0.636 → 스트레치하면 파란 얼룩)
    # 고정 0~0.25 + 감마 0.6 = 표준 트루컬러. 구름은 흰색으로 포화, 숲·물은 밝기 확보.
    LO, HI, GAMMA = 0.0, 0.25, 0.6
    h = min(c.shape[0] for c in ch)
    w = min(c.shape[1] for c in ch)
    return np.dstack([np.clip((c[:h, :w] - LO) / (HI - LO), 0, 1) ** GAMMA for c in ch])


def _panel(ax, ndci, water, title):
    """수면만 NDCI 색으로, 나머지는 단색으로."""
    ax.imshow(np.ones(ndci.shape), cmap=LinearSegmentedColormap.from_list("l", [LAND, LAND]),
              vmin=0, vmax=1, interpolation="nearest")
    m = np.ma.masked_where(~water, ndci)
    im = ax.imshow(m, cmap=CMAP, vmin=VMIN, vmax=VMAX, interpolation="nearest")
    ax.set_title(title, fontsize=11, color=NAVY, pad=6)
    ax.set_xticks([]), ax.set_yticks([])
    for s in ax.spines.values():
        s.set_color(LINE)
    return im


def render(sday, drones, cloud):
    feat = scenes()[sday]
    s2 = s2_aoi(feat)
    water = (s2["scl"] == SCL_WATER) & np.isfinite(s2["ndci"])
    if water.sum() < 10:
        print(f"{sday}  수면 화소 {int(water.sum())} — 건너뜀")
        return

    # GeoTIFF — 수면 밖은 nodata
    os.makedirs(TIFDIR, exist_ok=True)
    out = np.where(water, s2["ndci"], np.nan).astype("f4")
    with rasterio.open(os.path.join(TIFDIR, f"S2_NDCI_{sday}.tif"), "w", driver="GTiff",
                       height=out.shape[0], width=out.shape[1], count=1, dtype="float32",
                       crs=s2["prof"]["crs"], transform=s2["prof"]["transform"],
                       nodata=np.nan, compress="deflate") as ds:
        ds.write(out, 1)

    panels = [("rgb", None), ("s2", None)] + [("drone", d) for d in drones]
    fig, axes = plt.subplots(1, len(panels), figsize=(4.1 * len(panels), 4.6))
    axes = np.atleast_1d(axes)
    im = None
    for ax, (kind, day) in zip(axes, panels):
        if kind == "rgb":
            ax.imshow(s2_rgb(feat))
            ax.set_title(f"Sentinel-2 {sday}  RGB", fontsize=11, color=NAVY, pad=6)
            ax.set_xticks([]), ax.set_yticks([])
            for s in ax.spines.values():
                s.set_color(LINE)
        elif kind == "s2":
            im = _panel(ax, s2["ndci"], water, f"Sentinel-2 {sday}  NDCI")
        else:
            dr = drone_aoi(day, s2["prof"])
            dw = (dr["water"] > 0.9) & np.isfinite(dr["ndci"])
            gap = (int(day) - int(sday))
            _panel(ax, dr["ndci"], dw, f"드론 {day}  NDCI  (Δ{gap:+d}일)")

    cb = fig.colorbar(im, ax=list(axes), fraction=0.022, pad=0.012)
    cb.set_label("NDCI", color=BODY, fontsize=10)
    cb.outline.set_edgecolor(LINE)
    cb.ax.tick_params(colors=BODY, length=0)
    fig.suptitle(f"회남 AOI  127.564–127.596°E · 36.424–36.448°N   |   "
                 f"20 m 격자 · 수면(SCL=6)만 · AOI 구름 {cloud:.1f}%",
                 fontsize=9.5, color=MUTE, y=0.06)

    os.makedirs(FIGDIR, exist_ok=True)
    p = os.path.join(FIGDIR, f"S2_NDCI_{sday}.png")
    fig.savefig(p, dpi=170, bbox_inches="tight")
    plt.close(fig)
    print(f"{sday}  수면 {int(water.sum()):>5}화소  NDCI 중앙 {np.nanmedian(s2['ndci'][water]):+.4f}"
          f"  드론 {len(drones)}장  →  {os.path.relpath(p, ROOT)}")


def _maps(want):
    rows = json.load(open(os.path.join(OUT, "매칭.json"), encoding="utf-8"))
    want = sys.argv[1] if len(sys.argv) > 1 else None
    for r in rows:
        if r["aoi_cloud"] > 60 or (want and r["s2"] != want):
            continue
        render(r["s2"], [d["date"] for d in r["drones"]], r["aoi_cloud"])



# ═══════════════════════════════════════════════════════════════════════
# 확대 비교 · 날씨 비교  (2026-08-26 추가)
# ═══════════════════════════════════════════════════════════════════════
from rasterio.windows import from_bounds as _wb   # noqa: E402

# 드론 All.tif 는 EPSG:4326 · GSD 3.083e-6°(경도) ≈ 0.28 m — S2 NDCI 20 m 의 1/71
M_PER_DEG_LON = 89_560.0   # 위도 36.43° 에서
M_PER_DEG_LAT = 110_900.0


def _box(cx, cy, side_m):
    """중심 경위도와 한 변(m) → (lon0, lat0, lon1, lat1)."""
    dx = side_m / 2 / M_PER_DEG_LON
    dy = side_m / 2 / M_PER_DEG_LAT
    return (cx - dx, cy - dy, cx + dx, cy + dy)


def drone_fine(day, box):
    """드론 All.tif 를 원해상도 그대로 잘라 NDCI·물마스크를 만든다(20m 로 줄이지 않는다)."""
    from sentinel2_compare import RAW as _RAW
    a = os.path.join(_RAW, day, "Analysis")
    with rasterio.open(os.path.join(a, "All.tif")) as ds:
        win = _wb(*box, transform=ds.transform)
        red = ds.read(3, window=win).astype("f4")
        rede = ds.read(4, window=win).astype("f4")
        gsd_m = abs(ds.transform.a) * M_PER_DEG_LON
    with rasterio.open(os.path.join(a, "ndwi_b.tif")) as ds:
        win = _wb(*box, transform=ds.transform)
        wat = ds.read(1, window=win).astype("f4") / 65535.0
    n = min(red.shape[0], wat.shape[0]), min(red.shape[1], wat.shape[1])
    red, rede, wat = red[:n[0], :n[1]], rede[:n[0], :n[1]], wat[:n[0], :n[1]]
    with np.errstate(invalid="ignore", divide="ignore"):
        ndci = (rede - red) / (rede + red)
    return ndci, (wat > 0.9) & np.isfinite(ndci), gsd_m


def _crop20(arr, prof, box):
    """20 m 격자 배열을 경위도 상자로 자른다."""
    from rasterio.transform import rowcol
    from rasterio.warp import transform_bounds
    b = transform_bounds("EPSG:4326", prof["crs"], *box)
    r0, c0 = rowcol(prof["transform"], b[0], b[3])
    r1, c1 = rowcol(prof["transform"], b[2], b[1])
    r0, c0 = max(int(r0), 0), max(int(c0), 0)
    r1, c1 = min(int(r1) + 1, arr.shape[0]), min(int(c1) + 1, arr.shape[1])
    return arr[r0:r1, c0:c1]


def _scalebar(ax, gsd_m, npx, label_m):
    """축 대신 축척 막대 — 확대 배율이 눈에 보이게."""
    L = label_m / gsd_m
    if L > npx * 0.9:
        return
    y = ax.get_ylim()[0] * 0.94
    x0 = npx * 0.06
    ax.plot([x0, x0 + L], [y, y], color=NAVY, lw=2.4, solid_capstyle="butt")
    ax.text(x0, y * 0.985, f"{label_m:g} m", color=NAVY, fontsize=8.5,
            va="bottom", ha="left")


def zoom(sday, dday, sides=(2500, 800, 200)):
    """같은 구역을 단계적으로 확대 — 위 = Sentinel-2 20 m, 아래 = 드론 원해상도."""
    feat = scenes()[sday]
    s2 = s2_aoi(feat)
    water = (s2["scl"] == SCL_WATER) & np.isfinite(s2["ndci"])

    # 확대 중심 = 드론 NDCI 상위 2% 화소의 무게중심 (사람이 고르지 않는다)
    dr = drone_aoi(dday, s2["prof"])
    dw = (dr["water"] > 0.9) & np.isfinite(dr["ndci"])
    thr = np.percentile(dr["ndci"][dw], 98)
    rr, cc = np.where(dw & (dr["ndci"] >= thr))
    cx, cy = s2["prof"]["transform"] * (cc.mean() + 0.5, rr.mean() + 0.5)
    from rasterio.warp import transform as _tf
    cx, cy = [v[0] for v in _tf(s2["prof"]["crs"], "EPSG:4326", [cx], [cy])]
    print(f"확대 중심 = {cx:.5f}°E {cy:.5f}°N  (드론 {dday} NDCI 상위 2% 무게중심)")

    fig, axes = plt.subplots(2, len(sides), figsize=(3.8 * len(sides), 8.0))
    im = None
    for j, side in enumerate(sides):
        box = _box(cx, cy, side)

        a = _crop20(np.where(water, s2["ndci"], np.nan), s2["prof"], box)
        ax = axes[0, j]
        ax.imshow(np.ones(a.shape), cmap=LinearSegmentedColormap.from_list("l", [LAND, LAND]),
                  vmin=0, vmax=1, interpolation="nearest")
        im = ax.imshow(np.ma.masked_invalid(a), cmap=CMAP, vmin=VMIN, vmax=VMAX,
                       interpolation="nearest")
        ax.set_title(f"Sentinel-2 {sday}   {side:,} m 폭\n{a.shape[1]} × {a.shape[0]} 화소  ·  20 m/화소",
                     fontsize=10, color=NAVY, pad=6)
        _scalebar(ax, 20.0, a.shape[1], side / 5)

        nd, wm, gsd = drone_fine(dday, box)
        ax = axes[1, j]
        ax.imshow(np.ones(nd.shape), cmap=LinearSegmentedColormap.from_list("l", [LAND, LAND]),
                  vmin=0, vmax=1, interpolation="nearest")
        ax.imshow(np.ma.masked_where(~wm, nd), cmap=CMAP, vmin=VMIN, vmax=VMAX,
                  interpolation="nearest")
        ax.set_title(f"드론 {dday}   {side:,} m 폭\n{nd.shape[1]:,} × {nd.shape[0]:,} 화소  ·  {gsd:.2f} m/화소",
                     fontsize=10, color=NAVY, pad=6)
        _scalebar(ax, gsd, nd.shape[1], side / 5)

        for ax in (axes[0, j], axes[1, j]):
            ax.set_xticks([]), ax.set_yticks([])
            for s in ax.spines.values():
                s.set_color(LINE)

    cb = fig.colorbar(im, ax=list(axes.ravel()), fraction=0.020, pad=0.012)
    cb.set_label("NDCI", color=BODY, fontsize=10)
    cb.outline.set_edgecolor(LINE)
    cb.ax.tick_params(colors=BODY, length=0)
    fig.suptitle(f"확대 중심 {cx:.4f}°E {cy:.4f}°N   |   수면만 · 색눈금 공통",
                 fontsize=9.5, color=MUTE, y=0.055)
    os.makedirs(FIGDIR, exist_ok=True)
    p = os.path.join(FIGDIR, f"zoom_S2{sday}_drone{dday}.png")
    fig.savefig(p, dpi=170, bbox_inches="tight")
    plt.close(fig)
    print(f"→ {os.path.relpath(p, ROOT)}")


def weather(pairs):
    """맑은 날 · 흐린 날 — 같은 촬영일에 위성이 무엇을 보는지."""
    rows = json.load(open(os.path.join(OUT, "매칭.json"), encoding="utf-8"))
    cloud = {r["s2"]: r["aoi_cloud"] for r in rows}
    fig, axes = plt.subplots(len(pairs), 3, figsize=(12.6, 4.4 * len(pairs)))
    axes = np.atleast_2d(axes)
    im = None
    for i, (sday, dday) in enumerate(pairs):
        feat = scenes()[sday]
        s2 = s2_aoi(feat)
        water = (s2["scl"] == SCL_WATER) & np.isfinite(s2["ndci"])
        cl = cloud.get(sday, float("nan"))

        axes[i, 0].imshow(s2_rgb(feat))
        axes[i, 0].set_title(f"Sentinel-2 {sday}  RGB\nAOI 구름 {cl:.1f}%",
                             fontsize=10.5, color=NAVY, pad=6)

        n = int(water.sum())
        im = _panel(axes[i, 1], s2["ndci"], water,
                    f"Sentinel-2 {sday}  NDCI\n수면 {n:,} 화소")

        dr = drone_aoi(dday, s2["prof"])
        dw = (dr["water"] > 0.9) & np.isfinite(dr["ndci"])
        med = np.nanmedian(dr["ndci"][dw]) if dw.sum() else float("nan")
        _panel(axes[i, 2], dr["ndci"], dw,
               f"드론 {dday}  NDCI\n수면 {int(dw.sum()):,} 화소 · 중앙 {med:+.3f}")

        for ax in axes[i]:
            ax.set_xticks([]), ax.set_yticks([])
            for s in ax.spines.values():
                s.set_color(LINE)

    cb = fig.colorbar(im, ax=list(axes.ravel()), fraction=0.020, pad=0.012)
    cb.set_label("NDCI", color=BODY, fontsize=10)
    cb.outline.set_edgecolor(LINE)
    cb.ax.tick_params(colors=BODY, length=0)
    os.makedirs(FIGDIR, exist_ok=True)
    p = os.path.join(FIGDIR, "weather_clear_vs_cloudy.png")
    fig.savefig(p, dpi=170, bbox_inches="tight")
    plt.close(fig)
    print(f"→ {os.path.relpath(p, ROOT)}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "maps"
    if cmd == "zoom":
        zoom(sys.argv[2] if len(sys.argv) > 2 else "20230815",
             sys.argv[3] if len(sys.argv) > 3 else "20230816")
    elif cmd == "weather":
        weather([("20230909", "20230910"), ("20230904", "20230904")])
    else:
        _maps(sys.argv[2] if len(sys.argv) > 2 else None)
