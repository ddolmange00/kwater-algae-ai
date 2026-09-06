# -*- coding: utf-8 -*-
"""캡처 메타 — 원본 TIFF 에서 GPS·시각·내부표정을 읽는다.

`greenalgae/pose/mosaic.py` 에서 **필요한 것만 그대로 옮겼다** (읽기 전용 · 알고리즘 변경 없음).
자세를 푼 코드와 **같은 내부표정**을 써야 투영이 맞으므로 식을 바꾸면 안 된다.

    list_flight_frames(raw, date)  →  비행 본체 프레임 메타 (시각순)
    camera_model(meta)             →  (K, dist)  · dist 는 OpenCV 순서

⚠ 왜 자세 솔버에서 떼어 냈나
    예전에는 `sys.path` 에 자세 솔버 폴더를 끼워 넣고 `import mosaic` 했다. 그러면
    합성이 솔버의 폴더 구조에 묶인다. 105 줄이면 흡수가 낫다 — 식은 그대로다.
"""
from __future__ import annotations

import glob
import os
import re

import numpy as np

PIXEL_PITCH_MM = 0.00375      # MicaSense RedEdge 화소 피치
MIN_FLIGHT_ALT = 300.0        # 이보다 낮으면 비행 본체가 아니다
FLIGHT_SPAN_SEC = 6 * 3600.0  # 본체(중앙값 시각)에서 이만큼 넘게 떨어진 프레임은 다른 날 잔여(시계 오류)로 본다


def _dms(v):
    return v[0] / v[1] + v[2] / v[3] / 60 + v[4] / v[5] / 3600

def _sec(ts):
    m = re.match(r"(\d{4}):(\d+):(\d+) (\d+):(\d+):(\d+)\.(\d*)", ts)
    if not m:
        return None
    day = int(m.group(1)) * 10000 + int(m.group(2)) * 100 + int(m.group(3))
    s = int(m.group(4)) * 3600 + int(m.group(5)) * 60 + int(m.group(6)) + float("0." + (m.group(7) or "0"))
    return day * 86400.0 + s

def read_frame_meta(path):
    """Green 밴드 TIFF 하나에서 GPS·시각·렌즈 파라미터를 읽는다. 픽셀은 안 읽는다."""
    import tifffile
    with tifffile.TiffFile(path) as t:
        pg = t.pages[0]
        g = pg.tags["GPSTag"].value
        ex = pg.tags["ExifTag"].value
        xmp = pg.tags["XMP"].value
        xmp = xmp.decode("utf-8", "ignore") if isinstance(xmp, bytes) else str(xmp)

        def gx(tag, cast=float):
            m = re.search(rf"<{tag}>([^<]+)</", xmp)
            return cast(m.group(1)) if m else None

        def gseq(tag):
            m = re.search(rf"<{tag}>\s*<rdf:Seq>(.*?)</rdf:Seq>", xmp, re.S)
            return [float(x) for x in re.findall(r"<rdf:li>([^<]+)</", m.group(1))] if m else []

        ts = "%s.%s" % (ex.get("DateTimeOriginal", ""), str(ex.get("SubsecTime", ""))[:6])
        pp = gx("Camera:PrincipalPoint", str) or ""
        pp = [float(v) for v in pp.split(",")] if "," in pp else [None, None]
        return dict(
            path=path,
            name=re.search(r"(IMG_\d+)", os.path.basename(path), re.I).group(1).upper(),
            ts=ts,
            lat=_dms(g["GPSLatitude"]) * (1 if g["GPSLatitudeRef"] == "N" else -1),
            lon=_dms(g["GPSLongitude"]) * (1 if g["GPSLongitudeRef"] == "E" else -1),
            alt=g["GPSAltitude"][0] / g["GPSAltitude"][1],
            f_mm=gx("Camera:PerspectiveFocalLength"),
            pp_mm=pp,
            dist=gseq("Camera:PerspectiveDistortion"),      # [k1,k2,k3,t1,t2] (Pix4D 순서)
            W=pg.imagewidth, H=pg.imagelength,
        )

def list_flight_frames(raw, date, band="Green"):
    """촬영일 폴더 → 비행 본체 프레임만 (시각순). 지상패널·다른 연도 잔여 프레임 제외."""
    # Windows 파일시스템은 대소문자를 구분하지 않아 *.tif 와 *.TIF 가 같은 파일을 둘 다 잡는다.
    # normcase 는 '키'로만 쓰고 경로 자체는 원본을 유지한다 (소문자로 바꾸면 IMG_ 파싱이 깨진다).
    seen = {}
    for pat in ("*.tif", "*.TIF"):
        for p in glob.glob(os.path.join(raw, date, band, pat)):
            seen.setdefault(os.path.normcase(os.path.abspath(p)), p)
    files = [seen[k] for k in sorted(seen)]
    if not files:
        raise SystemExit(f"Green TIFF 를 못 찾았다: {os.path.join(raw, date, band)}")

    fr = []
    for p in files:
        try:
            m = read_frame_meta(p)
        except Exception as e:
            print(f"  [메타 실패] {os.path.basename(p)}: {e}")
            continue
        m["t"] = _sec(m["ts"])
        if m["t"] is not None:
            fr.append(m)
    if not fr:
        raise SystemExit(f"촬영시각을 읽을 수 있는 프레임이 없다: {date}")
    fr.sort(key=lambda r: r["t"])

    # 시각이 본체에서 멀리 떨어진 프레임(다른 해 잔여 · 시계 오류)과 지상 프레임(고도)만 뺀다.
    #
    # 예전에는 촬영 공백 120 s 로 덩어리를 나눠 **가장 긴 것만** 비행으로 봤다. 그런데
    # 정상 비행에도 호버·구간 이동으로 공백이 생긴다 — 20220812 실측: 433 s · 250 s 공백
    # 때문에 자세가 풀린 218장 중 79장(36 %)이 굽기에서 **조용히** 빠졌다(합성 139장).
    # make_algae_labels.drop_panels 도 같은 이유로 그 규칙을 폐기했다 (2026-09-06).
    #
    # 폴더 날짜와 견주면 안 된다 — 카메라 시계가 날짜째 틀린 비행이 있다 (20220916 ·
    # 20220920 · 20221011 은 전 프레임이, 20221005 · 20221015 · 20221017 은 절반 넘게 폴더
    # 날짜와 다르다). 본체 = 중앙값 시각. 한 비행은 한 시간 안이라 6 시간이면 넉넉하다.
    # 지상 반사판은 고도로 거른다 — 비행 고도(MIN_FLIGHT_ALT)에 못 미친다.
    t_med = float(np.median([m["t"] for m in fr]))
    same = [m for m in fr if abs(m["t"] - t_med) <= FLIGHT_SPAN_SEC]
    main = [m for m in same if m["alt"] >= MIN_FLIGHT_ALT]
    print(f"[프레임] 전체 {len(fr)} → 비행 본체 {len(main)}장 "
          f"(시각 동떨어짐 {len(fr) - len(same)} · 고도 {MIN_FLIGHT_ALT:.0f} m 미만 {len(same) - len(main)} 제외)")
    # 보정이 없는 촬영일은 같은 해에서 빌린다 (greenalgae/camera.py)
    from greenalgae import camera
    camera.fill(main, raw, date, band)
    return main

def camera_model(meta):
    """XMP → (K, dist). dist 는 OpenCV 순서 (k1,k2,p1,p2,k3)."""
    fpx = meta["f_mm"] / PIXEL_PITCH_MM
    cx, cy = meta["pp_mm"]
    if cx is None:
        cx, cy = meta["W"] / 2 * PIXEL_PITCH_MM, meta["H"] / 2 * PIXEL_PITCH_MM
    K = np.array([[fpx, 0, cx / PIXEL_PITCH_MM],
                  [0, fpx, cy / PIXEL_PITCH_MM],
                  [0, 0, 1]], np.float64)
    d = list(meta["dist"]) + [0.0] * 5
    k1, k2, k3, t1, t2 = d[:5]                      # Pix4D 순서
    return K, np.array([k1, k2, t1, t2, k3], np.float64)   # OpenCV 순서
