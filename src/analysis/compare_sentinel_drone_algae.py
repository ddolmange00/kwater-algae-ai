# -*- coding: utf-8 -*-
"""2022-10-19 Sentinel-2와 드론 녹조 산출물을 동일 격자에서 비교한다.

위성 RGB(10 m), 위성 NDCI(유효 20 m), 드론 RGB(1 m), 드론 NDCI를 추출하고
드론 NDCI 상위 5%를 "심각 의심" 기준으로 두어 위치 일치도를 계산한다.
절대 Chl-a 농도나 독성 판정은 하지 않는다.
"""

from __future__ import annotations

import csv
import json
import os
import sys
import urllib.request
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib import font_manager
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from scipy import ndimage
from scipy.stats import rankdata, spearmanr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _paths import DERIVED  # noqa: E402


DATE = "20221019"
ITEM_ID = "S2B_52SCF_20221019_0_L2A"
ITEM_URL = (
    "https://earth-search.aws.element84.com/v1/collections/"
    f"sentinel-2-l2a/items/{ITEM_ID}"
)
ALGAE = Path(DERIVED) / "algae" / DATE
OUT = Path(DERIVED) / "sentinel_drone_algae" / DATE
ANALYSIS_RES_M = 20.0
RGB_RES_M = 10.0
SEVERE_PCT = 5.0


def target_grid(bounds, resolution):
    left, bottom, right, top = bounds
    width = int(np.ceil((right - left) / resolution))
    height = int(np.ceil((top - bottom) / resolution))
    return from_origin(left, top, resolution, resolution), width, height


def read_asset(path, dst_crs, transform, width, height, indexes=1,
               resampling=Resampling.bilinear):
    with rasterio.open(path) as src:
        with WarpedVRT(
            src,
            crs=dst_crs,
            transform=transform,
            width=width,
            height=height,
            resampling=resampling,
        ) as vrt:
            read_indexes = list(indexes) if isinstance(indexes, tuple) else indexes
            return vrt.read(read_indexes).astype(np.float32)


def write_tif(path, array, crs, transform, descriptions):
    data = array if array.ndim == 3 else array[None, ...]
    profile = {
        "driver": "GTiff",
        "height": data.shape[1],
        "width": data.shape[2],
        "count": data.shape[0],
        "dtype": str(data.dtype),
        "crs": crs,
        "transform": transform,
        "compress": "deflate",
        "tiled": True,
    }
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data)
        for i, name in enumerate(descriptions, 1):
            dst.set_band_description(i, name)


def normalized_excess_green(rgb):
    r, g, b = rgb
    den = r + g + b
    return np.divide(2 * g - r - b, den, out=np.full_like(r, np.nan), where=den > 0)


def auc_score(truth, score):
    y = np.asarray(truth, dtype=bool)
    s = np.asarray(score, dtype=float)
    good = np.isfinite(s)
    y, s = y[good], s[good]
    n1, n0 = int(y.sum()), int((~y).sum())
    if n1 == 0 or n0 == 0:
        return float("nan")
    ranks = rankdata(s)
    return float((ranks[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def method_metrics(reference, score, mask, cell_area):
    values = score[mask]
    threshold = float(np.nanpercentile(values, 100 - SEVERE_PCT))
    predicted = mask & (score >= threshold)
    inter = reference & predicted
    union = reference | predicted
    dilated = ndimage.binary_dilation(predicted, iterations=1) & mask
    return {
        "threshold": threshold,
        "spearman_rho": float(spearmanr(score[mask], reference.astype(float)[mask]).statistic),
        "auc": auc_score(reference[mask], score[mask]),
        "predicted_km2": float(predicted.sum() * cell_area / 1e6),
        "detected_km2": float(inter.sum() * cell_area / 1e6),
        "precision_exact_pct": float(inter.sum() / max(predicted.sum(), 1) * 100),
        "recall_exact_pct": float(inter.sum() / max(reference.sum(), 1) * 100),
        "iou_pct": float(inter.sum() / max(union.sum(), 1) * 100),
        "recall_within_20m_pct": float((reference & dilated).sum() / max(reference.sum(), 1) * 100),
        "predicted_mask": predicted,
    }


def stretch_rgb(rgb, valid):
    out = np.zeros((*rgb.shape[1:], 3), np.float32)
    for i in range(3):
        vals = rgb[i][valid & np.isfinite(rgb[i])]
        lo, hi = np.percentile(vals, [2, 98]) if vals.size else (0, 1)
        out[..., i] = np.clip((rgb[i] - lo) / max(hi - lo, 1e-9), 0, 1)
    return out


def patch_stats(path):
    with open(path, encoding="utf-8") as f:
        features = json.load(f)["features"]
    areas = np.array([
        float(x["properties"]["area_m2"])
        for x in features if int(x["properties"]["grade"]) == 3
    ])
    total = float(areas.sum())
    return {
        "severe_patch_count": int(len(areas)),
        "severe_patch_total_km2": total / 1e6,
        "severe_patch_median_m2": float(np.median(areas)),
        "severe_patch_largest_m2": float(areas.max()),
        "patch_count_below_10m_pixel_pct": float((areas < 100).mean() * 100),
        "patch_count_below_20m_pixel_pct": float((areas < 400).mean() * 100),
        "patch_area_below_20m_pixel_pct": float(areas[areas < 400].sum() / total * 100),
        "patch_count_below_3x3_rgb_pct": float((areas < 900).mean() * 100),
    }


def font_setup():
    candidates = ["Malgun Gothic", "맑은 고딕", "Noto Sans CJK KR"]
    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in candidates:
        if name in installed:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(ITEM_URL, timeout=60) as response:
        item = json.load(response)
    assets = item["assets"]

    with rasterio.open(ALGAE / "score.tif") as src:
        crs, bounds = src.crs, src.bounds

    tr20, w20, h20 = target_grid(bounds, ANALYSIS_RES_M)
    tr10, w10, h10 = target_grid(bounds, RGB_RES_M)

    # Sentinel RGB는 실제 TCI, 분석용 RGB 녹색도는 대기보정 반사도 B02/B03/B04를 쓴다.
    sat_tci = read_asset(assets["visual"]["href"], crs, tr10, w10, h10,
                         indexes=(1, 2, 3), resampling=Resampling.bilinear).astype(np.uint8)
    sat_red = read_asset(assets["red"]["href"], crs, tr20, w20, h20)
    sat_green = read_asset(assets["green"]["href"], crs, tr20, w20, h20)
    sat_blue = read_asset(assets["blue"]["href"], crs, tr20, w20, h20)
    sat_re1 = read_asset(assets["rededge1"]["href"], crs, tr20, w20, h20)
    sat_scl = read_asset(assets["scl"]["href"], crs, tr20, w20, h20,
                         resampling=Resampling.nearest)
    sat_rgb20 = np.stack([sat_red, sat_green, sat_blue])
    sat_ndci = np.divide(sat_re1 - sat_red, sat_re1 + sat_red,
                         out=np.full_like(sat_red, np.nan), where=(sat_re1 + sat_red) > 0)
    sat_rgb_green = normalized_excess_green(sat_rgb20)

    score20 = read_asset(ALGAE / "score.tif", crs, tr20, w20, h20,
                         indexes=(1, 2, 3, 4, 5, 8, 9), resampling=Resampling.average)
    (drone_ndci, drone_chla, drone_unet, drone_attunet, drone_local6,
     drone_water, drone_alpha) = score20
    drone_rgb20 = read_asset(ALGAE / "map_rgb.tif", crs, tr20, w20, h20,
                             indexes=(1, 2, 3), resampling=Resampling.average)
    drone_rgb_green = normalized_excess_green(drone_rgb20)

    obscured = np.isin(sat_scl.astype(np.int16), [3, 7, 8, 9, 10, 11])
    mask = (
        (drone_water >= 0.5) & (drone_alpha >= 0.5) & ~obscured
        & np.isfinite(drone_ndci) & np.isfinite(sat_ndci)
        & np.isfinite(sat_rgb_green) & np.isfinite(drone_rgb_green)
    )
    if mask.sum() < 100:
        raise RuntimeError(f"공통 유효 수역 셀이 너무 적습니다: {mask.sum()}")

    drone_layers = {
        "ndci": drone_ndci,
        "chla_kwater": drone_chla,
        "unet": drone_unet,
        "attunet": drone_attunet,
        "local6": drone_local6,
    }
    layer_top = []
    layer_cuts = {}
    for key, values in drone_layers.items():
        cut = float(np.nanpercentile(values[mask], 100 - SEVERE_PCT))
        layer_cuts[key] = cut
        layer_top.append(mask & (values >= cut))
    severe_cut = layer_cuts["ndci"]
    severe = layer_top[0]
    consensus = mask & (np.sum(layer_top, axis=0) >= 3)
    cell_area = ANALYSIS_RES_M ** 2
    methods_ndci = {
        "sentinel_ndci": method_metrics(severe, sat_ndci, mask, cell_area),
        "sentinel_rgb_green": method_metrics(severe, sat_rgb_green, mask, cell_area),
        "drone_rgb_green": method_metrics(severe, drone_rgb_green, mask, cell_area),
    }
    methods_consensus = {
        "sentinel_ndci": method_metrics(consensus, sat_ndci, mask, cell_area),
        "sentinel_rgb_green": method_metrics(consensus, sat_rgb_green, mask, cell_area),
        "drone_rgb_green": method_metrics(consensus, drone_rgb_green, mask, cell_area),
    }

    # 연속값 공간상관은 이진 severe가 아니라 드론 NDCI와 직접 계산한다.
    for key, score in {
        "sentinel_ndci": sat_ndci,
        "sentinel_rgb_green": sat_rgb_green,
        "drone_rgb_green": drone_rgb_green,
    }.items():
        methods_ndci[key]["spearman_rho_vs_drone_ndci"] = float(
            spearmanr(score[mask], drone_ndci[mask]).statistic
        )
        methods_ndci[key].pop("spearman_rho", None)
        methods_consensus[key]["spearman_rho_vs_consensus"] = methods_consensus[key].pop(
            "spearman_rho"
        )

    patches = patch_stats(ALGAE / "zones_ndci.geojson")
    metrics = {
        "date": DATE,
        "sentinel_item_id": ITEM_ID,
        "sentinel_acquired_utc": item["properties"]["datetime"],
        "sentinel_acquired_kst": "2022-10-19 11:27",
        "drone_capture_kst": "2022-10-19 09:39-10:00",
        "time_gap_min": "87-108",
        "sentinel_scene_cloud_pct": float(item["properties"]["eo:cloud_cover"]),
        "analysis_resolution_m": ANALYSIS_RES_M,
        "sentinel_rgb_resolution_m": RGB_RES_M,
        "drone_rgb_resolution_m": 1.0,
        "common_valid_water_cells": int(mask.sum()),
        "common_valid_water_km2": float(mask.sum() * cell_area / 1e6),
        "drone_reference_severe_percentile": 100 - SEVERE_PCT,
        "drone_reference_severe_cut": severe_cut,
        "drone_reference_severe_km2_on_common_grid": float(severe.sum() * cell_area / 1e6),
        "consensus_definition": "드론 5개 판정층 중 3개 이상이 각각 상위 5%인 셀",
        "consensus_layer_cuts": layer_cuts,
        "consensus_severe_km2_on_common_grid": float(consensus.sum() * cell_area / 1e6),
        "methods_vs_drone_ndci": {
            key: {k: v for k, v in value.items() if k != "predicted_mask"}
            for key, value in methods_ndci.items()
        },
        "methods_vs_consensus": {
            key: {k: v for k, v in value.items() if k != "predicted_mask"}
            for key, value in methods_consensus.items()
        },
        "patch_resolution_limits": patches,
        "drone_ndci_shore_bias_ratio": 4.712,
        "field_measurement_points_on_date": 0,
        "caveats": [
            "위성 NDCI는 B05와 B04를 사용하므로 유효 공간해상도는 20 m이다.",
            "드론 NDCI 상위 5%는 상대 심각 의심 기준이며 현장 Chl-a 또는 독성 확정값이 아니다.",
            "드론 GPS 중앙 잔차 9.64 m와 촬영시각 차이 때문에 20 m 허용 재현율을 함께 제시한다.",
            "RGB 녹색도는 수면반사·탁도·노출·색보정에 민감하다.",
        ],
    }
    with open(OUT / "metrics.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    rows = []
    labels = {
        "sentinel_ndci": "Sentinel NDCI",
        "sentinel_rgb_green": "Sentinel RGB 녹색도",
        "drone_rgb_green": "드론 RGB 녹색도",
    }
    for reference, group in (
        ("drone_ndci_top5", metrics["methods_vs_drone_ndci"]),
        ("drone_3of5_consensus", metrics["methods_vs_consensus"]),
    ):
        for key, value in group.items():
            rows.append({"reference": reference, "method": key, "label": labels[key], **value})
    with open(OUT / "metrics.csv", "w", encoding="utf-8-sig", newline="") as f:
        fieldnames = list(dict.fromkeys(key for row in rows for key in row.keys()))
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    write_tif(OUT / "sentinel_rgb_10m.tif", sat_tci, crs, tr10, ["R", "G", "B"])
    write_tif(OUT / "sentinel_ndci_20m.tif", sat_ndci.astype(np.float32), crs, tr20, ["NDCI"])

    # 표시용 드론 RGB는 2 m로 읽어 크기를 줄이되 분석은 20 m 공통격자에서 수행한다.
    tr2, w2, h2 = target_grid(bounds, 2.0)
    drone_rgb2 = read_asset(ALGAE / "map_rgb.tif", crs, tr2, w2, h2,
                            indexes=(1, 2, 3), resampling=Resampling.average)
    drone_alpha2 = read_asset(ALGAE / "map_rgb.tif", crs, tr2, w2, h2,
                              indexes=4, resampling=Resampling.average)
    drone_disp = stretch_rgb(drone_rgb2, drone_alpha2 > 0.05)
    sat_disp = np.moveaxis(sat_tci, 0, -1) / 255.0
    plt.imsave(OUT / "sentinel_rgb.png", sat_disp)
    plt.imsave(OUT / "drone_rgb.png", drone_disp)
    extent = (bounds.left, bounds.right, bounds.bottom, bounds.top)

    font_setup()
    fig, axes = plt.subplots(2, 3, figsize=(16, 11), constrained_layout=True)
    fig.suptitle("2022-10-19 대청호 Sentinel-2 · 드론 녹조 식별 비교", fontsize=19, fontweight="bold")

    axes[0, 0].imshow(sat_disp, extent=extent)
    axes[0, 0].set_title("Sentinel-2 RGB · 10 m/px")
    axes[0, 1].imshow(drone_disp, extent=extent)
    axes[0, 1].set_title("드론 RGB · 원본 1 m/px (표시 2 m)")
    im = axes[0, 2].imshow(np.where(mask, drone_ndci, np.nan), extent=extent,
                           cmap="viridis", vmin=np.nanpercentile(drone_ndci[mask], 5),
                           vmax=np.nanpercentile(drone_ndci[mask], 95))
    axes[0, 2].contour(consensus.astype(float), levels=[0.5], colors=["#d1495b"],
                       linewidths=1.5, extent=extent, origin="upper")
    axes[0, 2].set_title("드론 NDCI · 적색선=5개 판정 중 3개 이상 합의")
    fig.colorbar(im, ax=axes[0, 2], shrink=0.72, label="NDCI")

    im2 = axes[1, 0].imshow(np.where(mask, sat_ndci, np.nan), extent=extent,
                            cmap="viridis", vmin=np.nanpercentile(sat_ndci[mask], 5),
                            vmax=np.nanpercentile(sat_ndci[mask], 95))
    axes[1, 0].contour(consensus.astype(float), levels=[0.5], colors=["#d1495b"],
                       linewidths=1.5, extent=extent, origin="upper")
    axes[1, 0].set_title("Sentinel NDCI · 20 m/px · 적색선=드론 합의구역")
    fig.colorbar(im2, ax=axes[1, 0], shrink=0.72, label="NDCI")

    pred = methods_consensus["sentinel_ndci"]["predicted_mask"]
    overlay = np.zeros((*consensus.shape, 4), np.float32)
    overlay[pred & ~consensus] = (0.12, 0.47, 0.71, 0.75)
    overlay[consensus & ~pred] = (0.84, 0.26, 0.33, 0.85)
    overlay[consensus & pred] = (0.95, 0.62, 0.08, 0.9)
    axes[1, 1].imshow(sat_disp, extent=extent)
    axes[1, 1].imshow(overlay, extent=extent, interpolation="nearest")
    axes[1, 1].set_title("합의구역 위치 일치 · 황=일치 · 적=미검출 · 청=추가")

    ax = axes[1, 2]
    keys = ["sentinel_ndci", "sentinel_rgb_green", "drone_rgb_green"]
    x = np.arange(len(keys))
    exact = [metrics["methods_vs_consensus"][k]["recall_exact_pct"] for k in keys]
    tol = [metrics["methods_vs_consensus"][k]["recall_within_20m_pct"] for k in keys]
    width = 0.34
    ax.bar(x - width / 2, exact, width, color="#3a6ea5", label="정확 위치")
    ax.bar(x + width / 2, tol, width, facecolor="none", edgecolor="#b66d0d",
           linewidth=1.8, label="20 m 허용")
    ax.set_xticks(x, ["위성\nNDCI", "위성 RGB\n녹색도", "드론 RGB\n녹색도"])
    ax.set_ylim(0, 100)
    ax.set_ylabel("드론 합의구역 재현율 (%)")
    ax.set_title("드론 3/5 합의 심각 의심 구역 식별")
    ax.legend(frameon=False, loc="upper left")
    ax.grid(axis="y", color="#d8dde6", linewidth=0.7)
    for i, (a, b) in enumerate(zip(exact, tol)):
        ax.text(i - width / 2, a + 2, f"{a:.0f}%", ha="center", fontsize=9)
        ax.text(i + width / 2, b + 2, f"{b:.0f}%", ha="center", fontsize=9)

    for a in axes.flat[:5]:
        a.set_xticks([])
        a.set_yticks([])
        for spine in a.spines.values():
            spine.set_color("#4a5568")
            spine.set_linewidth(0.7)

    fig.text(
        0.01, 0.005,
        "기준: 드론 5개 판정층 중 3개 이상 상위 5% 합의 · 위성 11:27 KST · 드론 09:39–10:00 KST · "
        "농도/독성 확정이 아닌 상대적 공간 비교",
        fontsize=10, color="#374151",
    )
    fig.savefig(OUT / "comparison.png", dpi=180, facecolor="white")
    plt.close(fig)

    # 간결한 재현 설명.
    readme = f"""# 2022-10-19 Sentinel-2 · 드론 녹조 비교

- 위성: `{ITEM_ID}`, 2022-10-19 11:27 KST, 장면 구름 {metrics['sentinel_scene_cloud_pct']:.2f}%
- 드론: 09:39–10:00 KST, 지도 1 m/px
- 공통 분석격자: 20 m/px (Sentinel B05 해상도에 맞춤)
- 기준: 드론 NDCI 단일 상위 5%와 5개 판정층 중 3개 이상 합의 구역을 모두 비교

`comparison.png`는 RGB 육안 비교, NDCI 분포, 합의구역 위치 일치, 재현율을 함께 보여준다.
`metrics.json`과 `metrics.csv`에 계산값이 있으며, 절대 Chl-a 농도나 독성 판정으로 사용하면 안 된다.
"""
    with open(OUT / "README.md", "w", encoding="utf-8") as f:
        f.write(readme)

    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print(f"OUTPUT={OUT.resolve()}")


if __name__ == "__main__":
    main()
