#!/usr/bin/env python3
"""
All.tif 자동 가공 파이프라인
=============================
드론 정사영상(All.tif, 5밴드 MicaSense)을 받아서
뷰어에 필요한 모든 산출물을 자동 생성합니다.

사용법:
  python3 process_alltif.py <All.tif 경로> [--out <출력폴더>]

생성물:
  - rgb_tiles/     : z/x/y.png (줌 13~19, 256px 타일)
  - band1_blue.png ~ band5_nir.png  : 밴드별 그레이스케일
  - honam_chla.png : 회남 녹조지수 알고리즘 적용 결과
  - report2019_chla.png : 2019 보고서 NDCI-Chl-a 알고리즘 결과
  - metadata.json  : 좌표·날짜·밴드·레이어 목록
"""

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_bounds
from PIL import Image

# ── 밴드 규약 (MicaSense 5밴드, 1-base) ──
BAND_NAMES = {1: "blue", 2: "green", 3: "red", 4: "rededge", 5: "nir"}
TILE_SIZE = 256
MIN_ZOOM = 13
MAX_ZOOM = 19
NDWI_THRESHOLD = 0.0  # NDWI > 0 → 수체


# ============================================================
# 0. 수체 마스크 (NDWI)
# ============================================================

def compute_water_mask(src, nodata):
    """NDWI = (Green - NIR) / (Green + NIR), > 0 → 수체 픽셀"""
    green = src.read(2).astype(np.float64)
    nir = src.read(5).astype(np.float64)

    valid = np.ones(green.shape, dtype=bool)
    if nodata is not None:
        valid &= (green != nodata) & (nir != nodata)
    valid &= np.isfinite(green) & np.isfinite(nir) & (green > -1000) & (nir > -1000)

    eps = 1e-10
    ndwi = np.where(valid, (green - nir) / (green + nir + eps), -1)
    water = valid & (ndwi > NDWI_THRESHOLD)

    # boundary.tif가 같은 폴더에 있으면 추가 마스킹
    # boundary.tif 규약: 0=하천 내부(분석 영역), 65535=외부
    tif_dir = Path(src.name).parent
    boundary_path = tif_dir / "boundary.tif"
    if boundary_path.exists():
        try:
            with rasterio.open(str(boundary_path)) as bsrc:
                bdata = bsrc.read(1)
                if bdata.shape == water.shape:
                    water &= (bdata == 0)
                    print(f"  boundary.tif 적용됨 (0=하천내부)")
        except Exception:
            pass

    water_pct = np.sum(water) / max(1, np.sum(valid)) * 100
    print(f"  수체 마스크: {np.sum(water):,}px / {np.sum(valid):,}px ({water_pct:.1f}%)")
    return water, ndwi


# ============================================================
# 1. 유틸리티
# ============================================================

def lat_lon_to_tile(lat, lon, zoom):
    """위경도 → 타일 x, y (슬리피맵 규약)"""
    n = 2 ** zoom
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) / 2.0 * n)
    return x, y


def tile_bounds(x, y, zoom):
    """타일 x,y,z → (west, south, east, north) 위경도"""
    n = 2 ** zoom
    west = x / n * 360.0 - 180.0
    east = (x + 1) / n * 360.0 - 180.0
    north_rad = math.atan(math.sinh(math.pi * (1 - 2 * y / n)))
    south_rad = math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / n)))
    north = math.degrees(north_rad)
    south = math.degrees(south_rad)
    return west, south, east, north


def percentile_stretch(arr, lo=2, hi=98):
    """2-98% 리니어 스트레치 → 0~255 uint8"""
    valid = arr[np.isfinite(arr) & (arr > -1000)]
    if len(valid) == 0:
        return np.zeros(arr.shape, dtype=np.uint8)
    vmin, vmax = np.percentile(valid, [lo, hi])
    if vmax <= vmin:
        vmax = vmin + 1e-6
    stretched = (arr - vmin) / (vmax - vmin) * 255.0
    return np.clip(stretched, 0, 255).astype(np.uint8)


def make_alpha_mask(band_data, nodata):
    """nodata 영역 → 투명 마스크 (0=투명, 255=불투명)"""
    if nodata is not None:
        return np.where(band_data == nodata, 0, 255).astype(np.uint8)
    return np.where(np.isfinite(band_data) & (band_data > -1000), 255, 0).astype(np.uint8)


# ============================================================
# 2. 밴드별 그레이스케일 PNG
# ============================================================

def generate_band_images(src, out_dir, nodata):
    """5밴드 각각 → 그레이스케일 PNG (2-98% 스트레치, RGBA)"""
    print("[밴드 이미지 생성]")
    h, w = src.height, src.width
    for b in range(1, 6):
        data = src.read(b).astype(np.float32)
        alpha = make_alpha_mask(data, nodata)
        gray = percentile_stretch(data)
        rgba = np.stack([gray, gray, gray, alpha], axis=-1)
        img = Image.fromarray(rgba)
        fname = f"band{b}_{BAND_NAMES[b]}.png"
        img.save(out_dir / fname, "PNG")
        print(f"  {fname} ({w}x{h})")


# ============================================================
# 3. RGB 타일 생성
# ============================================================

def generate_rgb_tiles(src, out_dir, nodata):
    """All.tif 밴드 3(R), 2(G), 1(B) → 슬리피맵 타일 z/x/y.png"""
    print("[RGB 타일 생성]")
    tiles_dir = out_dir / "rgb_tiles"
    tiles_dir.mkdir(exist_ok=True)

    bounds = src.bounds
    h, w = src.height, src.width

    red = src.read(3).astype(np.float32)
    green = src.read(2).astype(np.float32)
    blue = src.read(1).astype(np.float32)

    r8 = percentile_stretch(red)
    g8 = percentile_stretch(green)
    b8 = percentile_stretch(blue)
    alpha = make_alpha_mask(red, nodata) & make_alpha_mask(green, nodata) & make_alpha_mask(blue, nodata)

    total_tiles = 0
    for z in range(MIN_ZOOM, MAX_ZOOM + 1):
        x_min, y_min = lat_lon_to_tile(bounds.top, bounds.left, z)
        x_max, y_max = lat_lon_to_tile(bounds.bottom, bounds.right, z)
        if x_min > x_max:
            x_min, x_max = x_max, x_min
        if y_min > y_max:
            y_min, y_max = y_max, y_min

        for tx in range(x_min, x_max + 1):
            tile_col_dir = tiles_dir / str(z) / str(tx)
            tile_col_dir.mkdir(parents=True, exist_ok=True)
            for ty in range(y_min, y_max + 1):
                tw, ts, te, tn = tile_bounds(tx, ty, z)

                col_start = (tw - bounds.left) / (bounds.right - bounds.left) * w
                col_end = (te - bounds.left) / (bounds.right - bounds.left) * w
                row_start = (bounds.top - tn) / (bounds.top - bounds.bottom) * h
                row_end = (bounds.top - ts) / (bounds.top - bounds.bottom) * h

                cs = max(0, int(col_start))
                ce = min(w, int(col_end))
                rs = max(0, int(row_start))
                re_ = min(h, int(row_end))

                if ce <= cs or re_ <= rs:
                    continue

                tile_r = r8[rs:re_, cs:ce]
                tile_g = g8[rs:re_, cs:ce]
                tile_b = b8[rs:re_, cs:ce]
                tile_a = alpha[rs:re_, cs:ce]

                if np.sum(tile_a > 0) == 0:
                    continue

                tile_rgba = np.stack([tile_r, tile_g, tile_b, tile_a], axis=-1)
                img = Image.fromarray(tile_rgba)

                out_w = max(1, int(round((ce - cs) / max(1, re_ - rs) * TILE_SIZE))) if (re_ - rs) > (ce - cs) else TILE_SIZE
                out_h = max(1, int(round((re_ - rs) / max(1, ce - cs) * TILE_SIZE))) if (ce - cs) > (re_ - rs) else TILE_SIZE

                canvas = Image.new("RGBA", (TILE_SIZE, TILE_SIZE), (0, 0, 0, 0))

                # 타일 내에서 영상이 차지하는 영역 계산
                px_per_tile_x = (bounds.right - bounds.left) / w
                px_per_tile_y = (bounds.top - bounds.bottom) / h
                tile_w_deg = te - tw
                tile_h_deg = tn - ts

                paste_x = int(max(0, (bounds.left - tw) / tile_w_deg) * TILE_SIZE) if tw < bounds.left else 0
                paste_y = int(max(0, (tn - bounds.top) / tile_h_deg) * TILE_SIZE) if tn > bounds.top else 0

                target_w = int((ce - cs) / w * (bounds.right - bounds.left) / tile_w_deg * TILE_SIZE)
                target_h = int((re_ - rs) / h * (bounds.top - bounds.bottom) / tile_h_deg * TILE_SIZE)
                target_w = max(1, min(TILE_SIZE - paste_x, target_w))
                target_h = max(1, min(TILE_SIZE - paste_y, target_h))

                img_resized = img.resize((target_w, target_h), Image.LANCZOS)
                canvas.paste(img_resized, (paste_x, paste_y))
                canvas.save(str(tile_col_dir / f"{ty}.png"), "PNG")
                total_tiles += 1

        print(f"  줌 {z}: {x_max - x_min + 1}×{y_max - y_min + 1} = {(x_max-x_min+1)*(y_max-y_min+1)} 타일")

    print(f"  총 {total_tiles}개 타일 생성")


# ============================================================
# 4. 회남 녹조지수 알고리즘
# ============================================================

def apply_honam_algorithm(src, out_dir, nodata, water_mask):
    """
    회남 13항 exponential 회귀 (수체 마스크 적용):
    Chl-a = e^(102.948 + (-24.4753)*log(blue) + (-90.6903)*log(green) + 57.8104*log(red)
             + 2.722*log(rededge) + 54.183*log(nir)
             + 49.9631*NDVI + 4.8174*NDVIre + (-116.6939)*GNDVI
             + (-4.8862)*(nir/green) + (-76.5456)*((nir-blue)/(nir+blue))
             + (-139.2102)*(blue/(blue+red+green+nir))
             + (-299.3518)*(red/(blue+red+green+nir))
             + 28.6047*(green/(blue+red+green+nir)))
    """
    print("[회남 녹조지수 알고리즘 적용]")
    blue = src.read(1).astype(np.float64)
    green = src.read(2).astype(np.float64)
    red = src.read(3).astype(np.float64)
    rededge = src.read(4).astype(np.float64)
    nir = src.read(5).astype(np.float64)

    valid = water_mask & (blue > 0) & (green > 0) & (red > 0) & (rededge > 0) & (nir > 0)
    if nodata is not None:
        valid &= (blue != nodata) & (green != nodata) & (red != nodata) & (rededge != nodata) & (nir != nodata)

    eps = 1e-10
    blue_s = np.where(valid, blue, eps)
    green_s = np.where(valid, green, eps)
    red_s = np.where(valid, red, eps)
    rededge_s = np.where(valid, rededge, eps)
    nir_s = np.where(valid, nir, eps)

    ndvi = (nir_s - red_s) / (nir_s + red_s + eps)
    ndvi_re = (nir_s - rededge_s) / (nir_s + rededge_s + eps)
    gndvi = (nir_s - green_s) / (nir_s + green_s + eps)
    nir_blue = (nir_s - blue_s) / (nir_s + blue_s + eps)
    band_sum = blue_s + red_s + green_s + nir_s + eps

    log_val = (102.948
               + (-24.4753) * np.log(blue_s)
               + (-90.6903) * np.log(green_s)
               + 57.8104 * np.log(red_s)
               + 2.722 * np.log(rededge_s)
               + 54.183 * np.log(nir_s)
               + 49.9631 * ndvi
               + 4.8174 * ndvi_re
               + (-116.6939) * gndvi
               + (-4.8862) * (nir_s / (green_s + eps))
               + (-76.5456) * nir_blue
               + (-139.2102) * (blue_s / band_sum)
               + (-299.3518) * (red_s / band_sum)
               + 28.6047 * (green_s / band_sum))

    log_val = np.clip(log_val, -50, 50)
    chla = np.exp(log_val)
    chla = np.where(valid, chla, np.nan)

    _save_chla_overlay(chla, valid, out_dir / "honam_chla.png", "회남")


def apply_2019_report_algorithm(src, out_dir, nodata, water_mask):
    """
    2019 보고서 Chl-a 알고리즘 (NDCI 기반 선형 회귀, 수체 마스크 적용)
    NDCI = (RedEdge - Red) / (RedEdge + Red)
    Chl-a = a * NDCI + b
    선행연구(최은영 2021) R²=0.86 기준, NDCI 선형 근사:
    Chl-a ≈ 117.4 * NDCI + 16.84
    """
    print("[2019 보고서 NDCI-Chl-a 알고리즘 적용]")
    red = src.read(3).astype(np.float64)
    rededge = src.read(4).astype(np.float64)

    valid = water_mask & (red > 0) & (rededge > 0)
    if nodata is not None:
        valid &= (red != nodata) & (rededge != nodata)

    eps = 1e-10
    ndci = (rededge - red) / (rededge + red + eps)
    ndci = np.where(valid, ndci, np.nan)

    chla = 117.4 * ndci + 16.84
    chla = np.where(valid & (chla > 0), chla, np.nan)

    _save_chla_overlay(chla, valid, out_dir / "report2019_chla.png", "2019보고서")


def _save_chla_overlay(chla, valid_mask, fpath, label):
    """Chl-a 배열 → 컬러맵 RGBA PNG 저장"""
    h, w = chla.shape

    chla_clipped = np.clip(np.nan_to_num(chla, nan=0), 0, 200)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)

    for i, (lo, hi, color) in enumerate([
        (0,   5,   (0, 100, 255)),     # 파랑 — 매우 낮음
        (5,   10,  (0, 200, 200)),     # 청록 — 낮음
        (10,  15,  (0, 255, 100)),     # 초록 — 보통
        (15,  25,  (255, 255, 0)),     # 노랑 — 관심
        (25,  50,  (255, 165, 0)),     # 주황 — 경계
        (50,  100, (255, 50, 0)),      # 빨강 — 위험
        (100, 200, (180, 0, 180)),     # 보라 — 매우위험
    ]):
        mask = valid_mask & (chla_clipped >= lo) & (chla_clipped < hi)
        rgba[mask, 0] = color[0]
        rgba[mask, 1] = color[1]
        rgba[mask, 2] = color[2]
        rgba[mask, 3] = 200

    # 200 이상
    mask200 = valid_mask & (chla_clipped >= 200)
    rgba[mask200] = [128, 0, 128, 220]

    img = Image.fromarray(rgba)
    img.save(str(fpath), "PNG")
    valid_chla = chla[valid_mask & np.isfinite(chla)]
    if len(valid_chla) > 0:
        print(f"  {label}: min={valid_chla.min():.1f}, median={np.median(valid_chla):.1f}, max={valid_chla.max():.1f} µg/L")
    print(f"  → {fpath.name}")


# ============================================================
# 5. metadata.json 생성
# ============================================================

def generate_metadata(src, out_dir, tif_path, date_str):
    """좌표·날짜·레이어 목록을 JSON으로 저장"""
    print("[메타데이터 생성]")
    bounds = src.bounds
    center_lat = (bounds.top + bounds.bottom) / 2
    center_lon = (bounds.left + bounds.right) / 2

    layers = []
    for f in sorted(out_dir.iterdir()):
        if f.is_dir() and f.name.endswith("_tiles"):
            layers.append({"type": "tiles", "name": f.name.replace("_tiles", ""), "path": f.name})
        elif f.suffix == ".png" and f.name.startswith("band"):
            layers.append({"type": "overlay", "name": f.stem, "path": f.name})
        elif f.suffix == ".png" and "chla" in f.name:
            layers.append({"type": "overlay", "name": f.stem, "path": f.name, "algorithm": True})

    meta = {
        "date": date_str,
        "source": tif_path.name,
        "crs": str(src.crs),
        "bounds": {
            "south": bounds.bottom,
            "west": bounds.left,
            "north": bounds.top,
            "east": bounds.right,
        },
        "center": [center_lat, center_lon],
        "size": {"width": src.width, "height": src.height},
        "bands": BAND_NAMES,
        "layers": layers,
    }

    meta_path = out_dir / "metadata.json"
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"  → {meta_path.name}")


# ============================================================
# 6. 날짜 추출
# ============================================================

def extract_date(tif_path):
    """폴더명이나 파일명에서 YYYYMMDD 또는 YYYY-MM-DD 추출"""
    for part in reversed(tif_path.parts):
        m = re.search(r'(\d{4})[-_]?(\d{2})[-_]?(\d{2})', part)
        if m:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return "unknown"


# ============================================================
# MAIN
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="All.tif → 뷰어 산출물 자동 생성")
    parser.add_argument("tif", help="All.tif 경로")
    parser.add_argument("--out", help="출력 폴더 (기본: 뷰어_<날짜>/)", default=None)
    parser.add_argument("--skip-tiles", action="store_true", help="타일 생성 생략 (빠른 테스트용)")
    args = parser.parse_args()

    tif_path = Path(args.tif).resolve()
    if not tif_path.exists():
        print(f"오류: {tif_path} 파일이 없습니다.")
        sys.exit(1)

    date_str = extract_date(tif_path)
    print(f"=== All.tif 가공 파이프라인 ===")
    print(f"입력: {tif_path}")
    print(f"날짜: {date_str}")

    if args.out:
        out_dir = Path(args.out).resolve()
    else:
        out_dir = tif_path.parent.parent / f"뷰어_{date_str}"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"출력: {out_dir}\n")

    with rasterio.open(str(tif_path)) as src:
        if src.count < 5:
            print(f"오류: 5밴드 필요, {src.count}밴드 감지됨")
            sys.exit(1)

        nodata = src.nodata
        print(f"영상: {src.width}×{src.height}, {src.count}밴드, CRS={src.crs}, nodata={nodata}")
        print(f"범위: {src.bounds}\n")

        # ① 수체 마스크 (NDWI + boundary.tif)
        water_mask, ndwi = compute_water_mask(src, nodata)
        print()

        # ② 밴드별 그레이스케일
        generate_band_images(src, out_dir, nodata)
        print()

        # ③ RGB 타일
        if not args.skip_tiles:
            generate_rgb_tiles(src, out_dir, nodata)
            print()
        else:
            print("[RGB 타일 생략 (--skip-tiles)]\n")

        # ④ 회남 녹조지수 알고리즘 (수체만)
        apply_honam_algorithm(src, out_dir, nodata, water_mask)
        print()

        # ⑤ 2019 보고서 NDCI-Chl-a 알고리즘 (수체만)
        apply_2019_report_algorithm(src, out_dir, nodata, water_mask)
        print()

        # ⑥ 수체 마스크 PNG 저장
        water_img = np.zeros((*water_mask.shape, 4), dtype=np.uint8)
        water_img[water_mask, :] = [0, 120, 255, 160]
        Image.fromarray(water_img).save(str(out_dir / "water_mask.png"), "PNG")
        print(f"[수체 마스크] → water_mask.png\n")

        # ⑦ 메타데이터
        generate_metadata(src, out_dir, tif_path, date_str)

    print(f"\n=== 완료 ===")
    print(f"출력 폴더: {out_dir}")
    print(f"뷰어 HTML에서 metadata.json을 읽어 자동으로 레이어를 등록합니다.")


if __name__ == "__main__":
    main()
