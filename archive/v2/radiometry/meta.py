# -*- coding: utf-8 -*-
"""MicaSense RedEdge-M tif 메타 파싱 — 방사보정에 필요한 값만.

v1(`v1/tools/make_algae_labels.py`)은 `BandSensitivity` 하나만 읽고 "표준 계수가 없다"고
적어놨지만, 실제로는 XMP 에 정식 계수가 전부 들어 있다:

    MicaSense:RadiometricCalibration   a1, a2, a3   ← 방사보정 계수 (v1 미사용)
    Camera:VignettingCenter            xc, yc       ← 비네팅 중심 (v1 미사용)
    Camera:VignettingPolynomial        6차 계수      ← 비네팅 다항식 (v1 미사용)
    DLS:HorizontalIrradiance           수평면 조도   ← v1 은 기울어진 SpectralIrradiance 사용
    BlackLevel (TIFF 태그)             흑색 레벨

2019년 낙동강 잔여 이미지처럼 비네팅 계수가 없는 파일이 섞여 있다.
`Meta.usable` 로 걸러낸다 — 여기서 예외를 던지지 않고 호출부가 건너뛰게 한다.
"""
import datetime as dt
import glob
import os
import re

import numpy as np
import tifffile

BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]

# 파일명 끝숫자 → 밴드 (2순위 단서). 메타 BandName 이 1순위다.
SUFFIX_TO_BAND = {"1": "Blue", "2": "Green", "3": "Red", "4": "NIR", "5": "RedEdge"}
# 폴더명 (3순위). 대소문자 표기가 제각각이라 norm_band 로 정규화한다.
BAND_TO_FOLDER = {"Blue": "Blue", "Green": "Green", "Red": "Red",
                  "RedEdge": "Rededge", "NIR": "Nir"}

IMG_RE = re.compile(r"(IMG_\d+)")
SUFFIX_RE = re.compile(r"IMG_\d+_(\d+)")


def norm_band(name):
    """밴드명 표기 변형을 표준 5개 이름으로. 모르면 None. ('Red edge' → 'RedEdge')"""
    if not name:
        return None
    k = re.sub(r"[\s_\-]", "", str(name)).lower()
    return {
        "blue": "Blue", "green": "Green", "red": "Red",
        "rededge": "RedEdge", "re": "RedEdge",
        "nir": "NIR", "nearir": "NIR", "nearinfrared": "NIR",
    }.get(k)


# ────────────────────────────── XMP 헬퍼 ──────────────────────────────
def _xmp_seq(xmp, tag):
    """<ns:tag><rdf:Seq><rdf:li>...  → [float, ...]"""
    m = re.search(rf"<[^>]*:{tag}>(.*?)</[^>]*:{tag}>", xmp, re.S)
    if not m:
        return None
    v = [float(x) for x in re.findall(r"<rdf:li>([^<]+)</rdf:li>", m.group(1))]
    return v or None


def _xmp_val(xmp, tag, cast=float):
    m = re.search(rf"<[^>]*:{tag}>([^<]+)</", xmp)
    if not m:
        return None
    try:
        return cast(m.group(1))
    except ValueError:
        return None


def _dms(t):
    """EXIF GPS 도분초 유리수 튜플 → 10진 도."""
    return t[0] / t[1] + t[2] / t[3] / 60 + t[4] / t[5] / 3600


class Meta(dict):
    """파싱된 메타. dict 이지만 자주 쓰는 건 속성으로도 꺼낸다."""

    @property
    def usable(self):
        """방사보정에 필요한 값이 전부 있는가."""
        return (self.get("a") is not None and len(self["a"]) == 3
                and self.get("vpoly") and self.get("vcent")
                and self.get("E_horiz") not in (None, 0)
                and self.get("te") not in (None, 0))

    @property
    def missing(self):
        out = []
        if not self.get("a") or len(self["a"]) != 3:
            out.append("RadiometricCalibration")
        if not self.get("vpoly"):
            out.append("VignettingPolynomial")
        if not self.get("vcent"):
            out.append("VignettingCenter")
        if not self.get("E_horiz"):
            out.append("HorizontalIrradiance")
        if not self.get("te"):
            out.append("ExposureTime")
        return out


def read_meta(path):
    """픽셀은 읽지 않고 메타만 (빠름 — 캡처 스캔·패널 탐색용)."""
    with tifffile.TiffFile(path) as t:
        p = t.pages[0]
        raw = p.tags["XMP"].value if "XMP" in p.tags else b""
        xmp = raw.decode("utf-8", "ignore") if isinstance(raw, bytes) else str(raw)

        ex = p.tags["ExifTag"].value
        te = ex["ExposureTime"][0] / ex["ExposureTime"][1]
        iso = ex.get("ISOSpeed", ex.get("ISOSpeedRatings", 100))
        iso = iso[0] if isinstance(iso, (tuple, list)) else iso
        # BlackLevel 은 (4800,4800,4800,4800) 같은 베이어 4개 값 → 평균이 micasense 관례
        bl = float(np.mean(p.tags["BlackLevel"].value)) if "BlackLevel" in p.tags else 0.0
        shape = (p.imagelength, p.imagewidth)

        g = dict(p.tags["GPSTag"].value) if "GPSTag" in p.tags else {}

    lat = _dms(g["GPSLatitude"]) if "GPSLatitude" in g else None
    lon = _dms(g["GPSLongitude"]) if "GPSLongitude" in g else None
    alt = (g["GPSAltitude"][0] / g["GPSAltitude"][1]) if "GPSAltitude" in g else None
    if lat is not None and g.get("GPSLatitudeRef") == "S":
        lat = -lat
    if lon is not None and g.get("GPSLongitudeRef") == "W":
        lon = -lon

    ts = None
    if ex.get("DateTimeOriginal"):
        try:
            ts = dt.datetime.strptime(ex["DateTimeOriginal"], "%Y:%m:%d %H:%M:%S")
            sub = str(ex.get("SubsecTime", "") or "")[:3]
            if sub.isdigit():
                ts += dt.timedelta(milliseconds=int(sub))
        except ValueError:
            ts = None

    return Meta(
        path=path, shape=shape,
        te=te, gain=iso / 100.0, bl=bl,
        a=_xmp_seq(xmp, "RadiometricCalibration"),          # a1, a2, a3
        vpoly=_xmp_seq(xmp, "VignettingPolynomial"),
        vcent=_xmp_seq(xmp, "VignettingCenter"),
        # 조도 두 가지: Spectral 은 DLS 가 기울어진 채로 잰 값, Horizontal 은 자세 보정된 수평면 값.
        # 반사율에는 Horizontal 을 써야 한다 (v1 은 Spectral 을 써서 1.10~1.14배 · 프레임마다 변동).
        E_horiz=_xmp_val(xmp, "HorizontalIrradiance"),
        E_spec=_xmp_val(xmp, "SpectralIrradiance"),
        band_name=_xmp_val(xmp, "BandName", str),
        wavelength=_xmp_val(xmp, "CentralWavelength"),
        solar_elev=_xmp_val(xmp, "SolarElevation"),          # glint/ 에서 쓴다
        solar_azim=_xmp_val(xmp, "SolarAzimuth"),
        lat=lat, lon=lon, alt=alt, ts=ts,
    )


def read_band(path):
    """메타 + DN 배열."""
    m = read_meta(path)
    m["dn"] = tifffile.imread(path).astype(np.float64)
    return m


def resolve_band(path, meta_name=None, folder_band=None):
    """밴드 식별: (1) 메타 BandName → (2) 파일명 끝숫자 → (3) 폴더명.

    v1 검사에서 세 단서가 전부 일치함을 확인했지만, 순서는 그대로 유지한다
    (밴드가 뒤바뀌면 NDCI 가 통째로 틀리므로 가장 신뢰도 높은 단서를 먼저 본다).
    """
    b = norm_band(meta_name)
    if b:
        return b, "meta"
    m = SUFFIX_RE.search(os.path.basename(path))
    if m and m.group(1) in SUFFIX_TO_BAND:
        return SUFFIX_TO_BAND[m.group(1)], "suffix"
    return norm_band(folder_band), "folder"


def find_captures(date_dir):
    """촬영일 폴더 → {IMG_0100: {밴드: 경로}}. 5밴드가 다 모인 캡처만 반환한다."""
    found = {}
    for band, folder in BAND_TO_FOLDER.items():
        d = os.path.join(date_dir, folder)
        if not os.path.isdir(d):
            continue
        for p in glob.glob(os.path.join(d, "IMG_*.tif")):
            m = IMG_RE.search(os.path.basename(p))
            if not m:
                continue
            b, _ = resolve_band(p, folder_band=folder)     # 스캔 단계는 파일명·폴더만 (빠르게)
            if b:
                found.setdefault(m.group(1), {})[b] = p
    return {k: v for k, v in sorted(found.items()) if set(v) == set(BANDS)}


def scan(date_dir, band="Green"):
    """캡처별 대표 메타(기본 Green) — 시각·고도·좌표. 패널 탐색·비행 구간 분리용."""
    out = {}
    for cid, paths in find_captures(date_dir).items():
        try:
            out[cid] = read_meta(paths[band])
        except Exception:
            continue
    return out
