# -*- coding: utf-8 -*-
"""원본 프레임 메타데이터 전수 포렌식 — 사진에 무엇이 들어 있는가.

    python src/analysis/frame_forensics.py [촬영일 ...]

무엇을 찾는가
-------------
① **반사패널 촬영분** — 2018 H/W 매뉴얼 §4.2:
   *"비행 전과 착륙 후 총 2회에 반사패널 이미지를 취득해야 한다.
     캘리브레이션 보드에서 1m 정도 상단에 띄운다."*
   → 패널 촬영은 **지상 1m** 에서 찍으므로 GPS 고도가 비행고도보다 수백 m 낮다.
     있으면 패널 알베도(rp02 기준 0.56~0.61)로 **경험적 보정을 직접 재현·검증**할 수 있다.

② 사진에 실제로 들어 있는 **전체 태그 목록** (EXIF · XMP 네임스페이스별)

③ 촬영 조건 분포 — 노출·ISO·DLS 조도. 시기 간 편차의 원인 추적
"""

import argparse
import glob
import os
import re
import sys
import warnings
from collections import Counter

import numpy as np
import pandas as pd
import tifffile

warnings.filterwarnings("ignore")

from _paths import DERIVED, RAW  # noqa: E402

BAND_DIRS = ["Blue", "Green", "Red", "Rededge", "Nir"]


def rat(v):
    """EXIF rational → float"""
    if isinstance(v, tuple) and len(v) == 2 and v[1]:
        return v[0] / v[1]
    return float(v) if isinstance(v, (int, float)) else np.nan


def dms(v, ref=None):
    """GPS (도,분,초) rational 3쌍 → 십진도"""
    try:
        d = rat(tuple(v[0:2])); m = rat(tuple(v[2:4])); s = rat(tuple(v[4:6]))
        x = d + m / 60 + s / 3600
        return -x if ref in ("S", "W") else x
    except Exception:
        return np.nan


def read_one(path):
    with tifffile.TiffFile(path) as t:
        p = t.pages[0]
        tags = {k.name: k.value for k in p.tags}
        ex = tags.get("ExifTag", {}) or {}
        gp = tags.get("GPSTag", {}) or {}
        xv = tags.get("XMP")
        xmp = xv.decode("utf-8", "ignore") if isinstance(xv, bytes) else str(xv or "")
        shape = p.shape
        bits = tags.get("BitsPerSample")

    def gx(tag, cast=float):
        m = re.search(rf"<[^>]*:{tag}>([^<]+)</", xmp)
        if not m:
            return np.nan if cast is float else None
        try:
            return cast(m.group(1))
        except ValueError:
            return np.nan if cast is float else m.group(1)

    alt = rat(gp.get("GPSAltitude")) if "GPSAltitude" in gp else np.nan
    return {
        "file": os.path.basename(path),
        "dt": str(ex.get("DateTimeOriginal", "")),
        "exposure_ms": rat(ex.get("ExposureTime")) * 1000 if "ExposureTime" in ex else np.nan,
        "iso": (ex.get("ISOSpeed") or ex.get("ISOSpeedRatings") or [np.nan])[0]
               if isinstance(ex.get("ISOSpeed") or ex.get("ISOSpeedRatings"), (tuple, list))
               else (ex.get("ISOSpeed") or ex.get("ISOSpeedRatings") or np.nan),
        "alt_m": alt,
        "lat": dms(gp.get("GPSLatitude", []), gp.get("GPSLatitudeRef")),
        "lon": dms(gp.get("GPSLongitude", []), gp.get("GPSLongitudeRef")),
        "shape": f"{shape[0]}x{shape[1]}" if len(shape) >= 2 else str(shape),
        "bits": bits if not isinstance(bits, tuple) else bits[0],
        "band": gx("BandName", str),
        "wl": gx("CentralWavelength"),
        "sens": gx("BandSensitivity"),
        "irr": gx("SpectralIrradiance"),
        "xmp_len": len(xmp),
        "ns": ",".join(sorted(set(re.findall(r"<(\w+):\w+", xmp)))),
        "has_radcal": "RadiometricCalibration" in xmp,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*")
    a = ap.parse_args()
    dates = a.dates or sorted(d for d in os.listdir(RAW)
                              if os.path.isdir(os.path.join(RAW, d)))

    print("=" * 100)
    print("① 사진에 들어 있는 태그 — 대표 1장 전수")
    print("=" * 100)
    f0 = sorted(glob.glob(os.path.join(RAW, dates[0], "Blue", "*.tif")))[len(
        glob.glob(os.path.join(RAW, dates[0], "Blue", "*.tif"))) // 2]
    with tifffile.TiffFile(f0) as t:
        p = t.pages[0]
        print(f"파일 {os.path.basename(f0)}  ({dates[0]})")
        print(f"  TIFF 태그 : {sorted(k.name for k in p.tags)}")
        ex = p.tags["ExifTag"].value
        print(f"  EXIF      : {sorted(ex.keys())}")
        gp = p.tags["GPSTag"].value if "GPSTag" in p.tags else {}
        print(f"  GPS       : {sorted(gp.keys())}")
        xv = p.tags["XMP"].value if "XMP" in p.tags else b""
        xmp = xv.decode("utf-8", "ignore") if isinstance(xv, bytes) else str(xv)
        keys = sorted(set(re.findall(r"<(\w+:\w+)>", xmp)))
        print(f"  XMP 태그  : {keys}")

    print("\n" + "=" * 100)
    print("② 반사패널 촬영분 탐색 — GPS 고도가 비행고도보다 크게 낮은 프레임")
    print("=" * 100)
    print(f"{'촬영일':<11}{'n':>5}{'고도 중앙':>10}{'고도 최소':>10}{'저고도(<중앙-100m)':>20}  파일")
    rows, lows = [], []
    for d in dates:
        fs = sorted(glob.glob(os.path.join(RAW, d, "Blue", "*.tif")))
        recs = [read_one(f) for f in fs]
        for r in recs:
            r["date"] = d
        rows += recs
        alt = np.array([r["alt_m"] for r in recs], float)
        ok = np.isfinite(alt)
        if not ok.any():
            print(f"{d:<11}{len(fs):>5}{'-':>10}{'-':>10}{'-':>20}")
            continue
        med = float(np.median(alt[ok]))
        low = [recs[i]["file"] for i in range(len(recs))
               if np.isfinite(alt[i]) and alt[i] < med - 100]
        lows += [(d, x) for x in low]
        print(f"{d:<11}{len(fs):>5}{med:>10.1f}{np.nanmin(alt):>10.1f}{len(low):>20}  "
              + (", ".join(low[:4]) + (" …" if len(low) > 4 else "") if low else "없음"))

    df = pd.DataFrame(rows)
    os.makedirs(DERIVED, exist_ok=True)
    df.to_csv(os.path.join(DERIVED, "frame_meta.csv"), index=False, encoding="utf-8-sig")

    print("\n" + "=" * 100)
    print("③ 촬영 조건 분포")
    print("=" * 100)
    print(f"{'촬영일':<11}{'노출 중앙(ms)':>14}{'노출 범위':>18}{'ISO':>8}"
          f"{'DLS조도 중앙':>14}{'조도 변동':>12}{'계수보유':>9}")
    for d, g in df.groupby("date"):
        e = g.exposure_ms.dropna()
        irr = g.irr.dropna()
        print(f"{d:<11}{e.median():>14.3f}{f'{e.min():.3f}~{e.max():.3f}':>18}"
              f"{str(g.iso.mode().iat[0] if len(g.iso.mode()) else '-'):>8}"
              f"{irr.median() if len(irr) else float('nan'):>14.3f}"
              f"{(irr.max()/max(irr.min(),1e-9) if len(irr) else float('nan')):>12.2f}"
              f"{g.has_radcal.mean():>8.0%}")

    print("\n" + "=" * 100)
    print("④ 이미지 제원·XMP 네임스페이스")
    print("=" * 100)
    print("  크기 :", dict(Counter(df["shape"])))
    print("  비트 :", dict(Counter(df.bits.dropna())))
    print("  XMP ns:", dict(Counter(df.ns)))
    print(f"\n저장: {os.path.join(DERIVED, 'frame_meta.csv')}")


if __name__ == "__main__":
    main()
