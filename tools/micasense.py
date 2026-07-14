# -*- coding: utf-8 -*-
"""MicaSense RedEdge-M 메타데이터 · 방사보정 · 반사율 변환.

⚠️ **수식이 등장하는 곳이다.** `tools/` 밖으로 나가면 안 된다 (docs/DESIGN.md §0).

raw TIFF 한 장에는 보정에 필요한 게 전부 들어있다:

    EXIF   ExposureTime · ISOSpeed · BlackLevel · DateTimeOriginal · GPSAltitude
    XMP    Camera:RadiometricCalibration  (a1, a2, a3)
           Camera:VignettingCenter        (cx, cy)
           Camera:VignettingPolynomial    (6차 다항식)
           Camera:BandName · CentralWavelength
           Camera:Irradiance              ★ DLS 일사센서 — 패널 없이 반사율 변환이 된다

반사율 변환 (MicaSense 표준):

    V   = 1 / poly(r)                        비네팅 보정   (r = 렌즈 중심으로부터 거리)
    Rg  = 1 / (1 + a2·y/te − a3·y)           행 그래디언트 (롤링셔터 보정)
    L   = V · Rg · (DN − BlackLevel)/2^16 · a1 / (gain · te)      radiance
    ρ   = π · L / E                                              reflectance  (E = DLS 일사)

**DLS 를 쓰면 촬영일 간 조도 차이가 보정된다.** 날짜 단위 교차검증(docs/DESIGN.md §7)에 필수다.
캘리브레이션 패널은 더 정확하지만, DLS 만으로도 파이프라인이 막히지 않는다.

⚠️ **미구현: DLS 틸트/태양각 보정.** 지금은 DLS 값을 그대로 쓴다 (수평 일사로 근사).
   드론이 크게 기울어진 프레임에서는 오차가 생긴다. 개선 여지.
"""
import math
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import tifffile

# 파일명 접미사 → 밴드. 모델 입력 채널 순서는 파장 순이다 (docs/DATA.md).
BAND_SUFFIX = {"Blue": "1", "Green": "2", "Red": "3", "Nir": "4", "Rededge": "5"}
BAND_ORDER = ["Blue", "Green", "Red", "Rededge", "Nir"]      # [B, G, R, RedEdge, NIR]
BAND_DIRS = ["Blue", "Green", "Red", "Nir", "Rededge"]       # 원본 폴더 이름


def _ratio(v) -> float:
    try:
        return float(v[0]) / float(v[1])
    except Exception:
        return float(v)


def _xmp_seq(xmp: str, name: str) -> List[float]:
    """<Camera:Name><rdf:Seq><rdf:li>..</rdf:li>..</rdf:Seq></Camera:Name> → [float]"""
    m = re.search(rf"<{name}>(.*?)</{name}>", xmp, re.S)
    if not m:
        return []
    return [float(x) for x in re.findall(r"<rdf:li>\s*([-\d.eE+]+)\s*</rdf:li>", m.group(1))]


def _xmp_val(xmp: str, name: str) -> Optional[float]:
    """엘리먼트 또는 어트리뷰트 형태의 스칼라."""
    m = re.search(rf"<{name}>\s*([-\d.eE+]+)\s*</{name}>", xmp)
    if not m:
        m = re.search(rf'{name}="\s*([-\d.eE+]+)\s*"', xmp)
    return float(m.group(1)) if m else None


@dataclass
class Meta:
    """한 밴드 TIFF 의 보정 메타."""
    dn: np.ndarray                 # (H, W) uint16 raw
    black: float
    exposure: float                # s
    gain: float                    # ISO/100
    a1: float
    a2: float
    a3: float
    vig_center: Tuple[float, float]
    vig_poly: List[float]
    irradiance: Optional[float]    # DLS. None 이면 반사율 변환 불가
    band: str
    wavelength: float
    datetime: str
    altitude: float                # GPS 고도 (m). 패널 프레임 제외에 쓴다


def read_band(path: str) -> Meta:
    with tifffile.TiffFile(path) as t:
        pg = t.pages[0]
        dn = pg.asarray()
        tags = pg.tags
        ex = dict(tags["ExifTag"].value) if "ExifTag" in tags else {}

        black = float(np.mean(tags["BlackLevel"].value)) if "BlackLevel" in tags else 0.0
        exposure = _ratio(ex.get("ExposureTime", 1.0))
        gain = float(ex.get("ISOSpeed", 100)) / 100.0
        dt = str(ex.get("DateTimeOriginal", ""))

        alt = float("nan")
        if "GPSTag" in tags:
            g = dict(tags["GPSTag"].value)
            if "GPSAltitude" in g:
                alt = _ratio(g["GPSAltitude"])

        xmp = tags["XMP"].value if "XMP" in tags else b""
        xmp = xmp.decode("utf-8", "ignore") if isinstance(xmp, bytes) else str(xmp)

        # ⚠️ 네임스페이스가 Camera: 가 아니라 MicaSense: 다. 틀리면 a1=0 → radiance 가 전부 0이 된다.
        rad = _xmp_seq(xmp, "MicaSense:RadiometricCalibration")
        a1, a2, a3 = (rad + [0.0, 0.0, 0.0])[:3]
        vc = _xmp_seq(xmp, "Camera:VignettingCenter")
        vp = _xmp_seq(xmp, "Camera:VignettingPolynomial")

        # DLS:HorizontalIrradiance 는 카메라가 **틸트(자세)를 이미 보정한** 수평 일사값이다.
        # 드론이 기울어진 프레임에서도 맞으므로 이걸 1순위로 쓴다.
        irr = _xmp_val(xmp, "DLS:HorizontalIrradiance")
        for alt_name in ("Camera:Irradiance", "DLS:SpectralIrradiance"):
            if irr is None:
                irr = _xmp_val(xmp, alt_name)
        band = re.search(r"<Camera:BandName>(.*?)</Camera:BandName>", xmp)
        wl = _xmp_val(xmp, "Camera:CentralWavelength")

    return Meta(dn=dn, black=black, exposure=exposure, gain=gain,
                a1=a1, a2=a2, a3=a3,
                vig_center=(vc[0], vc[1]) if len(vc) >= 2 else (dn.shape[1] / 2, dn.shape[0] / 2),
                vig_poly=vp, irradiance=(irr if irr and irr > 0 else None),
                band=band.group(1) if band else "?", wavelength=wl or 0.0,
                datetime=dt, altitude=alt)


def _vignette(m: Meta, H: int, W: int) -> np.ndarray:
    if not m.vig_poly:
        return np.ones((H, W), np.float64)
    cx, cy = m.vig_center
    xs = np.arange(W, dtype=np.float64)[None, :] - cx
    ys = np.arange(H, dtype=np.float64)[:, None] - cy
    r = np.hypot(xs, ys)
    poly = np.array(m.vig_poly[::-1] + [1.0], np.float64)   # polyval 은 고차부터
    return 1.0 / np.polyval(poly, r)


def radiance(m: Meta) -> np.ndarray:
    """DN → radiance. 비네팅 · 행 그래디언트 · 노출 · ISO 를 모두 보정한다."""
    H, W = m.dn.shape
    dn_max = float(2 ** 16)
    V = _vignette(m, H, W)
    y = np.arange(H, dtype=np.float64)[:, None]
    Rg = 1.0 / (1.0 + m.a2 * y / max(m.exposure, 1e-12) - m.a3 * y)

    L = V * Rg * (m.dn.astype(np.float64) - m.black)
    np.maximum(L, 0.0, out=L)
    L /= dn_max
    return L * m.a1 / (m.gain * max(m.exposure, 1e-12))


def reflectance(m: Meta) -> np.ndarray:
    """radiance → reflectance.  ρ = π·L / E   (E = DLS 일사).

    DLS 가 없으면 radiance 를 그대로 돌려준다 (스케일이 촬영일마다 달라진다 — 경고할 것).
    """
    L = radiance(m)
    if m.irradiance is None:
        return L
    return L * math.pi / m.irradiance


# ────────────────────────── 캡처 단위 ──────────────────────────
@dataclass
class Capture:
    cid: str
    metas: Dict[str, Meta]                 # BAND_ORDER 키

    @property
    def altitude(self) -> float:
        a = [m.altitude for m in self.metas.values() if np.isfinite(m.altitude)]
        return float(np.median(a)) if a else float("nan")

    @property
    def datetime(self) -> str:
        return self.metas[BAND_ORDER[0]].datetime

    @property
    def has_dls(self) -> bool:
        return all(m.irradiance is not None for m in self.metas.values())

    def stack_reflectance(self) -> np.ndarray:
        """(5, H, W) float32.  채널 순서 = BAND_ORDER = [B, G, R, RedEdge, NIR]."""
        return np.stack([reflectance(self.metas[b]) for b in BAND_ORDER], 0).astype(np.float32)


# ═══════════════════════ 캡처 매칭 — 파일 번호를 믿지 말 것 ═══════════════════════
#
# 🔴 원본 데이터의 함정: **`Rededge` 폴더의 파일 번호가 나머지 4밴드와 어긋나 있다.**
#
#     IMG_0091   Blue/Green/Red/NIR   23:44:53.842   lat 36.431988  lon 127.583049
#                Rededge              23:44:38.845   lat 36.432026  lon 127.581855
#                                      └ 15초 전, 107m(≈413px) 떨어진 **다른 캡처**
#
# 파일 번호로 5밴드를 모으면 RedEdge 만 엉뚱한 지점이 들어온다.
# → **NDCI = (RedEdge − Red)/(RedEdge + Red) 가 완전히 다른 두 장소를 빼는 셈이 된다.**
# → 밴드 정합(coreg)으로도 못 고친다. 100m 넘게 떨어져 있어 겹치는 영역이 없다.
#
# **EXIF 촬영시각으로 매칭한다.**
import bisect
import datetime
import glob
import os

CAPTURE_TOL = 0.5      # 같은 캡처로 볼 시각 허용오차 (초). 5밴드는 동시 노출된다.


def _timestamp(path: str) -> Optional[float]:
    with tifffile.TiffFile(path) as t:
        tags = t.pages[0].tags
        if "ExifTag" not in tags:
            return None
        ex = dict(tags["ExifTag"].value)
    dt = str(ex.get("DateTimeOriginal", ""))
    try:
        base = datetime.datetime.strptime(dt, "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    sub = float(ex.get("SubsecTime", 0) or 0) / 1e9      # MicaSense 는 ns
    return base.replace(tzinfo=datetime.timezone.utc).timestamp() + sub


def scan_times(date_dir: str) -> Dict[str, List[Tuple[float, str, str]]]:
    """밴드별 [(촬영시각, cid, path)] — 시각 순 정렬."""
    out = {}
    for b in BAND_ORDER:
        rows = []
        for p in glob.glob(os.path.join(date_dir, b, f"IMG_*_{BAND_SUFFIX[b]}.tif")):
            t = _timestamp(p)
            if t is not None:
                rows.append((t, os.path.basename(p).split("_")[1], p))
        rows.sort()
        out[b] = rows
    return out


def match_captures(date_dir: str, tol: float = CAPTURE_TOL) -> List[Dict[str, str]]:
    """5밴드를 **촬영시각으로** 묶는다. → [{band: path, "cid":…, "t":…}]

    Red 를 기준으로, 각 밴드에서 시각이 가장 가까운 파일을 찾는다.
    tol 안에 없는 밴드가 하나라도 있으면 그 캡처는 버린다.
    """
    times = scan_times(date_dir)
    if not times["Red"]:
        return []
    idx = {b: [r[0] for r in times[b]] for b in BAND_ORDER}

    caps = []
    for t, cid, p in times["Red"]:
        entry = {"cid": cid, "t": t, "Red": p}
        ok = True
        for b in BAND_ORDER:
            if b == "Red":
                continue
            arr = idx[b]
            if not arr:
                ok = False
                break
            i = bisect.bisect_left(arr, t)
            best, bd = None, 1e18
            for j in (i - 1, i, i + 1):
                if 0 <= j < len(arr) and abs(arr[j] - t) < bd:
                    bd, best = abs(arr[j] - t), j
            if best is None or bd > tol:
                ok = False
                break
            entry[b] = times[b][best][2]
        if ok:
            caps.append(entry)
    return caps


def read_matched(entry: Dict[str, str]) -> Capture:
    """match_captures() 결과 하나 → Capture."""
    return Capture(cid=entry["cid"], metas={b: read_band(entry[b]) for b in BAND_ORDER})


def read_capture(date_dir: str, cid: str) -> Optional[Capture]:
    """⚠️ 파일 번호로 모은다. **RedEdge 가 어긋난다.** 진단용으로만 쓸 것.
    실제 파이프라인은 match_captures() 를 쓴다."""
    metas = {}
    for b in BAND_ORDER:
        p = os.path.join(date_dir, b, f"IMG_{cid}_{BAND_SUFFIX[b]}.tif")
        if not os.path.exists(p):
            return None
        metas[b] = read_band(p)
    return Capture(cid=cid, metas=metas)


def list_capture_ids(date_dir: str) -> List[str]:
    return sorted(os.path.basename(f).split("_")[1]
                  for f in glob.glob(os.path.join(date_dir, "Blue", "IMG_*_1.tif")))
