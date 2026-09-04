# -*- coding: utf-8 -*-
"""비행 프레임 선별 · 카메라 보정 — **규칙은 여기 한 벌뿐이다.**

    select(frames, date)        비행 본체만 남긴다 (GPS 고도 기준)
    fill_calibration(frames, raw, date)   XMP 에 보정이 없으면 같은 해에서 빌려 채운다

## 왜 이 파일이 생겼나 (2026-09-05)

같은 일을 하는 함수가 두 벌이었고 **규칙이 서로 달랐다.**

    pose/mosaic.list_flight_frames   자세(SfM) 가 쓴다   GPS 고도 ≥ 300 m
    capture.list_flight_frames       굽기(build) 가 쓴다  촬영시각 갭 120 초

`capture.py` 는 머리말에 "mosaic 에서 그대로 옮겼다 · 알고리즘 변경 없음"이라 적혀
있지만, 그 뒤 `mosaic.py` 만 고도 기준으로 고쳐지고 `capture.py` 는 시각 갭에 남았다.

그 어긋남이 실제 사고를 냈다 — **20220812**:

    자세  219장으로 계산 → poses.npz 의 idx = 0~218
    굽기  140장만 선별   → meta[218] 을 찾다가 IndexError
    (같은 날 두 번 날아서 뒤 비행 83장이 시각 갭 규칙에 통째로 잘렸다)

`mosaic.py:160` 주석이 이미 그 이유를 적어 두었다 — *"정상 비행 중에도 120초 이상
촬영 공백이 생긴다(2022-08-12 실측)"*. 한쪽만 고친 것이 문제였다.

**그래서 규칙을 한 곳으로 모은다.** 두 모듈은 이제 이 함수를 부르기만 한다. 한쪽만
고쳐서 다시 어긋나는 일이 구조적으로 불가능해진다.

## 왜 고도인가

지상 보정판 촬영·이착륙은 낮고, 비행 본체는 높다. 고도는 **한 프레임만 보고** 판정할
수 있어 다른 프레임과의 관계(시각 간격)에 기대지 않는다. 같은 날 두 번 날든, 중간에
배터리를 갈든 결과가 변하지 않는다.
"""
from __future__ import annotations

import glob
import math
import os

MIN_FLIGHT_ALT = 300.0        # 이보다 낮으면 비행 본체가 아니다 (이착륙·지상 보정판)


# ── 고르는 규칙 (순수 함수 — 시험할 수 있게 파일을 안 읽는다) ──────────
def select_airborne(records, min_alt=MIN_FLIGHT_ALT):
    """``(식별자, GPS고도)`` 중 정상 비행 캡처를 모두 고른다.

    촬영 중 휴식·배터리 교체로 시각이나 날짜 경계가 벌어져도 비행고도라면 모두
    유지한다. 반환값은 ``(선택 식별자 목록, 제외 사유별 집계)``다.
    """
    selected = []
    report = {"low_altitude": 0, "missing_metadata": 0}
    for key, alt in records:
        if alt is None:
            report["missing_metadata"] += 1
            continue
        try:
            altitude = float(alt)
        except (TypeError, ValueError):
            report["missing_metadata"] += 1
            continue
        if not math.isfinite(altitude):
            report["missing_metadata"] += 1
        elif altitude < min_alt:
            report["low_altitude"] += 1
        else:
            selected.append(key)

    if not selected:
        raise ValueError("GPS 고도 %gm 이상인 비행 캡처가 없다" % min_alt)
    return selected, report


def gps_altitude(page):
    """tifffile 페이지의 GPSAltitude rational 을 미터 float 로 읽는다."""
    if "GPSTag" not in page.tags:
        return None
    gps = page.tags["GPSTag"].value
    value = gps.get("GPSAltitude")
    if value is None:
        return None
    if isinstance(value, (tuple, list)) and len(value) == 2:
        if not value[1]:
            raise ValueError("GPSAltitude rational 분모가 0이다")
        altitude = float(value[0]) / float(value[1])
    else:
        altitude = float(value)
    if gps.get("GPSAltitudeRef") in (1, b"\x01", "\x01"):
        altitude = -altitude
    return altitude


def select(frames, date="", log=print):
    """프레임 메타 목록 → 비행 본체만 (시각순). 규칙은 select_airborne 하나뿐이다."""
    fr = sorted(frames, key=lambda r: r["t"])
    keys, report = select_airborne([(i, m.get("alt")) for i, m in enumerate(fr)])
    main = [fr[i] for i in keys]
    if log:
        log("[프레임] 전체 %d → 비행 고도 충족 %d장 (저고도 %d장 · 메타없음 %d장 제외)"
            % (len(fr), len(main), report["low_altitude"], report["missing_metadata"]))
    return main


# ── 카메라 보정 (2026-09-05) ──────────────────────────────────────────
# 20230814·20230816 은 **204장 전부** XMP 에 Camera:PerspectiveFocalLength 가 없다
# (2023 년 첫 두 비행). 그래서 자세 계산이 시작하자마자 죽었다:
#     mosaic.camera_model → fpx = meta["f_mm"] / PIXEL_PITCH_MM
#     TypeError: unsupported operand type(s) for /: 'NoneType' and 'float'
#
# 초점거리·주점·왜곡은 **카메라의 물리량이라 비행마다 변하지 않는다.** 그래서 같은 해의
# 다른 촬영일에서 빌려 온다. 숫자를 코드에 박지 않는 이유 = 카메라가 바뀌면 같이 썩는다.
# (실측: 2022 년 5.40290 mm · 2023 년 5.46175 mm — 해가 다르면 값도 다르므로 해로 가른다)

CAL_KEYS = ("f_mm", "pp_mm", "dist")


def _has_cal(m):
    return m.get("f_mm") is not None


def _cal_of(m):
    return {"f_mm": m.get("f_mm"), "pp_mm": m.get("pp_mm"), "dist": m.get("dist")}


def _borrow(raw, date, read_meta, log):
    """같은 해의 다른 촬영일에서 보정을 찾아 온다. 없으면 None."""
    year = str(date)[:4]
    if not year.isdigit():
        return None, None
    sibs = sorted(d for d in os.listdir(raw)
                  if d != date and d.startswith(year) and os.path.isdir(os.path.join(raw, d)))
    for sib in sibs:
        files = sorted(glob.glob(os.path.join(raw, sib, "Green", "*.tif")) +
                       glob.glob(os.path.join(raw, sib, "Green", "*.TIF")))
        # 앞쪽은 지상 보정판이라 보정이 비어 있다 — 비행 중간을 본다
        for i in (len(files) // 2, len(files) // 3, 5):
            if i >= len(files):
                continue
            try:
                m = read_meta(files[i])
            except Exception:
                continue
            if _has_cal(m):
                if log:
                    log("[보정] %s 에 카메라 보정이 없어 %s 의 값을 빌린다 "
                        "(f=%.5f mm) — 같은 해·같은 카메라" % (date, sib, m["f_mm"]))
                return _cal_of(m), sib
    return None, None


def fill_calibration(frames, raw, date, read_meta, log=print):
    """XMP 에 보정이 없는 프레임을 같은 해의 값으로 채운다.

    한 장이라도 제 보정을 갖고 있으면 **그것을 먼저 쓴다** — 빌리는 것은 최후다.
    아무 데서도 못 구하면 그대로 둔다 (부르는 쪽이 여전히 죽는다 — 조용히 틀린 값을
    쓰느니 죽는 편이 낫다).
    """
    if not frames or all(_has_cal(m) for m in frames):
        return frames

    own = next((m for m in frames if _has_cal(m)), None)
    if own is not None:
        cal = _cal_of(own)
        if log:
            log("[보정] %s — 일부 프레임에 보정이 없어 같은 날 %s 의 값으로 채운다"
                % (date, own.get("name", "?")))
    else:
        cal, sib = _borrow(raw, date, read_meta, log)
        if cal is None:
            if log:
                log("[보정] %s — 카메라 보정을 어디서도 못 찾았다 (같은 해 전 촬영일 확인)"
                    % date)
            return frames

    n = 0
    for m in frames:
        if not _has_cal(m):
            for k in CAL_KEYS:
                m[k] = cal[k]
            n += 1
    if log:
        log("[보정] %s — %d장에 채웠다" % (date, n))
    return frames
