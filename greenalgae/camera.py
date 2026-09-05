# -*- coding: utf-8 -*-
"""카메라 보정이 원본에 없는 촬영일 — 같은 해 다른 비행에서 빌린다.

## 왜 필요한가

굽기는 XMP 의 카메라 보정으로 시작한다.

    fpx = meta["f_mm"] / PIXEL_PITCH_MM        (pose/mosaic.py · capture.py)

그런데 **2023 년 첫 두 비행은 204 장 전부 그 값이 없다.**

    20230814   f_mm None   주점 없음   왜곡 없음      ← 죽는다
    20230816   f_mm None   주점 없음   왜곡 없음      ← 죽는다
    20230831   f_mm 5.46175125                       정상
    20220812   f_mm 5.40290362                       정상

없으면 `TypeError: unsupported operand type(s) for /: 'NoneType' and 'float'` 로
자세 계산 첫 줄에서 멈춘다 — 그 촬영일이 통째로 산출되지 않는다.

## 어떻게 채우나

초점거리·주점·왜곡은 **카메라의 물리량**이라 비행마다 변하지 않는다. 그래서 같은 해
다른 촬영일에서 빌린다. **해로 가르는 것이 중요하다** — 2022 년 5.40290 · 2023 년
5.46175 로 값이 다르다(렌즈 재보정으로 보인다). 해를 넘겨 빌리면 초점거리가
0.1 % 어긋난 채로 정사영상이 굽힌다.

숫자를 코드에 박지 않는 이유: 카메라가 바뀌면 박아 둔 값이 조용히 썩는다. 원본에서
읽으면 카메라가 바뀌어도 같이 따라온다.

## 못 빌리면

같은 해에 보정을 가진 촬영일이 하나도 없으면 **빌리지 않는다.** 지어낸 값으로 구우면
좌표가 조용히 틀어져, 안 굽히는 편이 낫다 — 부르는 쪽이 예전처럼 죽게 둔다.
"""
from __future__ import annotations

import glob
import os

# 촬영일 → (f_mm, pp_mm, dist, 빌린 곳). 한 번 찾으면 다시 안 뒤진다.
_CACHE = {}


def has_calib(meta):
    """이 프레임이 카메라 보정을 갖고 있나."""
    return meta is not None and meta.get("f_mm") is not None


def _read(path):
    from greenalgae.capture import read_frame_meta
    try:
        return read_frame_meta(path)
    except Exception:
        return None


def donor(raw, date, band="Green", log=print):
    """같은 해 다른 촬영일에서 보정을 가진 프레임 하나. 없으면 None.

    비행 **중간** 프레임을 본다 — 앞쪽 몇 장은 이륙 전 지상 보정판이라 성격이 다르다.
    """
    key = (os.path.abspath(raw), date[:4])
    if key in _CACHE:
        return _CACHE[key]

    out = None
    try:
        others = sorted(d for d in os.listdir(raw)
                        if d[:4] == date[:4] and d != date
                        and os.path.isdir(os.path.join(raw, d)))
    except OSError:
        others = []
    for d in others:
        fs = sorted(glob.glob(os.path.join(raw, d, band, "IMG_*.tif")))
        if not fs:
            continue
        for f in (fs[len(fs) // 2], fs[len(fs) // 3], fs[-1]):
            m = _read(f)
            if has_calib(m):
                out = {"f_mm": m["f_mm"], "pp_mm": m.get("pp_mm"),
                       "dist": m.get("dist"), "from": d}
                break
        if out:
            break
    _CACHE[key] = out
    if out and log:
        log("[카메라] %s 는 보정이 없어 %s 에서 빌렸다 — f %.5f mm"
            % (date, out["from"], out["f_mm"]))
    elif log:
        log("[카메라] %s 는 보정이 없고 %s 년에 빌릴 촬영일도 없다 — 그대로 둔다"
            % (date, date[:4]))
    return out


def fill(frames, raw, date, band="Green", log=print):
    """프레임 목록에 보정을 채워 넣는다 (제자리). 이미 있으면 아무것도 안 한다.

    프레임마다 따로 본다 — 한 비행 안에서 일부만 빠진 경우가 있을 수 있다.
    """
    if not frames:
        return frames
    if all(has_calib(m) for m in frames):
        return frames
    d = donor(raw, date, band, log)
    if not d:
        return frames                      # 못 빌리면 그대로 — 부르는 쪽이 죽는다
    n = 0
    for m in frames:
        if has_calib(m):
            continue
        m["f_mm"] = d["f_mm"]
        if not m.get("pp_mm") or m["pp_mm"][0] is None:
            m["pp_mm"] = d["pp_mm"]
        if not m.get("dist"):
            m["dist"] = d["dist"]
        m["calib_from"] = d["from"]        # 빌렸다는 사실을 남긴다
        n += 1
    if log:
        log("[카메라] %d/%d 장에 채워 넣었다" % (n, len(frames)))
    return frames
