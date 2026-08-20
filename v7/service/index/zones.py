# -*- coding: utf-8 -*-
"""어디로 사람을 보낼 것인가 — 핫스팟과 감시지점.

구역을 미리 그어 두지 않았다. 대청호 회남수역의 공식 구역 경계를 아직 못 받았고,
없는 경계를 지어내면 그 위에 쌓는 면적·경보가 전부 지어낸 값이 된다.
대신 **판정에서 직접 뽑는다.**

    핫스팟   짙음(등급 3) 이상이 붙어 있는 덩어리 → 하나가 출동 지시 하나
    감시지점 취수탑처럼 "여기 오면 안 되는 곳" → 거리와 반경 안 상태

구역 경계 자료가 들어오면 여기에 `zone_stats()` 를 더하면 된다 — 부르는 쪽(build.py)은
목록만 받아 쓴다.
"""
from __future__ import annotations

import numpy as np

from .. import grade
from . import raster

MIN_HA = 0.05          # 이보다 작은 덩어리는 지시로 안 만든다 (배 한 척 나갈 값이 아니다)
TOP_N = 12
NEAR_M = 800.0         # 감시지점에서 이 안쪽의 심각구역까지는 거리를 재서 알린다


def _stat(v):
    return {"p50": round(float(np.median(v)), 4),
            "p90": round(float(np.percentile(v, 90)), 4),
            "max": round(float(v.max()), 4)}


# ── 핫스팟 ───────────────────────────────────────────────────────────
def hotspots(d, g, water_op):
    """짙음 이상 연결 덩어리 → 면적 큰 순 상위 TOP_N.

    `water_op` 는 물가를 깎은 마스크다 — 이 좌표로 사람이 나가기 때문(`grade.SHORE_M`).
    """
    from scipy import ndimage

    m = (g >= grade.ACT) & water_op
    if not m.any():
        return []
    lab, n = ndimage.label(m, structure=np.ones((3, 3), np.uint8))
    if n == 0:
        return []

    min_px = int(round(MIN_HA * 10000.0 / (d["res"] ** 2)))
    sizes = np.bincount(lab.ravel())
    order = [i for i in np.argsort(sizes)[::-1] if i > 0 and sizes[i] >= min_px][:TOP_N]

    out = []
    for rank, i in enumerate(order, 1):
        sel = lab == i
        rows, cols = np.nonzero(sel)
        v = d["val"][sel]
        # 대표 좌표는 무게중심이 아니라 **가장 짙은 화소** — 배를 댈 곳이라
        # 도넛 모양이면 무게중심은 물 위가 아닐 수도 있다.
        k = int(np.argmax(v))
        e, nn = raster.to_utm(d, [cols[k], cols.mean()], [rows[k], rows.mean()])
        lon, lat = raster.to_lonlat(d, e, nn)
        ha = raster.px_area_ha(d, sel.sum())
        out.append({
            "id": "H%d" % rank,
            "lat": round(float(lat[0]), 6), "lon": round(float(lon[0]), 6),
            "ha": round(ha, 2),
            "radius_m": int(round((ha * 10000.0 / np.pi) ** 0.5)),
            "grade": int(g[sel].max()),
            "value": _stat(v),
            "count_median": int(np.median(d["count"][sel])),
            "std_median": round(float(np.median(d["std"][sel])), 4),
            "utm": [round(float(e[0]), 1), round(float(nn[0]), 1)],
        })
    return out


# ── 감시지점 ─────────────────────────────────────────────────────────
def sites(d, g, rows):
    """지점별 반경 안 상태 + 심각구역까지의 거리."""
    if not rows:
        return []
    se, sn = raster.from_lonlat(d, [r["lon"] for r in rows], [r["lat"] for r in rows])

    sev = (g >= grade.SEVERE) & d["water"]
    sr, sc = np.nonzero(sev)
    if sr.size > 60000:                       # 거리 최소값만 필요하므로 솎아도 된다
        k = np.linspace(0, sr.size - 1, 60000).astype(int)
        sr, sc = sr[k], sc[k]
    if sr.size:
        se2, sn2 = raster.to_utm(d, sc, sr)

    ys, xs = np.mgrid[0:d["shape"][0], 0:d["shape"][1]]
    pe, pn = raster.to_utm(d, xs, ys)

    out = []
    for r, e0, n0 in zip(rows, se, sn):
        rad = float(r.get("radius_m", 300))
        near = ((pe - e0) ** 2 + (pn - n0) ** 2) <= rad * rad
        m = near & d["water"]
        item = dict(r)
        # 반경 안 **수면**은 물 밴드가 정한다. 판정 영역(`water`)으로 세면 AI 처럼
        # 녹조가 아닌 물에 값을 안 주는 판정에서 "반경 안 수면"이 녹조 면적이 된다.
        item["water_ha"] = round(raster.px_area_ha(d, (near & d["wet"]).sum()), 2)
        if m.sum() >= 50:
            v = d["val"][m]
            item["value"] = _stat(v)
            item["grade"] = int(grade.classify(np.percentile(v, 90), d["method"]))
            item["act_ha"] = round(raster.px_area_ha(d, (m & (g >= grade.ACT)).sum()), 2)
            item["severe_ha"] = round(raster.px_area_ha(d, (m & (g >= grade.SEVERE)).sum()), 2)
        else:
            item["grade"] = None                # 반경 안에 물이 없다 = 판정할 것이 없다
            item["act_ha"] = item["severe_ha"] = 0.0
        if sr.size:
            dist = float(np.sqrt(((se2 - e0) ** 2 + (sn2 - n0) ** 2).min()))
            item["severe_m"] = int(round(dist)) if dist <= NEAR_M else None
        else:
            item["severe_m"] = None
        out.append(item)
    return out
