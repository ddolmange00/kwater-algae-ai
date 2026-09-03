# -*- coding: utf-8 -*-
"""날짜별 제외 — **마스크를 건드리지 않고** 그 촬영일에서만 뺀다.

## 왜 마스크와 갈라 놨나

후처리가 잘못 채우는 데는 두 가지 뿌리가 있고, 고치는 자리가 다르다.

    물 마스크가 육지를 물었다   → 고정물이다. 모든 촬영일에 똑같이 틀린다.
                                    편집기(`mask.py`)로 마스크에서 지운다.
    물인데 퇴적물·부유물이었다   → 그 날만 그렇다. 물때·탁수·유입에 따라 바뀐다.
                                    **여기**서 그 날짜만 뺀다.

둘째를 마스크로 빼면 다음 촬영일에 같은 자리에 진짜 스컴이 떠도 영영 안 잡힌다.
일반 퇴적물은 흰색이라 스컴과 색으로 안 갈리지만, **물 위에 있고 그 날만 있다** —
그래서 자리가 아니라 날짜에 매단다.

## 무엇을 저장하나

    {"20220812": [{"id": "X1", "lat": .., "lon": .., "radius_m": 12,
                   "reason": "sediment", "note": "", "at": "2026-08-26T…"}]}

원(중심 + 반경)으로 잡는다. 오탐 의심 덩어리에서 바로 만들 때 그 덩어리의 중심과
반경이 이미 있고, 사람이 지도에서 눈으로 확인할 수 있는 가장 단순한 모양이다.

## 되돌리기

`remove()` 하나면 된다 — 원본 판정(`ai_orig.tif`)은 손대지 않았고 후처리는 늘
거기서 다시 적용되므로, 제외를 지우고 다시 굽으면 그대로 돌아온다.
"""
from __future__ import annotations

import datetime
import json
import os

import numpy as np

from greenalgae import paths

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "excludes.json")
KST = "+09:00"


def _now():
    return datetime.datetime.now().replace(microsecond=0).isoformat() + KST


def load():
    if not os.path.exists(STORE):
        return {}
    try:
        with open(STORE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(data):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with open(STORE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def for_date(date):
    return load().get(date, [])


def add(date, lat, lon, radius_m, reason="sediment", note="", src=None):
    """그 날짜에 제외 하나를 더한다. 만들어진 항목을 돌려준다."""
    data = load()
    rows = data.setdefault(date, [])
    n = 0
    for r in rows:
        v = str(r.get("id", ""))
        if v.startswith("X") and v[1:].isdigit():
            n = max(n, int(v[1:]))
    row = {
        "id": "X%d" % (n + 1),
        "lat": round(float(lat), 6), "lon": round(float(lon), 6),
        "radius_m": max(float(radius_m), 5.0),
        "reason": reason, "note": note or "",
        "src": src,                       # 어느 오탐 의심에서 왔나 (S1 …)
        "at": _now(),
    }
    rows.append(row)
    save(data)
    return row


def remove(date, xid):
    data = load()
    rows = data.get(date) or []
    keep = [r for r in rows if r.get("id") != xid]
    if len(keep) == len(rows):
        return False
    if keep:
        data[date] = keep
    else:
        data.pop(date, None)
    save(data)
    return True


def all_rows():
    """모든 날짜의 제외를 한 줄씩 (최근 것 먼저) — 편집 기록 화면이 먹는다."""
    out = []
    for d, rows in load().items():
        for r in rows:
            out.append(dict(r, date=d))
    out.sort(key=lambda r: r.get("at") or "", reverse=True)
    return out


def mask_for(date, ref, crs="EPSG:32652"):
    """그 날짜 제외 영역 → 기준 격자 위의 bool. 없으면 None.

    `ref` 는 `greenalgae/raster.grid()` 가 주는 (res, e0, n1, H, W).
    """
    rows = for_date(date)
    if not rows:
        return None
    from rasterio.warp import transform

    res, e0, n1, H, W = ref
    e, n = transform("EPSG:4326", crs,
                     [r["lon"] for r in rows], [r["lat"] for r in rows])
    ys, xs = np.mgrid[0:H, 0:W]
    pe = e0 + (xs + 0.5) * res
    pn = n1 - (ys + 0.5) * res
    m = np.zeros((H, W), bool)
    for r, ex, nx in zip(rows, e, n):
        rad = float(r["radius_m"])
        m |= ((pe - ex) ** 2 + (pn - nx) ** 2) <= rad * rad
    return m
