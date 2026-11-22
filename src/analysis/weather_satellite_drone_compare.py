# -*- coding: utf-8 -*-
"""강우일·비강우일 Sentinel-2와 드론 RGB 품질을 같은 대청호 구역에서 비교한다.

기본 실행
---------
    python src/analysis/weather_satellite_drone_compare.py

기본 비교일은 저장소에서 같은 날 Sentinel-2와 드론 영상이 모두 있는
2022-10-19(비강우·맑음)와 2023-09-14(오전 강우 후 흐림)이다.

판정 원칙
---------
- Sentinel-2: L2A SCL의 cloud shadow/cloud/cirrus/unclassified를 제외한 ROI 비율을
  ``유효 관측률``로 센다. 비구름을 뚫어 수면을 보았다고 해석하지 않는다.
- 드론: ``map_rgb.tif``의 실제 파이프라인 메타에서 프레임 재구성률과 지도 커버리지를
  읽는다. 강우 중 비행이 아니라, 강우가 멈춘 뒤 구름 아래 촬영한 결과다.
- 두 센서의 RGB 밝기는 방사계·처리 수준이 달라 절대값으로 직접 비교하지 않는다.
  선명도와 대비는 같은 드론 처리물끼리만 참고용으로 기록한다.

출력
----
    data/03_derived/weather_satellite_drone/
      비교_20221019_20230914.png
      위성원본_20221019_20230914.png
      metrics.csv
      results.json
      README.md
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import cv2
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib import font_manager
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds
from rasterio.windows import Window, from_bounds as window_from_bounds

from _paths import DERIVED, ROOT
from sentinel2_compare import search


ASOS = "https://apis.data.go.kr/1360000/AsosHourlyInfoService/getWthrDataList"
STATION = "226"  # 보은 ASOS — 회남 촬영구역 인근 관측소
OUT = os.path.join(DERIVED, "weather_satellite_drone")
KST = timezone(timedelta(hours=9))

# SCL 3=cloud shadow, 7=unclassified/low probability cloud,
# 8/9=medium/high probability cloud, 10=cirrus, 11=snow/ice.
SCL_OBSCURED = (3, 8, 9, 10)
SCL_UNCERTAIN = (7, 11)


@dataclass
class DayAssets:
    date: str
    meta: dict
    drone_path: str
    item: dict
    rain: dict
    capture: dict


def load_env_value(name: str) -> str:
    """루트 .env에서 값 하나를 읽되 출력·로그에는 남기지 않는다."""
    path = os.path.join(ROOT, ".env")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"설정 파일 없음: {path}")
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() == name:
                return value.strip().strip('"').strip("'")
    raise RuntimeError(f"{name} 설정이 .env에 없습니다")


def fetch_asos(date: str, key: str, station: str = STATION) -> dict:
    params = {
        "serviceKey": key,
        "pageNo": 1,
        "numOfRows": 24,
        "dataType": "JSON",
        "dataCd": "ASOS",
        "dateCd": "HR",
        "startDt": date,
        "startHh": "00",
        "endDt": date,
        "endHh": "23",
        "stnIds": station,
    }
    url = ASOS + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=90) as response:
        payload = json.load(response)
    header = payload.get("response", {}).get("header", {})
    if header.get("resultCode") != "00":
        raise RuntimeError(f"ASOS 조회 실패: {header.get('resultMsg', 'unknown')}")
    rows = payload.get("response", {}).get("body", {}).get("items", {}).get("item", [])
    if isinstance(rows, dict):
        rows = [rows]

    def number(row: dict, key_: str):
        value = row.get(key_)
        return None if value in (None, "") else float(value)

    rainfall = [number(row, "rn") or 0.0 for row in rows]
    cloud = [number(row, "dc10Tca") for row in rows]
    cloud = [x for x in cloud if x is not None]
    rainy_hours = sum(x > 0 for x in rainfall)
    return {
        "station_id": station,
        "station_name": rows[0].get("stnNm") if rows else None,
        "rain_mm": round(sum(rainfall), 1),
        "rainy_hours": int(rainy_hours),
        "cloud_tenths_mean": round(float(np.mean(cloud)), 1) if cloud else None,
        "hourly": [
            {
                "time": row.get("tm"),
                "rain_mm": number(row, "rn"),
                "cloud_tenths": number(row, "dc10Tca"),
            }
            for row in rows
        ],
    }


def load_capture_times() -> dict[str, dict]:
    path = os.path.join(DERIVED, "capture_times.csv")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"촬영시각 산출물 없음: {path}")
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {row["date"]: row for row in csv.DictReader(f)}


def drone_meta(date: str) -> tuple[dict, str]:
    folder = os.path.join(DERIVED, "algae", date)
    meta_path = os.path.join(folder, "meta.json")
    rgb_path = os.path.join(folder, "map_rgb.tif")
    if not os.path.isfile(meta_path) or not os.path.isfile(rgb_path):
        raise FileNotFoundError(f"드론 RGB 산출물 없음: {folder}")
    with open(meta_path, encoding="utf-8") as f:
        return json.load(f), rgb_path


def choose_sentinel(date: str, bbox_wgs84: tuple[float, float, float, float]) -> dict:
    iso = f"{date[:4]}-{date[4:6]}-{date[6:]}"
    items = search(bbox_wgs84, iso, iso, cloud=100, limit=20)
    if not items:
        raise RuntimeError(f"{date}: Sentinel-2 L2A 장면 없음")
    items.sort(key=lambda x: x["properties"].get("eo:cloud_cover", 999.0))
    item = items[0]
    for key in ("visual", "scl"):
        if key not in item.get("assets", {}):
            raise RuntimeError(f"{date}: Sentinel 자산 {key} 없음")
    return item


def intersection_bounds(paths: list[str]) -> tuple[str, tuple[float, float, float, float]]:
    with rasterio.open(paths[0]) as src:
        crs = src.crs
        left, bottom, right, top = src.bounds
    for path in paths[1:]:
        with rasterio.open(path) as src:
            bounds = transform_bounds(src.crs, crs, *src.bounds, densify_pts=21)
        left, bottom = max(left, bounds[0]), max(bottom, bounds[1])
        right, top = min(right, bounds[2]), min(top, bounds[3])
    if left >= right or bottom >= top:
        raise RuntimeError("비교 날짜의 드론 촬영범위가 겹치지 않습니다")
    return crs.to_string(), (left, bottom, right, top)


def target_geometry(bounds, size=900):
    left, bottom, right, top = bounds
    ratio = (right - left) / (top - bottom)
    if ratio >= 1:
        width, height = size, max(1, round(size / ratio))
    else:
        width, height = max(1, round(size * ratio)), size
    return from_bounds(*bounds, width=width, height=height), width, height


def read_vrt(path: str, dst_crs: str, transform, width: int, height: int,
             indexes, resampling=Resampling.bilinear) -> np.ndarray:
    with rasterio.open(path) as src:
        with WarpedVRT(
            src,
            crs=dst_crs,
            transform=transform,
            width=width,
            height=height,
            resampling=resampling,
        ) as vrt:
            return vrt.read(indexes)


def read_scl_native(path: str, bounds, bounds_crs: str) -> np.ndarray:
    with rasterio.open(path) as src:
        b = transform_bounds(bounds_crs, src.crs, *bounds, densify_pts=21)
        window = window_from_bounds(*b, transform=src.transform).round_offsets().round_lengths()
        window = window.intersection(Window(0, 0, src.width, src.height))
        return src.read(1, window=window)


def scl_metrics(scl: np.ndarray) -> dict:
    valid = scl != 0
    n = int(valid.sum())
    if n == 0:
        raise RuntimeError("Sentinel SCL ROI에 유효 화소가 없습니다")
    obscured = np.isin(scl, SCL_OBSCURED) & valid
    uncertain = np.isin(scl, SCL_UNCERTAIN) & valid
    usable = valid & ~obscured & ~uncertain
    water = (scl == 6) & valid
    return {
        "roi_scl_pixels": n,
        "roi_obscured_pct": round(float(obscured.sum() / n * 100), 1),
        "roi_uncertain_pct": round(float(uncertain.sum() / n * 100), 1),
        "roi_usable_pct": round(float(usable.sum() / n * 100), 1),
        "roi_water_class_pct": round(float(water.sum() / n * 100), 1),
    }


def shared_stretch(drone_arrays: list[np.ndarray]) -> list[np.ndarray]:
    limits = []
    for band in range(3):
        values = np.concatenate([
            arr[band][arr[3] > 0.5].astype(np.float32) for arr in drone_arrays
        ])
        limits.append(np.percentile(values, [2, 98]))
    rendered = []
    for arr in drone_arrays:
        rgb = np.empty((arr.shape[1], arr.shape[2], 3), np.float32)
        for band, (lo, hi) in enumerate(limits):
            rgb[..., band] = np.clip((arr[band] - lo) / max(hi - lo, 1e-9), 0, 1)
        rgb[arr[3] <= 0.5] = 0.94
        rendered.append(rgb)
    return rendered


def image_diagnostics(rgb: np.ndarray, mask: np.ndarray) -> dict:
    """같은 드론 처리물끼리만 비교할 보조 선명도·대비 지표."""
    m = (mask > 0.5).astype(np.uint8)
    m = cv2.erode(m, np.ones((3, 3), np.uint8), iterations=1).astype(bool)
    if m.sum() < 100:
        return {"sharpness_laplacian_var": None, "luma_p95_p05": None}
    luma = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2])
    lap = cv2.Laplacian(luma.astype(np.float32), cv2.CV_32F)
    return {
        "sharpness_laplacian_var": round(float(np.var(lap[m])), 6),
        "luma_p95_p05": round(float(np.percentile(luma[m], 95) - np.percentile(luma[m], 5)), 4),
    }


def parse_dt(value) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def setup_font():
    candidates = [
        r"C:\Windows\Fonts\malgun.ttf",
        r"C:\Windows\Fonts\NanumGothic.ttf",
        os.path.join(ROOT, "자료", "폰트", "Roboto", "Roboto-Regular.ttf"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            font_manager.fontManager.addfont(path)
            plt.rcParams["font.family"] = font_manager.FontProperties(fname=path).get_name()
            break
    plt.rcParams["axes.unicode_minus"] = False


def render_figure(days: list[DayAssets], satellite_rgb, satellite_scl_display,
                  drone_rgb, drone_masks, results: dict, output: str):
    setup_font()
    blue, orange, ink, grid = "#2563EB", "#E07A1F", "#20242B", "#D9DEE7"
    fig = plt.figure(figsize=(15, 15), facecolor="white")
    gs = fig.add_gridspec(3, 2, height_ratios=[1, 1, 0.42], hspace=0.18, wspace=0.06)

    labels = []
    for day in days:
        weather = "강우일" if day.rain["rain_mm"] > 0 else "비강우일"
        labels.append(f"{day.date[:4]}-{day.date[4:6]}-{day.date[6:]} · {weather} {day.rain['rain_mm']:.1f} mm")

    for col, (day, rgb, scl) in enumerate(zip(days, satellite_rgb, satellite_scl_display)):
        ax = fig.add_subplot(gs[0, col])
        ax.set_facecolor("#F3F4F6")
        ax.imshow(rgb)
        m = results[day.date]["sentinel"]
        ax.set_title(
            f"{labels[col]}\nSentinel-2 RGB · 유효 관측 {m['roi_usable_pct']:.1f}% · 가림 {m['roi_obscured_pct']:.1f}%",
            fontsize=13, color=ink, pad=9,
        )
        ax.set_xticks([]); ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(True); spine.set_color("#B8C0CC"); spine.set_linewidth(1.0)

    for col, (day, rgb, mask) in enumerate(zip(days, drone_rgb, drone_masks)):
        ax = fig.add_subplot(gs[1, col])
        ax.set_facecolor("#F3F4F6")
        ax.imshow(rgb)
        m = results[day.date]["drone"]
        ax.set_title(
            f"드론 RGB · 프레임 재구성 {m['reconstructed_pct']:.1f}% · 출력 사각형 채움 {m['coverage_pct']:.1f}%",
            fontsize=13, color=ink, pad=9,
        )
        ax.set_xticks([]); ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(True); spine.set_color("#B8C0CC"); spine.set_linewidth(1.0)

    ax = fig.add_subplot(gs[2, :])
    x = np.arange(len(days))
    width = 0.32
    sat = [results[d.date]["sentinel"]["roi_usable_pct"] for d in days]
    drone = [results[d.date]["drone"]["reconstructed_pct"] for d in days]
    bars1 = ax.bar(x - width / 2, sat, width, color=blue, edgecolor="#174EA6",
                   label="Sentinel-2 ROI 유효 관측률")
    bars2 = ax.bar(x + width / 2, drone, width, color=orange, edgecolor="#9A4B10",
                   label="드론 프레임 재구성률")
    ax.bar_label(bars1, fmt="%.1f%%", padding=3, fontsize=11, color=ink)
    ax.bar_label(bars2, fmt="%.1f%%", padding=3, fontsize=11, color=ink)
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 112)
    ax.set_ylabel("비율 (%)")
    ax.grid(axis="y", color=grid, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.13), ncol=2, frameon=False)

    fig.suptitle("대청호 강우일·비강우일 Sentinel-2–드론 RGB 품질 비교",
                 fontsize=21, fontweight="bold", color=ink, y=0.988)
    fig.text(
        0.5, 0.958,
        "같은 지리 범위 · Sentinel SCL 기반 가림 판정 · 드론은 강우가 멈춘 뒤 구름 아래 촬영",
        ha="center", fontsize=11.5, color="#5B6472",
    )
    fig.text(
        0.5, 0.012,
        "Sentinel RGB는 원본 TCI 그대로 표시했습니다(흰색은 실제 구름). 드론 지도 산출물은 공통 스트레치로 표시했습니다.",
        ha="center", fontsize=10.5, color="#5B6472",
    )
    fig.subplots_adjust(top=0.90, bottom=0.065)
    fig.savefig(output, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def render_satellite_pair(days: list[DayAssets], satellite_rgb, results: dict, output: str):
    """가림이나 대비 보정 없이 두 Sentinel TCI 원본을 크게 나란히 보여준다."""
    setup_font()
    ink, frame = "#20242B", "#596273"
    fig, axes = plt.subplots(1, 2, figsize=(16, 8.4), facecolor="#E9EDF3")
    for ax, day, rgb in zip(axes, days, satellite_rgb):
        m = results[day.date]["sentinel"]
        condition = "강우일" if day.rain["rain_mm"] > 0 else "비강우일"
        ax.set_facecolor("#D6DBE3")
        ax.imshow(rgb)
        ax.set_title(
            f"{day.date[:4]}-{day.date[4:6]}-{day.date[6:]} · {condition} {day.rain['rain_mm']:.1f} mm\n"
            f"Sentinel-2 TCI 원본 · 장면 구름 {m['scene_cloud_pct']:.2f}% · ROI 가림 {m['roi_obscured_pct']:.1f}%",
            fontsize=14, color=ink, pad=11,
        )
        ax.set_xticks([]); ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(True); spine.set_color(frame); spine.set_linewidth(1.5)
    fig.suptitle("대청호 Sentinel-2 원본 RGB — 맑은 날과 강우일",
                 fontsize=22, fontweight="bold", color=ink, y=0.98)
    fig.text(
        0.5, 0.025,
        "동일 ROI · 동일 화면 크기 · 대비 보정/구름 마스크 오버레이 없음. 오른쪽의 흰 화면이 강우일에 위성이 실제로 받은 구름 영상입니다.",
        ha="center", fontsize=11.5, color="#4B5563",
    )
    fig.subplots_adjust(top=0.87, bottom=0.09, left=0.035, right=0.965, wspace=0.055)
    fig.savefig(output, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def markdown_report(days: list[DayAssets], results: dict) -> str:
    a, b = days
    ra, rb = results[a.date], results[b.date]
    return f"""# 대청호 강우일·비강우일 Sentinel-2–드론 RGB 품질 비교

## 결론

{a.date} 비강우일에는 Sentinel-2가 비교 ROI의 **{ra['sentinel']['roi_usable_pct']:.1f}%**를 유효하게 관측했다.
반면 {b.date}은 보은 ASOS 기준 **{rb['weather']['rain_mm']:.1f} mm**가 내린 강우일이고,
Sentinel-2 ROI의 구름·그림자 가림률이 **{rb['sentinel']['roi_obscured_pct']:.1f}%**여서
유효 관측률은 **{rb['sentinel']['roi_usable_pct']:.1f}%**였다.

같은 날 드론은 강우가 멈춘 뒤 {b.capture.get('kst_start')}~{b.capture.get('kst_end')} KST에 촬영했고,
프레임 재구성률 **{rb['drone']['reconstructed_pct']:.1f}%**, 지도 커버리지
**{rb['drone']['coverage_pct']:.1f}%**를 기록했다. 이는 빗속 비행 결과가 아니라
**강우 후 구름 아래에서 수면을 관측할 수 있다는 차이**다.

## 수치

| 날짜 | 기상 | 일강수 | Sentinel 장면시각 | Sentinel ROI 유효 | Sentinel 가림 | 드론 촬영 | 드론 재구성 | 출력 사각형 채움률 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| {a.date} | 비강우 | {ra['weather']['rain_mm']:.1f} mm | {ra['sentinel']['acquired_kst']} | {ra['sentinel']['roi_usable_pct']:.1f}% | {ra['sentinel']['roi_obscured_pct']:.1f}% | {a.capture.get('kst_start')}~{a.capture.get('kst_end')} | {ra['drone']['reconstructed_pct']:.1f}% | {ra['drone']['coverage_pct']:.1f}% |
| {b.date} | 강우 후 흐림 | {rb['weather']['rain_mm']:.1f} mm | {rb['sentinel']['acquired_kst']} | {rb['sentinel']['roi_usable_pct']:.1f}% | {rb['sentinel']['roi_obscured_pct']:.1f}% | {b.capture.get('kst_start')}~{b.capture.get('kst_end')} | {rb['drone']['reconstructed_pct']:.1f}% | {rb['drone']['coverage_pct']:.1f}% |

## 해석 경계

- Sentinel-2는 광학센서이므로 구름 아래 수면을 복원한 것으로 해석하지 않는다.
- 드론은 강우 중에는 비행하지 않았다. 이 비교는 `강우 후 흐린 조건`의 가용성 비교다.
- Sentinel RGB는 10 m, 이 드론 지도 RGB 산출물은 1 m이다. 동일 화소값 비교가 아니라 관측 가용성과 공간 세부도 비교다.
- 선명도·대비는 장면 내용에도 영향을 받으므로 `results.json`의 보조 진단값만으로 센서 우열을 단정하지 않는다.
- 기상은 회남 현장 강우계가 아니라 인근 보은 ASOS(226) 관측값이다.

## 출처

- 기상청 ASOS 시간자료 API: https://www.data.go.kr/data/15057210/openapi.do
- Sentinel-2 L2A: Element84 Earth Search STAC의 공개 COG
- 드론 RGB/메타: `data/03_derived/algae/<날짜>/map_rgb.tif`, `meta.json`
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clear-date", default="20221019")
    parser.add_argument("--rain-date", default="20230914")
    parser.add_argument("--station", default=STATION)
    parser.add_argument("--size", type=int, default=900, help="긴 변 렌더 화소")
    args = parser.parse_args()
    dates = [args.clear_date, args.rain_date]
    os.makedirs(OUT, exist_ok=True)

    captures = load_capture_times()
    metas, drone_paths = {}, {}
    for date in dates:
        metas[date], drone_paths[date] = drone_meta(date)

    dst_crs, bounds = intersection_bounds([drone_paths[d] for d in dates])
    bbox_wgs84 = transform_bounds(dst_crs, "EPSG:4326", *bounds, densify_pts=21)
    api_key = load_env_value("DATA_GO_KR_KEY")

    days = []
    for date in dates:
        days.append(DayAssets(
            date=date,
            meta=metas[date],
            drone_path=drone_paths[date],
            item=choose_sentinel(date, bbox_wgs84),
            rain=fetch_asos(date, api_key, args.station),
            capture=captures.get(date, {}),
        ))

    transform, width, height = target_geometry(bounds, args.size)
    satellite_rgb, satellite_scl_display, drone_raw, drone_masks = [], [], [], []
    results = {}

    for day in days:
        item = day.item
        visual = item["assets"]["visual"]["href"]
        scl_path = item["assets"]["scl"]["href"]
        sat = read_vrt(visual, dst_crs, transform, width, height, [1, 2, 3])
        sat = np.moveaxis(sat, 0, -1).astype(np.float32)
        if sat.max() > 1:
            sat /= 255.0
        satellite_rgb.append(np.clip(sat, 0, 1))
        scl_native = read_scl_native(scl_path, bounds, dst_crs)
        sm = scl_metrics(scl_native)
        scl_display = read_vrt(scl_path, dst_crs, transform, width, height, 1,
                               Resampling.nearest)[0]
        satellite_scl_display.append(scl_display)

        dr = read_vrt(day.drone_path, dst_crs, transform, width, height, [1, 2, 3, 4])
        drone_raw.append(dr)
        drone_masks.append(dr[3] > 0.5)

        acquired = parse_dt(item["properties"]["datetime"]).astimezone(KST)
        results[day.date] = {
            "weather": {k: v for k, v in day.rain.items() if k != "hourly"},
            "capture": {
                "kst_start": day.capture.get("kst_start"),
                "kst_end": day.capture.get("kst_end"),
                "duration_min": float(day.capture["dur_min"]) if day.capture.get("dur_min") else None,
            },
            "sentinel": {
                "item_id": item["id"],
                "acquired_utc": acquired.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M"),
                "acquired_kst": acquired.strftime("%Y-%m-%d %H:%M"),
                "scene_cloud_pct": round(float(item["properties"].get("eo:cloud_cover", -1)), 2),
                "rgb_gsd_m": 10.0,
                **sm,
            },
            "drone": {
                "frames_used": int(day.meta["frames_used"]),
                "reconstructed_pct": round(float(day.meta["pose"]["reconstructed_ratio"]) * 100, 1),
                "coverage_pct": round(float(day.meta["coverage"]) * 100, 1),
                "map_gsd_m": float(day.meta["map_res_m"]),
                "gps_residual_median_m": float(day.meta["pose"]["gps_residual_median"]),
            },
        }

    drone_rgb = shared_stretch(drone_raw)
    for day, rgb, mask in zip(days, drone_rgb, drone_masks):
        results[day.date]["drone"].update(image_diagnostics(rgb, mask))

    payload = {
        "comparison": {
            "clear_date": args.clear_date,
            "rain_date": args.rain_date,
            "asos_station": args.station,
            "roi_crs": dst_crs,
            "roi_bounds": [round(float(v), 3) for v in bounds],
            "roi_bbox_wgs84": [round(float(v), 7) for v in bbox_wgs84],
            "interpretation": "강우 중 비행이 아니라 강우 후 흐린 조건의 관측 가용성 비교",
        },
        "days": results,
    }
    json_path = os.path.join(OUT, "results.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    csv_path = os.path.join(OUT, "metrics.csv")
    fields = [
        "date", "condition", "rain_mm", "sentinel_acquired_kst", "sentinel_scene_cloud_pct",
        "sentinel_roi_usable_pct", "sentinel_roi_obscured_pct", "sentinel_rgb_gsd_m",
        "drone_capture_kst", "drone_reconstructed_pct", "drone_coverage_pct", "drone_map_gsd_m",
        "drone_sharpness_laplacian_var", "drone_luma_p95_p05",
    ]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for day in days:
            r = results[day.date]
            writer.writerow({
                "date": day.date,
                "condition": "강우일" if r["weather"]["rain_mm"] > 0 else "비강우일",
                "rain_mm": r["weather"]["rain_mm"],
                "sentinel_acquired_kst": r["sentinel"]["acquired_kst"],
                "sentinel_scene_cloud_pct": r["sentinel"]["scene_cloud_pct"],
                "sentinel_roi_usable_pct": r["sentinel"]["roi_usable_pct"],
                "sentinel_roi_obscured_pct": r["sentinel"]["roi_obscured_pct"],
                "sentinel_rgb_gsd_m": r["sentinel"]["rgb_gsd_m"],
                "drone_capture_kst": f"{day.capture.get('kst_start')}~{day.capture.get('kst_end')}",
                "drone_reconstructed_pct": r["drone"]["reconstructed_pct"],
                "drone_coverage_pct": r["drone"]["coverage_pct"],
                "drone_map_gsd_m": r["drone"]["map_gsd_m"],
                "drone_sharpness_laplacian_var": r["drone"]["sharpness_laplacian_var"],
                "drone_luma_p95_p05": r["drone"]["luma_p95_p05"],
            })

    figure_path = os.path.join(OUT, f"비교_{args.clear_date}_{args.rain_date}.png")
    render_figure(days, satellite_rgb, satellite_scl_display, drone_rgb, drone_masks,
                  results, figure_path)
    satellite_path = os.path.join(OUT, f"위성원본_{args.clear_date}_{args.rain_date}.png")
    render_satellite_pair(days, satellite_rgb, results, satellite_path)
    report_path = os.path.join(OUT, "README.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(markdown_report(days, results))

    print(f"완료: {figure_path}")
    print(f"      {satellite_path}")
    print(f"      {csv_path}")
    print(f"      {json_path}")
    print(f"      {report_path}")


if __name__ == "__main__":
    main()
