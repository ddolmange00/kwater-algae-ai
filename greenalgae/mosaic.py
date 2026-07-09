# -*- coding: utf-8 -*-
"""raw 낱장 예측을 겹침 기반으로 이어붙이는 2D 모자이크(스티칭).

정사영상(All.tif)에 의존하지 않고, **낱장 프레임의 겹침을 픽셀로 정합**해 전체 맵을 만든다.
- GPS(EXIF)로 프레임의 대략 위치·이웃을 잡고(캔버스 좌표계, GSD 기준),
- 겹치는 프레임끼리 ORB 특징점 매칭으로 상대 변환(회전+평행이동+스케일)을 구해 정밀 정합,
- 녹조지수/물마스크를 페더(코사인) 가중으로 블렌딩.

프레임 GPS는 EXIF에 이름키('GPSLatitude'…)로 저장돼 있고, 회전(yaw) 메타데이터는 불확실 →
회전은 특징점 매칭으로 직접 추정한다(메타데이터 불필요).
"""
import glob
import math
import os

import numpy as np


# ────────────────────────── GPS / 좌표 ──────────────────────────
def _dms(t):
    return t[0] / t[1] + t[2] / t[3] / 60 + t[4] / t[5] / 3600


def read_gps(tif_path):
    """MicaSense tif EXIF에서 (lat, lon, alt). 없으면 None."""
    import tifffile
    with tifffile.TiffFile(tif_path) as t:
        tg = t.pages[0].tags
        if "GPSTag" not in tg:
            return None
        g = dict(tg["GPSTag"].value)
    if "GPSLatitude" not in g or "GPSLongitude" not in g:
        return None
    lat = _dms(g["GPSLatitude"]); lon = _dms(g["GPSLongitude"])
    alt = g["GPSAltitude"][0] / g["GPSAltitude"][1] if "GPSAltitude" in g else 0.0
    return lat, lon, alt


def collect_frames(green_dir, bounds=None):
    """Green 폴더의 프레임 목록 → [(cid, lat, lon, alt)]. bounds=(latmin,latmax,lonmin,lonmax) 필터."""
    out = []
    for p in sorted(glob.glob(os.path.join(green_dir, "IMG_*_2.tif"))):
        cid = os.path.basename(p).split("_")[1]
        g = read_gps(p)
        if g is None:
            continue
        lat, lon, alt = g
        if bounds and not (bounds[0] < lat < bounds[1] and bounds[2] < lon < bounds[3]):
            continue
        out.append((cid, lat, lon, alt))
    return out


def local_xy(frames, gsd):
    """(lat,lon) → 캔버스 픽셀 중심 좌표. 반환: centers (N,2) px, gsd, (lat0,lon0)."""
    lat = np.array([f[1] for f in frames]); lon = np.array([f[2] for f in frames])
    lat0, lon0 = lat.min(), lon.min()
    mlat = (lat - lat0) * 111000.0
    mlon = (lon - lon0) * (111000.0 * math.cos(math.radians(lat0)))
    cx = mlon / gsd
    cy = (mlat.max() - mlat) / gsd     # 북쪽이 위(y 아래로 증가)
    return np.c_[cx, cy], (lat0, lon0)


def neighbor_graph(centers, radius_px):
    """겹치는 이웃 인덱스 목록."""
    N = len(centers); nb = [[] for _ in range(N)]
    for i in range(N):
        d = np.hypot(centers[:, 0] - centers[i, 0], centers[:, 1] - centers[i, 1])
        for j in np.where((d < radius_px) & (d > 0))[0]:
            nb[i].append(int(j))
    return nb


# ────────────────────────── 프레임 영상 ──────────────────────────
def frame_gray(npz_path, cal=None):
    """특징점 매칭용 그레이스케일(대비 강조). npz의 밴드에서 생성."""
    import numpy as np
    d = np.load(npz_path)
    x = d["x"].astype(np.float32); cal = d["cal"].astype(np.float32)
    # 경량보정 후 Green 밴드(대비 좋음)
    g = (x[1] - cal[1, 0]) / max(cal[1, 1], 1e-6)
    lo, hi = np.percentile(g, [2, 98])
    g = np.clip((g - lo) / max(hi - lo, 1e-6), 0, 1)
    return (g * 255).astype(np.uint8)


def feather_weight(h, w, edge=0.15):
    """프레임 경계로 갈수록 0에 수렴하는 코사인 가중(블렌딩용)."""
    ry = np.ones(h, np.float32); rx = np.ones(w, np.float32)
    ey = max(1, int(h * edge)); ex = max(1, int(w * edge))
    ry[:ey] = 0.5 - 0.5 * np.cos(np.pi * np.arange(ey) / ey); ry[-ey:] = ry[:ey][::-1]
    rx[:ex] = 0.5 - 0.5 * np.cos(np.pi * np.arange(ex) / ex); rx[-ex:] = rx[:ex][::-1]
    return np.outer(ry, rx)


# ────────────────────────── 특징점 상대 변환 ──────────────────────────
def relative_transform(grayA, grayB, orb=None, min_matches=12):
    """B를 A 좌표계로 보내는 2x3 유사변환(회전+스케일+평행이동). 실패 시 None.

    grayA: 이미 배치된 기준, grayB: 새 프레임. 반환 M: A ≈ M·B.
    """
    import cv2
    if orb is None:
        orb = cv2.ORB_create(3000)
    ka, da = orb.detectAndCompute(grayA, None)
    kb, db = orb.detectAndCompute(grayB, None)
    if da is None or db is None or len(ka) < min_matches or len(kb) < min_matches:
        return None, 0
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    knn = bf.knnMatch(db, da, k=2)
    good = [m for m, n in knn if m.distance < 0.75 * n.distance]
    if len(good) < min_matches:
        return None, len(good)
    ptsB = np.float32([kb[m.queryIdx].pt for m in good])
    ptsA = np.float32([ka[m.trainIdx].pt for m in good])
    M, inl = cv2.estimateAffinePartial2D(ptsB, ptsA, method=cv2.RANSAC,
                                         ransacReprojThreshold=4.0)
    if M is None:
        return None, len(good)
    return M, int(inl.sum()) if inl is not None else 0


def compose(M_ab, M_bc):
    """2x3 affine 합성: A←B (M_ab) 와 B←C (M_bc) → A←C."""
    A = np.vstack([M_ab, [0, 0, 1]]); B = np.vstack([M_bc, [0, 0, 1]])
    return (A @ B)[:2]
