#!/usr/bin/env python3
"""raw TIF의 EXIF·XMP 태그가 OpenDroneMap(ODM) 요구사항을 만족하는지 검사한다.

왜 필요한가
-----------
ODM으로 raw 드론사진 → 정사영상(스티칭)을 만들려면, ODM이 각 사진에서
읽어야 하는 메타데이터가 파일 안에 실제로 들어 있어야 한다. 없으면
① 스티칭 자체가 안 되거나 ② 방사보정(반사율 변환)이 조용히 틀린다.

검사 항목은 ODM 소스코드 opendm/photo.py 의 parse_exif_values() 가
실제로 읽는 태그를 그대로 옮긴 것이다(추측 아님).

3개 그룹으로 나눠 판정한다
  A. 스티칭 필수   — 없으면 정사영상 생성 자체가 불가
  B. 캡처 그룹핑   — 없으면 5개 밴드를 한 장면으로 묶지 못함
  C. 방사보정      — 없으면 --radiometric-calibration 옵션이 무력

사용법
------
    python3 scripts/check_raw_tags.py 20220812
    python3 scripts/check_raw_tags.py /경로/폴더 --max 10
"""
from __future__ import annotations

import argparse
import os
import re
import sys


# ── ODM이 읽는 태그 (opendm/photo.py 기준) ──────────────────────────────
# EXIF: exifread 이름 → TIFF 태그번호. tifffile 로 직접 읽기 위해 번호를 쓴다.
EXIF_REQUIRED = {
    "Image Make": 271,
    "Image Model": 272,
    "Image BitsPerSample": 258,
}
EXIF_OPTIONAL = {
    "EXIF ExposureTime": 33434,
    "EXIF FNumber": 33437,
    "EXIF ISOSpeed": 34867,  # ODM이 1순위로 찾는 이름
    "EXIF DateTimeOriginal": 36867,
    "Image BlackLevel(0xC61A)": 50714,
    "Image Orientation": 274,
    "EXIF FocalLength": 37386,
}
GPS_IFD_TAG = 34853  # GPS 정보가 담긴 하위 IFD
EXIF_IFD_TAG = 34665  # EXIF 하위 IFD

# GPS 하위 IFD 안의 태그번호
GPS_SUBTAGS = {
    "GPSLatitudeRef": 1,
    "GPSLatitude": 2,
    "GPSLongitudeRef": 3,
    "GPSLongitude": 4,
    "GPSAltitudeRef": 5,
    "GPSAltitude": 6,
}

# XMP: ODM이 찾는 이름들. 하나라도 있으면 그 항목은 확보된 것.
XMP_GROUPS = {
    "A. 밴드 이름 (band_name)": ["Camera:BandName", "FLIR:BandName"],
    "A. 밴드 인덱스 (band_index)": [
        "DLS:SensorId",  # MicaSense RedEdge
        "Camera:RigCameraIndex",  # MicaSense Altum
    ],
    "B. 캡처 UUID (capture_uuid)": [
        "MicaSense:CaptureId",
        "Camera:ImageUniqueID",
        "Camera:CaptureUUID",
        "drone-dji:CaptureUUID",
    ],
    "C. 방사보정 계수 (radiometric_calibration)": ["MicaSense:RadiometricCalibration"],
    "C. 비네팅 중심 (vignetting_center)": ["Camera:VignettingCenter", "Sentera:VignettingCenter"],
    "C. 비네팅 다항식 (vignetting_polynomial)": [
        "Camera:VignettingPolynomial",
        "Sentera:VignettingPolynomial",
    ],
    "D. 일사량 (spectral_irradiance)": ["Camera:SpectralIrradiance", "Camera:Irradiance"],
    "D. 수평 일사량 (horizontal_irradiance)": ["Camera:HorizontalIrradiance"],
    "D. SI 변환계수": ["Camera:IrradianceScaleToSIUnits"],
    "D. DLS 자세": ["DLS:Yaw", "DLS:Pitch", "DLS:Roll"],
    "E. 카메라 자세 (yaw/pitch/roll)": ["Camera:Yaw", "Camera:Pitch", "Camera:Roll"],
    "E. GPS 정확도": ["Camera:GPSXYAccuracy", "Camera:GPSZAccuracy"],
}


def extract_xmp(path: str) -> str:
    """파일 raw 바이트에서 XMP 블록(XML 문자열)을 잘라낸다.

    XMP는 TIFF 태그(700)에 들어가기도 하고 파일 어딘가에 그냥 박혀 있기도 해서,
    가장 확실한 방법은 시작/끝 마커를 바이트 단위로 찾는 것이다.
    """
    with open(path, "rb") as f:
        blob = f.read()
    start = blob.find(b"<x:xmpmeta")
    if start == -1:
        start = blob.find(b"<?xpacket")
    if start == -1:
        return ""
    end = blob.find(b"</x:xmpmeta>", start)
    if end == -1:
        end = blob.find(b"<?xpacket end", start)
        if end == -1:
            return ""
        end += 40
    else:
        end += len(b"</x:xmpmeta>")
    return blob[start:end].decode("utf-8", errors="replace")


def read_tiff_tags(path: str) -> tuple[dict, dict]:
    """TIFF 태그를 읽어 (일반태그+EXIF하위IFD, GPS하위IFD) 로 돌려준다.

    ⚠️ 핵심 — ExposureTime·ISO·DateTimeOriginal 은 최상위가 아니라
    **EXIF 하위 IFD(0x8769)** 안에, GPS 좌표는 **GPS 하위 IFD(0x8825)** 안에 있다.
    최상위 태그만 훑으면 전부 "없음"으로 잘못 판정된다(2026-08-08 실제로 겪음).
    PIL 의 get_ifd() 가 이 하위 묶음을 열어준다.
    """
    from PIL import Image

    tags, gps = {}, {}
    with Image.open(path) as im:
        exif = im.getexif()
        # 최상위 태그
        for code, value in exif.items():
            tags[code] = value
        # EXIF 하위 IFD — 노출·ISO·촬영시각이 여기 있다
        try:
            for code, value in exif.get_ifd(EXIF_IFD_TAG).items():
                tags[code] = value
        except Exception:
            pass
        # GPS 하위 IFD — 위경도가 여기 있다
        try:
            gps = dict(exif.get_ifd(GPS_IFD_TAG))
        except Exception:
            gps = {}
    return tags, gps


def check_file(path: str) -> dict:
    """파일 1개를 검사해 결과 dict를 돌려준다."""
    tags, gps_ifd = read_tiff_tags(path)
    xmp = extract_xmp(path)

    result = {"file": os.path.basename(path), "xmp_len": len(xmp)}

    # EXIF 필수/선택
    result["exif"] = {}
    for name, code in {**EXIF_REQUIRED, **EXIF_OPTIONAL}.items():
        v = tags.get(code)
        result["exif"][name] = v

    # GPS — TIFF 태그와 XMP 양쪽에서 찾는다
    gps_found = {}
    for name, sub in GPS_SUBTAGS.items():
        gps_found[name] = gps_ifd.get(sub) if isinstance(gps_ifd, dict) else None
    # XMP 쪽 GPS (일부 기종은 여기에만 있음)
    for key in ("drone-dji:Latitude", "drone-dji:Longitude", "drone-dji:AbsoluteAltitude"):
        if key in xmp:
            gps_found[key] = "XMP에 존재"
    result["gps"] = gps_found
    result["gps_ok"] = any(v is not None for v in gps_found.values())

    # XMP 그룹별 판정
    result["xmp"] = {}
    for group, candidates in XMP_GROUPS.items():
        hit = None
        for cand in candidates:
            t = re.escape(cand)
            # 형태 ①: 속성  Camera:BandName="Blue"
            m = re.search(rf'{t}\s*=\s*"([^"]*)"', xmp)
            if m:
                hit = (cand, m.group(1).strip()[:60])
                break
            # 형태 ②: 요소  <Camera:BandName>Blue</Camera:BandName>
            #        또는 <Camera:VignettingCenter><rdf:Seq><rdf:li>..</rdf:li>..
            m = re.search(rf"<{t}[^>]*>(.*?)</{t}>", xmp, re.S)
            if m:
                inner = m.group(1)
                lis = re.findall(r"<rdf:li>([^<]*)</rdf:li>", inner)
                val = ", ".join(x.strip() for x in lis) if lis else inner.strip()
                hit = (cand, val[:60] if val else "(빈 값)")
                break
        result["xmp"][group] = hit
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="raw TIF가 든 폴더 (또는 파일 1개)")
    ap.add_argument("--max", type=int, default=5, help="검사할 파일 수 (기본 5)")
    a = ap.parse_args()

    if os.path.isdir(a.target):
        files = sorted(
            os.path.join(a.target, f)
            for f in os.listdir(a.target)
            if f.lower().endswith((".tif", ".tiff"))
        )[: a.max]
    else:
        files = [a.target]

    if not files:
        print(f"❌ TIF 파일 없음: {a.target}")
        return 1

    print(f"검사 대상 {len(files)}개 — {a.target}\n")
    results = [check_file(p) for p in files]

    # ── 파일별 상세 (첫 파일만) ─────────────────────────────────
    r0 = results[0]
    print("=" * 62)
    print(f"[상세] {r0['file']}   XMP 길이 {r0['xmp_len']:,} bytes")
    print("=" * 62)

    print("\n■ EXIF")
    for k, v in r0["exif"].items():
        mark = "✅" if v is not None else "❌"
        s = str(v)
        print(f"  {mark} {k:32s} {s[:40] if v is not None else '없음'}")

    print("\n■ GPS  (스티칭 필수)")
    for k, v in r0["gps"].items():
        mark = "✅" if v is not None else "❌"
        print(f"  {mark} {k:32s} {str(v)[:40] if v is not None else '없음'}")

    print("\n■ XMP")
    for k, v in r0["xmp"].items():
        mark = "✅" if v else "❌"
        detail = f"{v[0]} = {v[1]}" if v else "없음"
        print(f"  {mark} {k:38s} {detail}")

    # ── 전체 파일 종합 판정 ─────────────────────────────────────
    def all_have(group):
        return all(r["xmp"].get(group) for r in results)

    gps_all = all(r["gps_ok"] for r in results)
    band_all = all_have("A. 밴드 이름 (band_name)") and all_have("A. 밴드 인덱스 (band_index)")
    uuid_all = all_have("B. 캡처 UUID (capture_uuid)")
    radio_all = (
        all_have("C. 방사보정 계수 (radiometric_calibration)")
        and all_have("C. 비네팅 중심 (vignetting_center)")
        and all_have("C. 비네팅 다항식 (vignetting_polynomial)")
    )
    sun_all = all_have("D. 일사량 (spectral_irradiance)") or all_have(
        "D. 수평 일사량 (horizontal_irradiance)"
    )

    print("\n" + "=" * 62)
    print(f"[종합 판정]  검사 파일 {len(results)}개 전부 기준")
    print("=" * 62)
    verdict = [
        ("스티칭 가능 (GPS 좌표)", gps_all, "없으면 정사영상 생성 불가 — GCP나 별도 위치파일 필요"),
        ("밴드 식별 (BandName·Index)", band_all, "없으면 어느 파일이 어느 밴드인지 ODM이 모름"),
        ("캡처 그룹핑 (CaptureId)", uuid_all, "없으면 5밴드를 한 장면으로 못 묶음"),
        ("--radiometric-calibration camera", radio_all, "없으면 이 옵션 무력 — 자체 보정식 필요"),
        ("--radiometric-calibration camera+sun", sun_all and radio_all, "camera 항목 + 일사량 둘 다 필요"),
    ]
    for name, ok, note in verdict:
        print(f"  {'✅ 가능' if ok else '❌ 불가'}  {name}")
        if not ok:
            print(f"          → {note}")

    print("\n[결론]")
    if gps_all and band_all and uuid_all:
        print("  스티칭 경로는 열려 있음.", end=" ")
    else:
        print("  스티칭 전제조건 미충족 — 아래 결손 항목 해결 필요.", end=" ")
    if radio_all:
        print("방사보정도 ODM 내장 옵션 사용 가능.")
    else:
        print("방사보정은 ODM 옵션 대신 자체 경험식(kwater_refl) 적용 필요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
