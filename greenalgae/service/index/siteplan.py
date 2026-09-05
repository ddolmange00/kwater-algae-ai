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


# ── 촬영일별 짙음이상·심각 화소의 좌표만 남긴 캐시 ───────────────────────
# coverage() 가 부를 때마다 ai.tif 를 통째로 읽고 전 격자에 거리를 재던 것이
# 「설정 › 감시구역」 한 번 여는 데 75~100 초였다 (2026-09-05 실측 · 24일 · suggest 가
# 후보 5곳마다 summarize 를 다시 부르니 래스터 읽기 144번). 반경 안을 세는 데는
# 짙음이상 화소의 **좌표**만 있으면 되므로 그것만 남긴다 — 심각 24 ha 인 날도 좌표
# 24만 쌍(2 MB)이라 24일을 다 들고 있어도 가볍다. 파일이 바뀌면(mtime) 다시 만든다.
_SPARSE = {}


def _sparse(date):
    """→ {"e_sev","n_sev","e_act","n_act","res"} (UTM 좌표, float64) · 없으면 None."""
    p = paths.ai_tif(date)
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return None
    hit = _SPARSE.get(date)
    if hit and hit[0] == mt:
        return hit[1]
    got = _load(date)
    if not got:
        return None
    val, ok, tr, res, _ = got
    br = grade.breaks("ai")
    out = {"res": res}
    for key, thr in (("sev", br[3]), ("act", br[2])):
        rows, cols = np.nonzero((val >= thr) & ok)
        out["e_" + key] = tr.c + (cols + 0.5) * tr.a + (rows + 0.5) * tr.b
        out["n_" + key] = tr.f + (cols + 0.5) * tr.d + (rows + 0.5) * tr.e
    _SPARSE[date] = (mt, out)
    return out


def coverage(lat, lon, r_m=R_DEFAULT, dates=None):
    """그 자리에 반경 r 로 뒀다면 촬영일마다 무엇을 담았나.

    반환 [{date, severe_ha, act_ha, nearest_severe_m, level3}] — 날짜순.
    `level3` 는 그 날 3단계(감시구역 규칙)가 울렸을지다.
    """
    from ..alert import rules
    out = []
    se, sn = _to_utm_point(lat, lon)
    for d in (dates or _dates()):
        sp = _sparse(d)
        if sp is None:
            continue
        a = _px_ha(sp["res"])
        d2_sev = (sp["e_sev"] - se) ** 2 + (sp["n_sev"] - sn) ** 2
        d2_act = (sp["e_act"] - se) ** 2 + (sp["n_act"] - sn) ** 2
        sev_in = float((d2_sev <= r_m * r_m).sum() * a)
        nearest = float(math.sqrt(d2_sev.min())) if d2_sev.size else None
        out.append({
            "date": d,
            "severe_ha": round(sev_in, 3),
            "act_ha": round(float((d2_act <= r_m * r_m).sum() * a), 3),
            "nearest_severe_m": None if nearest is None else int(round(nearest)),
            "level3": bool(sev_in >= rules.SITE_SEVERE_HA),
        })
    return out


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


_SUGGEST = {}      # (촬영일들 · 그 파일들의 mtime · r · n) → 결과. 산출이 새로 오면 키가 달라진다


def suggest(r_m=R_DEFAULT, n=5, step_m=100.0, dates=None):
    """격자를 훑어 **심각을 가장 많이 담는 자리** n 곳. 서로 2r 이상 떨어뜨린다.

    「지난 촬영일 기준」이라는 것을 잊지 말 것 (머리말).

    격자를 훑는 데 ai.tif 를 촬영일마다 한 번씩 읽는다 (24일 · 10초 남짓). 입력이
    같으면 같은 답이라 한 번 낸 것은 들고 있는다 — 설정 화면이 열릴 때마다 다시 재지 않는다.
    """
    ds = list(dates or _dates())
    key = (tuple(ds), tuple(_mtime(paths.ai_tif(d)) for d in ds), float(r_m), int(n))
    if key in _SUGGEST:
        return [dict(x) for x in _SUGGEST[key]]
    out = _suggest(ds, r_m, n)
    _SUGGEST.clear()                     # 하나면 된다 — 입력이 바뀌면 옛 것은 쓸모가 없다
    _SUGGEST[key] = out
    return [dict(x) for x in out]


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return None


def _suggest(ds, r_m, n):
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

    out = []
    work = dens.copy()
    for _ in range(n):
        i = int(np.argmax(work))
        r0, c0 = np.unravel_index(i, work.shape)
        if work[r0, c0] <= 0:
            break
        e = tr.c + (c0 + 0.5) * tr.a + (r0 + 0.5) * tr.b
        nn = tr.f + (c0 + 0.5) * tr.d + (r0 + 0.5) * tr.e
        lon, lat = _to_lonlat(e, nn)
        # 실제 담김량은 원으로 다시 잰다 (가우시안 어림값을 그대로 쓰지 않는다)
        got = summarize(round(lat, 6), round(lon, 6), r_m, ds)
        out.append({"lat": round(lat, 6), "lon": round(lon, 6), "radius_m": r_m,
                    "severe_ha_sum": round(sum(r["severe_ha"] for r in got["rows"]), 2) if got else 0.0,
                    "level3_days": got["level3_days"] if got else 0,
                    "n_dates": got["n_dates"] if got else 0})
        yy, xx = np.mgrid[0:work.shape[0], 0:work.shape[1]]
        work[((xx - c0) ** 2 + (yy - r0) ** 2) <= (2 * k) ** 2] = 0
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
