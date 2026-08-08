"""raw TIF 한 장의 메타데이터 파서 (Pix4D 재기록형 XMP + EXIF).

이 데이터셋의 raw TIF 는 **MicaSense 원본 XMP 가 아니다.** Pix4D 가 다시 쓴
형식이라(`rdf:about="Pix4D Camera Information"`) 공식 방사보정에 필요한 값 중
일부가 아예 없다. 실측으로 확인한 목록:

  없는 것 (그래서 MicaSense 공식 보정식을 그대로 못 쓴다)
    MicaSense:RadiometricCalibration   a1,a2,a3 (감도·행 그래디언트)
    Camera:VignettingCenter / VignettingPolynomial

  있는 것 (그래서 이걸로 모델을 세운다)
    Camera:BandSensitivity      밴드 감도            예 1.702e9
    Camera:Irradiance           DLS 분광일사량        예 0.39804
    MicaSense:DarkRowValue      프레임별 암전류 4행   예 [5183,5181,5215,5205]
    EXIF ExposureTime / ISOSpeed
    BlackLevel(TIFF 50714)      정적 블랙레벨 4800  (DarkRow 없을 때만 사용)
    MicaSense:CaptureId         5밴드 묶는 키
    Camera:BandName             밴드 정체 (파일명 접미사와 교차검증)

a1(감도 계수)이 없으므로 **절대 배율은 물리로 결정되지 않는다.** 그 자리는
All.tif 를 정답으로 삼는 밴드별 경험식(empirical line)이 메운다. models.py 참조.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import tifffile

# MicaSense RedEdge-M 파일명 접미사 -> 밴드. **파장 순서가 아니다.**
# 실측 확인(20230816 IMG_0100): _4 의 XMP BandName 이 'NIR', _5 가 'Red edge'.
SUFFIX_TO_BAND = {1: "blue", 2: "green", 3: "red", 4: "nir", 5: "rededge"}
BAND_TO_SUFFIX = {v: k for k, v in SUFFIX_TO_BAND.items()}
BAND_DIRS = {"blue": "Blue", "green": "Green", "red": "Red",
             "rededge": "Rededge", "nir": "Nir"}
# 회귀식·학습 입력 표준 순서 (파장 오름차순)
BAND_ORDER = ["blue", "green", "red", "rededge", "nir"]
BANDNAME_TO_KEY = {"blue": "blue", "green": "green", "red": "red",
                   "nir": "nir", "red edge": "rededge", "rededge": "rededge"}

SATURATION_DN = 65000.0     # 실측: 세 밴드에서 65520 상한이 관측됨


def _one(xmp: str, tag: str, cast=float, default=None):
    m = re.search(rf"<{re.escape(tag)}>([^<]*)</{re.escape(tag)}>", xmp)
    if not m:
        return default
    try:
        return cast(m.group(1).strip())
    except (TypeError, ValueError):
        return default


def _seq(xmp: str, tag: str) -> list[float]:
    m = re.search(rf"<{re.escape(tag)}>(.*?)</{re.escape(tag)}>", xmp, re.S)
    if not m:
        return []
    return [float(v) for v in re.findall(r"<rdf:li>([^<]+)</rdf:li>", m.group(1))]


def _ratio(v) -> float:
    """EXIF RATIONAL -> float. tifffile 은 (num, den) 또는 float 으로 준다."""
    if isinstance(v, (tuple, list)) and len(v) == 2:
        return float(v[0]) / float(v[1])
    return float(v)


def _dms(v) -> float:
    v = list(v)
    if len(v) == 6:                       # (dnum,dden, mnum,mden, snum,sden)
        return v[0] / v[1] + v[2] / v[3] / 60.0 + v[4] / v[5] / 3600.0
    return _ratio(v[0]) + _ratio(v[1]) / 60.0 + _ratio(v[2]) / 3600.0


@dataclass
class BandMeta:
    """raw TIF 한 장(= 밴드 한 장)의 메타데이터."""

    path: Path
    band: str                 # XMP BandName 기준
    band_from_suffix: str     # 파일명 접미사 기준
    wavelength: float
    width: int
    height: int

    capture_id: str
    flight_id: str
    boot_ts: float

    exposure: float           # s
    gain: float               # ISO/100
    sensitivity: float        # Camera:BandSensitivity
    irradiance: float         # Camera:Irradiance (DLS 분광일사량)
    dark: float               # DarkRowValue 평균 (없으면 BlackLevel)
    dark_source: str          # 'darkrow' | 'blacklevel'

    lat: float
    lon: float
    alt: float                # GPS 고도 (m, MSL)
    pressure_alt: float

    @property
    def band_mismatch(self) -> bool:
        """XMP BandName 과 파일명 접미사가 어긋나면 True."""
        return self.band != self.band_from_suffix

    @property
    def usable(self) -> bool:
        """모델에 넣을 수 있는 최소 조건."""
        return all(np.isfinite(x) and x > 0 for x in
                   (self.exposure, self.gain, self.sensitivity, self.irradiance))


def read_band_meta(path: str | Path) -> BandMeta:
    path = Path(path)
    with tifffile.TiffFile(path) as tf:
        page = tf.pages[0]
        tags = page.tags

        xmp = tags[700].value
        if isinstance(xmp, bytes):
            xmp = xmp.decode("utf-8", "ignore")
        exif = tags[34665].value
        gps = tags.get(34853)
        gps = gps.value if gps is not None else {}

        dark_rows = _seq(xmp, "MicaSense:DarkRowValue")
        if dark_rows:
            dark, dark_src = float(np.mean(dark_rows)), "darkrow"
        else:
            bl = tags.get(50714)
            dark = float(np.mean(bl.value)) if bl is not None else 0.0
            dark_src = "blacklevel"

        name = (_one(xmp, "Camera:BandName", str, "") or "").strip().lower()
        band = BANDNAME_TO_KEY.get(name, name)

        m = re.search(r"_(\d)\.tif$", path.name, re.I)
        band_suffix = SUFFIX_TO_BAND.get(int(m.group(1)), "?") if m else "?"

        lat = _dms(gps["GPSLatitude"]) if "GPSLatitude" in gps else float("nan")
        lon = _dms(gps["GPSLongitude"]) if "GPSLongitude" in gps else float("nan")
        if gps.get("GPSLatitudeRef") == "S":
            lat = -lat
        if gps.get("GPSLongitudeRef") == "W":
            lon = -lon
        alt = _ratio(gps["GPSAltitude"]) if "GPSAltitude" in gps else float("nan")

        return BandMeta(
            path=path,
            band=band,
            band_from_suffix=band_suffix,
            wavelength=_one(xmp, "Camera:CentralWavelength", float, float("nan")),
            width=int(tags["ImageWidth"].value),
            height=int(tags["ImageLength"].value),
            capture_id=_one(xmp, "MicaSense:CaptureId", str, "") or "",
            flight_id=_one(xmp, "MicaSense:FlightId", str, "") or "",
            boot_ts=_one(xmp, "MicaSense:BootTimestamp", float, float("nan")),
            exposure=_ratio(exif["ExposureTime"]),
            gain=float(exif.get("ISOSpeed", exif.get("ISOSpeedRatings", 100))) / 100.0,
            sensitivity=_one(xmp, "Camera:BandSensitivity", float, float("nan")),
            irradiance=_one(xmp, "Camera:Irradiance", float, float("nan")),
            dark=dark, dark_source=dark_src,
            lat=lat, lon=lon, alt=alt,
            pressure_alt=_one(xmp, "MicaSense:PressureAlt", float, float("nan")),
        )


def read_raw(path: str | Path) -> np.ndarray:
    """raw DN 배열 (uint16 -> float64)."""
    with tifffile.TiffFile(path) as tf:
        return tf.pages[0].asarray().astype(np.float64)
