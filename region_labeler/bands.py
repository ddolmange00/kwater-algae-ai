#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""bands.py — 드론 5밴드 낱장 프레임 처리 primitive (자립형).

MicaSense 원본 프레임(IMG_<cid>_1~5.tif)을 방사보정·밴드정렬해서
RGB 표시본 / NDWI 물마스크 초안 / NDCI 지수를 만든다.
(프로젝트 scripts/ 에서 검증된 로직을 이 도구 안에 벤더링 — 폴더만 받아도 실행되게)

밴드 파일번호 규약(카메라 native): _1=Blue _2=Green _3=Red _4=NIR _5=RedEdge
"""
import os
import re
import glob
import warnings

import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning
warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)
from PIL import Image
from skimage.registration import phase_cross_correlation
from skimage.morphology import remove_small_objects, remove_small_holes
from scipy.ndimage import shift as nd_shift

# ── 규약 ──
SUF = {"Blue": "1", "Green": "2", "Red": "3", "Nir": "4", "Rededge": "5"}
ORDER = ["Blue", "Green", "Red", "Rededge", "Nir"]
NDWI_THR = 0.0
DEFAULT_BLACKLEVEL = 4800.0         # MicaSense 기본값(태그 없을 때 폴백)
EDIT_WATER, EDIT_LAND = 2, 1        # build_frame 초안 마스크값(내부용)


def _num(v):
    """rasterio EXIF 문자열('(0.0012375)' / '200')에서 숫자만 뽑기."""
    if v is None:
        return None
    m = re.search(r"-?\d+\.?\d*", str(v))
    return float(m.group()) if m else None


def _blacklevel(path):
    """BlackLevel: TIFF 태그 50714(DNG BlackLevel) 우선, 없으면 기본값."""
    try:
        with Image.open(path) as im:
            bl = im.tag_v2.get(50714)
        if bl is not None:
            arr = np.array(bl, dtype=np.float64).ravel()
            if arr.size:
                return float(arr.mean())
    except Exception:
        pass
    return DEFAULT_BLACKLEVEL


def load_rad_flat(date_dir, cid, band):
    """한 밴드(플랫 폴더의 IMG_<cid>_<N>.tif)를 방사보정한 radiance 로 반환. 없으면 None."""
    p = os.path.join(date_dir, f"IMG_{cid}_{SUF[band]}.tif")
    if not os.path.exists(p):
        return None
    with rasterio.open(p) as s:
        dn = s.read(1).astype(np.float64)
        ex = s.tags(ns="EXIF")
    et = _num(ex.get("EXIF_ExposureTime"))
    iso = _num(ex.get("EXIF_ISOSpeed")) or 100.0
    bl = _blacklevel(p)
    if not et or et <= 0:
        et = 1.0
    return (dn - bl) / (et * (iso / 100.0))


def _align(src, ref):
    """MicaSense는 밴드마다 렌즈가 달라 수십 px 어긋남 → Green 기준으로 위치이동 추정 후 정렬.
    (안 하면 R·G·B를 겹칠 때 경계에 무지개 색수차가 생김.)"""
    try:
        s, _, _ = phase_cross_correlation(ref, src, upsample_factor=10)
        return nd_shift(src, s, order=1, mode="nearest")
    except Exception:
        return src


def _stretch(x, lo=2, hi=98):
    """표시용 2~98퍼센타일 스트레치 → 0~1 float."""
    a, b = np.nanpercentile(x, lo), np.nanpercentile(x, hi)
    if not np.isfinite(a) or not np.isfinite(b) or b <= a:
        return np.zeros_like(x, dtype=np.float32)
    return np.clip((x - a) / (b - a), 0, 1).astype(np.float32)


def build_frame(date_dir, cid):
    """한 캡처 → (rgb[HxWx3 0~1], 초안마스크[HxW EDIT_WATER/EDIT_LAND], ndwi). 밴드 결손이면 None.
    밴드 정렬 후 RGB·NDWI 계산, NDWI 물마스크는 작은 얼룩 정리(형태학)."""
    rad = {b: load_rad_flat(date_dir, cid, b) for b in ORDER}
    if any(v is None for v in rad.values()):
        return None
    G = rad["Green"]                    # 정렬 기준(이동 0)
    R = _align(rad["Red"], G)
    B = _align(rad["Blue"], G)
    NIR = _align(rad["Nir"], G)

    with np.errstate(divide="ignore", invalid="ignore"):
        ndwi = np.where((G + NIR) != 0, (G - NIR) / (G + NIR), -1.0)
    water = ndwi > NDWI_THR
    water = remove_small_objects(water, max_size=300)   # 300px 이하 물점 제거
    water = remove_small_holes(water, max_size=300)     # 300px 이하 구멍 메움

    rgb = np.dstack([_stretch(R), _stretch(G), _stretch(B)])
    mask = np.where(water, EDIT_WATER, EDIT_LAND).astype(np.uint8)
    return rgb, mask, ndwi


def list_cids(date_dir):
    """플랫 폴더에서 캡처 id 목록 (Blue=_1.tif 기준)."""
    n = SUF["Blue"]
    return sorted(os.path.basename(f).split("_")[1]
                  for f in glob.glob(os.path.join(date_dir, f"IMG_*_{n}.tif")))
