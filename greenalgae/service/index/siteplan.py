# -*- coding: utf-8 -*-
"""감시구역을 어디에 둘 것인가 — 놓기 전에 지난 촬영일로 재 본다.

## 왜

감시구역(취수탑 · 상수원 보호구역)은 3단계 경보의 기준점이다
(`greenalgae/service/alert/rules.py` — 반경 안에 심각이 들어오면 「지금 움직여라」).
그런데 **어디에 둬야 잘 잡히는지**는 놓아 보기 전에는 알 수가 없었다. 한 번 정하면
그 뒤의 모든 경보가 그 자리에 매이는데도.

여기서는 이미 구운 촬영일들을 되짚어 **그 자리에 뒀다면 무엇을 잡았을까**를 센다.

    coverage(lat, lon, r)   그 원이 촬영일마다 심각·짙음이상을 몇 ha 담았나
                            → 몇 번 3단계가 됐을까
    suggest(r, n)           격자를 훑어 **가장 많이 담는 자리** n 곳
    to_csv(rows)            표로 내보낸다 (엑셀에서 열어 회의 자료로)

## 한계 — 먼저 읽을 것

지난 촬영일에 잘 맞는 자리가 **다음에도 맞는다는 보장은 없다.** 녹조는 바람과 수온을
따라 옮겨 다닌다. `suggest` 는 「지난 N일 기준 이 자리가 가장 많이 담았다」일 뿐이고,
취수탑처럼 **자리가 이미 정해진 것**은 옮길 수 없다. 그래서 이 모듈의 쓸모는 둘이다.

    ① 이미 정해진 자리가 **얼마나 잡는지** 알고 반경을 정한다
    ② 새로 놓을 수 있다면 후보들을 견준다

촬영일이 적으면 숫자를 믿지 말 것 — `n_dates` 를 같이 낸다.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os

import numpy as np

from greenalgae import paths, raster
from .. import grade

R_DEFAULT = 300.0        # 반경 (m) — 감시구역 기본값과 같다


def _dates():
    return sorted(d for d in paths.indexed_dates())


def _load(date):
    """판정 지도 하나 → (값, 물, 변환, 해상도). 없으면 None."""
    p = paths.ai_tif(date)
    if not os.path.exists(p):
        return None
    import rasterio
    with rasterio.open(p) as s:
        a = s.read().astype(np.float32)
        names = [s.descriptions[i] or "" for i in range(s.count)]
        tr, res = s.transform, abs(s.transform.a)
        crs = s.crs
    val = a[0]
    water = a[names.index("water")] > 0.5 if "water" in names else np.isfinite(val)
    return val, water & np.isfinite(val), tr, res, crs


def _px_ha(res):
    return res * res / 10000.0


def _measure(centers, r_m, dates=None):
    """자리 여럿을 **날짜당 한 번만 읽어** 잰다 → {자리 색인: [줄…]}.

    ## 왜 이렇게 뒤집었나

    예전에는 자리마다 `coverage()` 를 부르고, 그 안에서 촬영일마다 래스터를 다시
    읽었다. 후보 5 곳 × 촬영일 24 일이면 **읽기가 120 번**이고, 후보를 고르려고
    먼저 훑는 24 번을 더하면 144 번이다. 실측으로 감시구역 화면이 76~100 초 걸렸다.

    바깥 고리를 **촬영일**로 바꾸면 읽기가 촬영일 수만큼(24 번)으로 준다. 자리별
    계산은 이미 메모리에 있는 판 위에서 돌므로 거의 공짜다. 격자 좌표(`e`·`n`)도
    촬영일마다 한 번만 만든다 — 자리마다 다시 만들던 것이 두 번째 비용이었다.
    """
    from ..alert import rules
    out = {k: [] for k in range(len(centers))}
    pts = [_to_utm_point(la, lo) for la, lo in centers]
    for d in (dates or _dates()):
        got = _load(d)
        if not got:
            continue
        val, ok, tr, res, _ = got
        br = grade.breaks("ai")
        sev = (val >= br[3]) & ok
        act = (val >= br[2]) & ok
        rows, cols = np.mgrid[0:val.shape[0], 0:val.shape[1]]
        e = tr.c + (cols + 0.5) * tr.a + (rows + 0.5) * tr.b
        n = tr.f + (cols + 0.5) * tr.d + (rows + 0.5) * tr.e
        a = _px_ha(res)
        e_sev, n_sev = (e[sev], n[sev]) if sev.any() else (None, None)
        for k, (se, sn) in enumerate(pts):
            d2 = (e - se) ** 2 + (n - sn) ** 2
            near = d2 <= r_m * r_m
            sev_in = float((sev & near).sum() * a)
            if e_sev is None:
                nearest = None
            else:
                nearest = float(np.sqrt(((e_sev - se) ** 2 + (n_sev - sn) ** 2).min()))
            out[k].append({
                "date": d,
                "severe_ha": round(sev_in, 3),
                "act_ha": round(float((act & near).sum() * a), 3),
                "nearest_severe_m": None if nearest is None else int(round(nearest)),
                "level3": bool(sev_in >= rules.SITE_SEVERE_HA),
            })
    return out


def coverage(lat, lon, r_m=R_DEFAULT, dates=None):
    """그 자리에 반경 r 로 뒀다면 촬영일마다 무엇을 담았나.

    반환 [{date, severe_ha, act_ha, nearest_severe_m, level3}] — 날짜순.
    `level3` 는 그 날 3단계(감시구역 규칙)가 울렸을지다.
    """
    return _measure([(lat, lon)], r_m, dates)[0]



_UTM = None


def _to_utm_point(lat, lon):
    global _UTM
    if _UTM is None:
        from pyproj import Transformer
        _UTM = Transformer.from_crs(raster.WGS84, raster.UTM, always_xy=True)
    x, y = _UTM.transform(lon, lat)
    return x, y


def summarize(lat, lon, r_m=R_DEFAULT, dates=None):
    """coverage 를 한 줄로 — 회의에서 읽는 값."""
    rows = coverage(lat, lon, r_m, dates)
    if not rows:
        return None
    sev = [r["severe_ha"] for r in rows]
    return {
        "lat": lat, "lon": lon, "radius_m": r_m,
        "n_dates": len(rows),
        "level3_days": sum(1 for r in rows if r["level3"]),
        "severe_ha_max": max(sev), "severe_ha_mean": round(float(np.mean(sev)), 3),
        "act_ha_mean": round(float(np.mean([r["act_ha"] for r in rows])), 3),
        "rows": rows,
    }


def suggest(r_m=R_DEFAULT, n=5, step_m=100.0, dates=None):
    """격자를 훑어 **심각을 가장 많이 담는 자리** n 곳. 서로 2r 이상 떨어뜨린다.

    「지난 촬영일 기준」이라는 것을 잊지 말 것 (머리말).
    """
    ds = dates or _dates()
    acc = None
    meta = None
    for d in ds:
        got = _load(d)
        if not got:
            continue
        val, ok, tr, res, crs = got
        sev = ((val >= grade.breaks("ai")[3]) & ok).astype(np.float32)
        if acc is None:
            acc, meta = np.zeros_like(sev), (tr, res, crs, sev.shape)
        if sev.shape != acc.shape:           # 촬영일마다 격자가 다르면 건너뛴다
            continue
        acc += sev
    if acc is None:
        return []
    tr, res, crs, _ = meta
    k = int(round(r_m / res))
    # 원 커널을 직접 합성곱하면 300 m 반경에서 메모리가 터진다 (601×601 커널).
    # **가우시안으로 대신 훑는다** — 원과 정확히 같지는 않지만 「어디가 몰려 있나」를
    # 찾는 데는 충분하고, 크기와 무관하게 빠르다. 뽑은 자리의 실제 담김량은
    # coverage() 가 원으로 다시 정확히 잰다.
    from scipy import ndimage
    dens = ndimage.gaussian_filter(acc, sigma=k / 2.0, mode="constant")
    scale = float(np.pi * k * k)          # 원 넓이만큼으로 되돌린다 (어림)

    out = []
    work = dens.copy()
    a = _px_ha(res)
    for _ in range(n):
        i = int(np.argmax(work))
        r0, c0 = np.unravel_index(i, work.shape)
        if work[r0, c0] <= 0:
            break
        e = tr.c + (c0 + 0.5) * tr.a + (r0 + 0.5) * tr.b
        nn = tr.f + (c0 + 0.5) * tr.d + (r0 + 0.5) * tr.e
        lon, lat = _to_lonlat(e, nn)
        out.append({"lat": round(lat, 6), "lon": round(lon, 6), "radius_m": r_m})
        yy, xx = np.mgrid[0:work.shape[0], 0:work.shape[1]]
        work[((xx - c0) ** 2 + (yy - r0) ** 2) <= (2 * k) ** 2] = 0

    # 실제 담김량은 원으로 다시 잰다 (가우시안 어림값을 그대로 쓰지 않는다).
    # **후보를 다 모은 뒤 한 번에** 잰다 — 자리마다 재면 촬영일 래스터를 그 수만큼
    # 다시 읽는다 (_measure 머리말).
    got = _measure([(c["lat"], c["lon"]) for c in out], r_m, ds)
    for idx, c in enumerate(out):
        rows = got.get(idx) or []
        c["severe_ha_sum"] = round(sum(r["severe_ha"] for r in rows), 2)
        c["level3_days"] = sum(1 for r in rows if r["level3"])
        c["n_dates"] = len(rows)
    out.sort(key=lambda c: -c["severe_ha_sum"])
    return out


_WGS = None


def _to_lonlat(e, n):
    global _WGS
    if _WGS is None:
        from pyproj import Transformer
        _WGS = Transformer.from_crs(raster.UTM, raster.WGS84, always_xy=True)
    return _WGS.transform(e, n)


# ── 내보내기 ─────────────────────────────────────────────────────────
CSV_COLS = ("name", "lat", "lon", "radius_m", "date",
            "severe_ha", "act_ha", "nearest_severe_m", "level3")


def to_csv(rows):
    """[{name?, lat, lon, radius_m, date, …}] → CSV 문자열 (엑셀용 BOM 포함)."""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_COLS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return "﻿" + buf.getvalue()        # 엑셀이 UTF-8 로 읽게


def sites_report(sites=None, r_m=None, dates=None):
    """등록된 감시구역(없으면 빈 목록) 전부에 대해 촬영일별 표를 낸다."""
    if sites is None:
        p = os.path.join(paths.CONFIG_DIR, "sites.json")
        try:
            d = json.load(open(p, encoding="utf-8"))
            sites = d if isinstance(d, list) else d.get("sites", [])
        except (OSError, ValueError):
            sites = []
    rows = []
    for s in sites:
        rr = float(r_m or s.get("radius_m") or R_DEFAULT)
        for c in coverage(float(s["lat"]), float(s["lon"]), rr, dates):
            rows.append(dict(c, name=s.get("name") or "", lat=s["lat"], lon=s["lon"],
                             radius_m=rr))
    return rows
