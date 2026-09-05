# -*- coding: utf-8 -*-
"""원본 반입 — 밴드 폴더를 만들어 주고, 넣은 뒤 제대로 들어갔는지 본다.

## 왜 필요한가

원본은 밴드 폴더 다섯으로 들어온다.

    <원본>/<촬영일>/Blue · Green · Red · Rededge · Nir

**폴더 이름이 곧 밴드 식별자**라, 하나라도 다르게 적으면(`RedEdge`·`NIR`·`red`)
그 촬영일은 파이프라인에 **아예 안 보인다.** 「왜 촬영일 목록에 없지」로 한참
헤매게 되는데, 원인은 폴더 이름 한 글자다.

    prepare(date)   폴더 다섯을 만들고 탐색기로 연다
    check(date)     밴드별 장수 · 다섯 밴드 일치 · 촬영 고도

## 고도는 비행 **중간**을 본다

앞 몇 장을 보던 방식은 멀쩡한 촬영일마다 「고도가 낮습니다」 오경보를 냈다 —
모든 촬영일의 첫 몇 장은 이륙 전 **지상 보정판**이라 18 m 다.

    20231009  첫 장 18.3 m · 비행 중간 510 m
    20220812  첫 장 18.3 m · 비행 중간 510 m

## 여는 것은 탐색기뿐이다

`prepare` 는 폴더를 만들고 탐색기를 띄운다. 서버가 파일을 받지 않는다 — 수십 GB 를
브라우저로 올릴 이유가 없고, 원본은 이미 그 PC 에 있다.
"""
from __future__ import annotations

import glob
import os
import re
import subprocess

from greenalgae import paths

BANDS = ("Blue", "Green", "Red", "Rededge", "Nir")
MIN_ALT = 300.0          # 비행 본체 고도 (greenalgae/capture.py:MIN_FLIGHT_ALT 와 같은 뜻)
_DATE = re.compile(r"^\d{8}$")


def _dir(date):
    return os.path.join(paths.RAW_ROOT, date)


def prepare(date):
    """밴드 폴더 다섯을 만들고 탐색기로 연다."""
    if not _DATE.match(date or ""):
        return {"error": "촬영일은 YYYYMMDD"}
    made = []
    for b in BANDS:
        p = os.path.join(_dir(date), b)
        if not os.path.isdir(p):
            os.makedirs(p, exist_ok=True)
            made.append(b)
    opened = False
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", os.path.normpath(_dir(date))])
            opened = True
    except Exception:
        opened = False
    return {"date": date, "dir": _dir(date), "made": made, "bands": list(BANDS),
            "opened": opened,
            "note": "이 폴더 다섯에 밴드별 원본을 넣으십시오. 이름을 바꾸면 인식되지 않습니다."}


def _alt_mid(date, band="Green"):
    """비행 중간 프레임의 고도 — 앞 몇 장은 지상 보정판이라 안 본다 (머리말)."""
    fs = sorted(glob.glob(os.path.join(_dir(date), band, "IMG_*.tif")))
    if not fs:
        return None, 0
    from greenalgae.capture import read_frame_meta
    got = []
    for f in (fs[len(fs) // 2], fs[len(fs) // 3], fs[2 * len(fs) // 3]):
        try:
            got.append(read_frame_meta(f)["alt"])
        except Exception:
            pass
    return (sorted(got)[len(got) // 2] if got else None), len(fs)


def check(date):
    """넣은 원본이 쓸 수 있는 상태인가 → 밴드별 장수 · 일치 · 고도 · 문제 목록."""
    if not _DATE.match(date or ""):
        return {"error": "촬영일은 YYYYMMDD"}
    d = _dir(date)
    if not os.path.isdir(d):
        return {"error": "폴더가 없습니다: %s" % d, "dir": d}

    have = {b: len(glob.glob(os.path.join(d, b, "IMG_*.tif"))) for b in BANDS}
    # 이름이 다른 폴더가 있으면 그것부터 짚는다 — 가장 흔한 실수다
    others = []
    for name in sorted(os.listdir(d)):
        p = os.path.join(d, name)
        if not os.path.isdir(p) or name in BANDS:
            continue
        if glob.glob(os.path.join(p, "IMG_*.tif")):
            hit = next((b for b in BANDS if b.lower() == name.lower()), None)
            others.append({"name": name, "means": hit,
                           "n": len(glob.glob(os.path.join(p, "IMG_*.tif")))})

    problems = []
    for b in BANDS:
        if have[b] == 0:
            same = next((o for o in others if o["means"] == b), None)
            problems.append("%s 없음%s" % (b, (" — 「%s」 폴더를 「%s」 로 바꾸십시오"
                                             % (same["name"], b)) if same else ""))
    ns = [n for n in have.values() if n]
    if ns and max(ns) != min(ns):
        problems.append("밴드별 장수가 다릅니다 (%s)"
                        % " · ".join("%s %d" % (b, have[b]) for b in BANDS))

    alt, n = _alt_mid(date)
    if n and alt is not None and alt < MIN_ALT:
        problems.append("비행 중간 고도가 %.0f m 입니다 (기준 %.0f m) — 지상 촬영분이 아닌지 보십시오"
                        % (alt, MIN_ALT))

    return {"date": date, "dir": d, "bands": have, "others": others,
            "frames": min(ns) if ns else 0, "alt_mid": None if alt is None else round(alt, 1),
            "ok": not problems, "problems": problems}
