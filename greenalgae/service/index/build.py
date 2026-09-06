# -*- coding: utf-8 -*-
"""greenalgae/out/<날짜>/*.tif → greenalgae/data/ndci/index/<날짜>.json + <날짜>_<판정>.png

한 촬영일이 서비스 화면에서 필요한 전부를 한 파일에 담는다. 앱은 GeoTIFF 를 모르고,
서버는 계산을 안 한다 — **화면에서 도는 셈이 없어야 상황실에서 숫자가 흔들리지 않는다.**

판정 방식(`greenalgae/service/methods.py`)마다 한 덩이씩 담고, 마지막에 **두 방식이 얼마나 겹치는지**를
같이 담는다. 경보와 출동 지시는 주 방식 하나만 본다.

    python greenalgae/index.py                # 새로 구운 날짜만
    python greenalgae/index.py --all          # 전부 다시 (눈금·규칙을 바꿨을 때)
    python greenalgae/index.py 20230831
"""
from __future__ import annotations

import glob
import json
import os

import numpy as np

from .. import grade, methods
from ..ops import store
from greenalgae.paths import (ALERT_DIR, INDEX_DIR, KST, OUT_DIR, RAW_ROOT, SRC, bakeable_dates,
                      ensure, index_json, index_png, prob_tif)
from . import raster, zones

MAXDIM = 1800     # 화면 PNG 긴 변 — LTE 로 받는 것을 전제로 진단 뷰어 기본(2000)보다 줄였다
MIN_SPREAD = 0.02  # 물 화소 p1~p99 가 눈금 폭의 이만큼도 안 되면 판정으로 안 본다


# ── 촬영 시각 ────────────────────────────────────────────────────────
# ── 그 날 등급 ──────────────────────────────────────────────────────
DAY_GRADE_FRAC = 0.01          # 수면의 이만큼을 덮어야 그 등급으로 부른다


def _day_grade(grade_ha, water_ha):
    """등급별 면적 → 그 날 등급 하나.

    **그 등급 이상이 수면의 1% 이상을 덮는 가장 높은 등급**을 고른다.
    아무것도 문턱을 못 넘으면 0(없음)이다.

    문턱이 있어야 후처리가 심는 상수 심각 한 조각(400 m²)이 하루를 심각으로
    만들지 못하고, 비율이라 넓은 맑은 물이 짙은 데를 눌러 버리지도 않는다.
    """
    if not water_ha:
        return 0
    need = water_ha * DAY_GRADE_FRAC
    cum = 0.0
    for i in range(len(grade_ha) - 1, 0, -1):     # 심각 → 옅음
        cum += grade_ha[i]
        if cum >= need:
            return i
    return 0


def flight_time(date):
    """비행 시간대 (첫~마지막 프레임 EXIF). 원본이 없으면 None — 날짜만 쓴다.

    ⚠ 프레임 시각을 그대로 믿으면 안 된다. 20230831 첫 프레임의 DateTimeOriginal 은
      **2019-07-22** 다 — 카메라 시계가 안 맞은 채로 찍힌 장이 섞인다. 그래서
      폴더 날짜와 같은 날인 것만 남기고, 양 끝에서 몇 장씩만 읽는다(전부 읽으면 느리다).
    """
    try:
        from greenalgae.capture import read_frame_meta
        fs = sorted(glob.glob(os.path.join(RAW_ROOT, date, "Green", "*.tif")))
        if not fs:
            return None
        pick = fs[:6] + fs[-6:] + fs[::max(len(fs) // 12, 1)]
        want = "%s:%s:%s" % (date[:4], date[4:6], date[6:])
        ts = []
        for f in dict.fromkeys(pick):
            t = read_frame_meta(f)["ts"].split(".")[0]
            if t.startswith(want):
                ts.append(t)
        if not ts:
            return None
        iso = lambda t: t.replace(":", "-", 2).replace(" ", "T") + KST
        return {"start": iso(min(ts)), "end": iso(max(ts)), "frames": len(fs),
                "clock_skew": len(ts) < len(dict.fromkeys(pick))}
    except Exception:
        return None


def _meta(date):
    p = os.path.join(os.path.dirname(raster.path_of(date)), "meta.json")
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


# ── 판정 하나 ────────────────────────────────────────────────────────
def _block(date, d, sites_rows, log, scum=None):
    """판정 한 방식이 그 날 낸 것 — 등급 면적·핫스팟·감시구역·화면 PNG."""
    m = d["method"]
    spec = methods.get(m)
    g = grade.classify(d["val"], m)
    water = d["water"]
    water_op = raster.erode_water(d, grade.SHORE_M)      # 대응 대상 추출용
    v = d["val"][water]
    act = water & (g >= grade.ACT)
    act_in = act & water_op                              # 물가를 깎고도 남는 것

    ha = [round(raster.px_area_ha(d, ((g == i) & water).sum()), 2)
          for i in range(len(grade.NAMES))]
    stat = zones._stat(v)
    wha = round(raster.px_area_ha(d, d["wet"].sum()), 2)
    spots, more = zones.hotspots(d, g, water_op, scum=scum)
    block = {
        "id": m, "label": spec["label"], "short": spec["short"],
        "unit": spec["unit"], "kind": spec["kind"], "note": spec["note"],
        "water_ha": wha,
        # 판정이 실제로 값을 준 물 면적. 규칙식은 수면과 같고, AI 는 게이트만큼 작다.
        "judged_ha": round(raster.px_area_ha(d, water.sum()), 2),
        "grade_ha": ha,
        "act_ha": round(sum(ha[grade.ACT:]), 2),
        "act_inner_ha": round(raster.px_area_ha(d, act_in.sum()), 2),
        "shore_share": (round(float(1 - act_in.sum() / act.sum()), 3)
                        if act.any() else None),
        "severe_ha": ha[grade.SEVERE],
        "value": stat,
        # 이 날의 등급 — **감시구역과 같은 규칙**이다 (`zones.sites`: p90 을 classify).
        #
        # 「면적이 있는 가장 높은 등급」으로 매기면 안 된다. 후처리가 심는 스컴 값은
        # 상수 심각(0.40)이라 400 m² 한 조각만 있어도 그 날이 통째로 심각이 된다
        # (20221021 이 그랬다 — 옅음 9.46 ha 인데 심각 0.04 ha 때문에 심각).
        # 반대로 면적 중앙값으로 매기면 옅은 물이 넓은 날이 「없음」으로 끌려간다
        # (20220812 는 심각이 4.32 ha 인데 없음이 8.70 ha 다).
        #
        # p90 도 안 된다. p90 은 **수면 전체**에서 재는데 회남은 물이 79~113 ha 라
        # 대부분이 맑으면 짙은 쪽이 희석된다 — 20220831 이 그랬다: 심각이 4.43 ha
        # (수면의 5.6%)나 되는데 p90 이 0.177 에 그쳐 「짙음」으로 떨어졌다.
        # 지도는 새빨간데 등급은 짙음이면 상황실이 화면을 안 믿는다.
        #
        # 그래서 **면적으로 잰다** — 그 등급 이상이 수면의 1% 이상을 덮는 가장 높은
        # 등급. 「한 조각이 하루를 심각으로 만드는」 문제는 문턱이 막고, 「넓은 맑은
        # 물이 짙은 데를 눌러 버리는」 문제는 비율이라 안 생긴다.
        #
        #   20221021  심각 0.04 ha(0.05%)  → 문턱 미달 → 보통 (1.77 ha · 2.0%)
        #   20220831  심각 4.43 ha(5.6%)   → 심각
        #   20230904  심각 24.3 ha(21%)    → 심각
        #
        # 비율이라 수역 크기가 달라져도 그대로 쓴다. 화면은 이 값 하나를 받아 쓴다 —
        # 배지·이력표가 각자 세면 같은 날을 세 가지로 부른다.
        "grade": _day_grade(ha, wha),
        # 우선순위는 뽑자마자 매긴다 — 화면이 다시 세면 상황실 숫자가 흔들린다.
        "hotspots": zones.prioritize(spots, m),
        # 점수 순 TOP_N 밖으로 밀린 구역 — 「없던 일」이 아니라 「몇 곳 · 몇 ha 더 있다」로 남긴다
        "hot_more": more,
        "sites": zones.sites(d, g, sites_rows),
        "png": {"0": os.path.basename(index_png(date, m)),
                str(int(grade.SHORE_M)): os.path.basename(index_png(date, m + "_s%d" % grade.SHORE_M))},
    }
    log("    %-12s 심각 %6.2f ha · 대응대상 %6.2f ha · 핫스팟 %2d개%s"
        % (spec["label"], block["severe_ha"], block["act_ha"], len(block["hotspots"]),
           (" (+%d곳 %.2f ha 는 목록 밖)" % (more["n"], more["ha"])) if more["n"] else ""))

    # 물가를 안 깎은 그림과 깎은 그림을 **둘 다** 굽는다 — 화면에서 스위치로 바꾼다
    ensure(INDEX_DIR)
    png, bounds = raster.grade_png(date, m, MAXDIM)
    with open(index_png(date, m), "wb") as f:
        f.write(png)
    png2, _ = raster.grade_png(date, m, MAXDIM, shore_m=grade.SHORE_M)
    with open(index_png(date, m + "_s%d" % grade.SHORE_M), "wb") as f:
        f.write(png2)
    return block, bounds, g


def _usable(d):
    """이 판정이 그 날 쓸 만한가 — **자기 눈금에서 산포가 없으면 판정이 아니다.**

    Chl-a 운영식이 v1 반사율에서 죽는다. 0 이 되지는 않고 **1e-6 µg/L 언저리로
    깔린다** — 20230831 물 화소 p50 2.9e-07 · p99 2.4e-04 µg/L (눈금 0~200 의 0.0001%).
    참조 구현이 실측으로 남긴 그대로다 — *"보정 이전 반사율을 넣으면 0 µg/L 로 붕괴한다.
    배율 문제가 아니다 — 밴드 간 비율이 맞아야 산다"*.

    그래서 "값이 정확히 0" 이 아니라 **선언한 눈금 폭 대비 산포**로 본다. 붙어 있는데
    값이 죽은 레이어를 그대로 띄우면 "여기는 녹조가 없다"로 읽히므로 사유를 남기고 뺀다.
    """
    v = d["val"][d["water"]]
    v = v[np.isfinite(v)]
    if v.size < 500:
        return False, "물 화소가 %d개뿐입니다" % v.size
    lo, hi = np.percentile(v, [1, 99])
    rlo, rhi = grade.value_range(d["method"])
    frac = (hi - lo) / max(rhi - rlo, 1e-12)
    if frac < MIN_SPREAD:
        return False, ("물 화소 p1~p99 가 %.3g~%.3g 로 눈금 폭의 %.4f%% 뿐입니다 — "
                       "이 반사율에서는 식이 성립하지 않습니다" % (lo, hi, frac * 100))
    return True, None


# ── 두 방식 대조 ─────────────────────────────────────────────────────
def _compare(ds, gs, a, b):
    """같은 격자에서 두 판정이 **어디를 같이 짚었나**.

    눈금은 이미 등급 면적이 맞도록 잡혀 있으므로(`grade.py`) 여기 IoU 는
    "얼마나 넓게 잡나"가 아니라 **"같은 넓이를 어디에 그리나"** 를 잰다.
    참조 구현이 정한 비교 규칙이다 — *"면적을 맞춘 뒤 위치를 봅니다"* (map/README.md).
    """
    da, db = ds[a], ds[b]
    # 대조는 **수면 전체**에서 한다. 한쪽이 게이트로 값을 비운 곳(AI)을 빼고 비교하면
    # 비교 영역 자체가 한쪽 판정이라 IoU 가 늘 1 에 가깝게 나온다 — 물어본 것이 아니다.
    common = da["wet"] & db["wet"]
    if not common.any():
        return None
    out = {"a": a, "b": b, "common_ha": round(raster.px_area_ha(da, common.sum()), 2)}
    for key, lo in (("act", grade.ACT), ("severe", grade.SEVERE)):
        # 값이 없는 곳은 등급이 아니다 (NaN 은 digitize 가 최상위로 밀어 올린다).
        ma = common & da["water"] & (gs[a] >= lo)
        mb = common & db["water"] & (gs[b] >= lo)
        uni = (ma | mb).sum()
        out[key] = {
            "iou": round(float((ma & mb).sum() / uni), 3) if uni else None,
            "a_ha": round(raster.px_area_ha(da, ma.sum()), 2),
            "b_ha": round(raster.px_area_ha(da, mb.sum()), 2),
            "both_ha": round(raster.px_area_ha(da, (ma & mb).sum()), 2),
        }
    return out


# ── 수면 집적 (스컴) ─────────────────────────────────────────────────
SCUM_RGBA = (124, 77, 255, 210)      # 그림 색 — 등급 눈금(하늘~빨강)에 없는 보라
                                     # (자홍은 심각 빨강과 붙어 보여 옮겼다 · web/app/js/mapview.js:SCUM_C)


def _scum(date, d0, ds, log=print):
    """그날 수면에 뜬 짙은 집적 — (요약, 마스크). 못 재면 (None, None).

    마스크를 같이 돌려주는 것은 `zones.hotspots` 가 구역마다 겹침을 재야 해서다 —
    같은 판을 두 번 만들면 화면의 스컴 면적과 구역의 스컴 면적이 언젠가 갈린다.

    AI 가 녹조라 한 화소 안에서만 고른다. 육지·그림자·맑은 물은 모델이 이미 뺐다.
    RedEdge 는 굽기에 밴드가 없어 NDCI 로 되살린다(detect.reg_from_ndci).

    규칙식(ndci)이나 RGB 굽기가 없으면 None — 없는 것을 0 으로 적으면 「스컴이
    없었다」로 읽힌다.
    """
    nd = ds.get("ndci")
    if nd is None or nd["val"].shape != d0["val"].shape:
        return None, None
    rgb_p = os.path.join(OUT_DIR, date, "map_rgb.tif")
    if not os.path.exists(rgb_p):
        return None, None
    try:
        import rasterio
        with rasterio.open(rgb_p) as s:
            a = s.read().astype(np.float32)
        if a.shape[1:] != d0["val"].shape:
            return None, None
        from greenalgae.scum import detect as scum_detect
        algae = np.isfinite(d0["val"]) & d0["valid"]
        m = scum_detect.find(algae, a[0], a[1], nd["val"], valid=d0["valid"])
    except Exception as e:                  # 표시일 뿐이라 여기서 색인을 죽이지 않는다
        log("    스컴 건너뜀 — %s" % e)
        return None, None

    ha = round(raster.px_area_ha(d0, int(m.sum())), 2)
    aha = round(raster.px_area_ha(d0, int(algae.sum())), 2)
    out = {"ha": ha, "algae_ha": aha,
           "share": round(100.0 * m.sum() / max(int(algae.sum()), 1), 1),
           "t": scum_detect.SCUM_REG, "png": None}
    try:
        png, _b = raster.scum_png(date, MAXDIM, SCUM_RGBA)
        if png:
            ensure(INDEX_DIR)
            with open(index_png(date, "scum"), "wb") as f:
                f.write(png)
            out["png"] = os.path.basename(index_png(date, "scum"))
    except Exception as e:
        log("    스컴 그림 건너뜀 — %s" % e)
    log("    수면 집적 %6.2f ha · AI 녹조 %6.2f ha 의 %.1f %%" % (ha, aha, out["share"]))
    return out, m


# ── 다시 볼 곳 ───────────────────────────────────────────────────────
def _suspects(d0, g0, ds):
    """구역 목록이 버린 물가 잔챙이 (`zones.suspects`).

    2026-09-04 이전에는 스컴 후처리가 채운 자리를 되짚었다. 후처리를 걷어내면서
    `scum.tif` 가 없어져 이 목록이 통째로 비었는데, 버려지는 덩어리는 그대로였다 —
    그래서 **버리는 쪽**(짙음이상이지만 물가에만 있고 작은 것)을 짚도록 다시 걸었다.

    지수는 규칙식 NDCI 로 잰다 (안팎을 같은 자로). 그 날 규칙식이 없으면 주 판정 값.
    """
    try:
        ndci = (ds.get("ndci") or d0)["val"]
        return zones.suspects(d0, g0, ndci, raster.erode_water(d0, grade.SHORE_M))
    except Exception:                       # 표시일 뿐이라 여기서 색인을 죽이지 않는다
        return []


# ── 한 날 ────────────────────────────────────────────────────────────
def build_one(date, log=print):
    from greenalgae.viewer.render import shore_bias

    ms = raster.available(date)
    if not ms:
        raise SystemExit("%s — 굽기 산출물이 없습니다" % date)
    log("  %s  판정 %s  읽는 중…%s" % (date, "·".join(ms),
        "  (물 마스크 안만 센다)" if os.path.exists(__import__("greenalgae.paths", fromlist=["mask_tif"]).mask_tif("lake")) else ""))

    sites_rows = store.sites()
    ds, gs, blocks, skipped = {}, {}, {}, {}
    bounds = None
    for m in ms:
        d = raster.native(date, m)
        ok, why = _usable(d)
        if not ok:
            skipped[m] = why
            log("    %-12s 제외 — %s" % (methods.get(m)["label"], why))
            continue
        ds[m] = d
    ms = [m for m in ms if m in ds]
    if not ms:
        raise SystemExit("%s — 쓸 수 있는 판정이 없습니다" % date)
    prim = methods.PRIMARY if methods.PRIMARY in ms else ms[0]

    # 스컴을 **핫스팟보다 먼저** 잰다 — 구역마다 겹침을 달아야 하기 때문이다.
    # 주 판정에만 준다: 스컴은 AI 녹조 게이트 안에서 정의되므로 규칙식 블록에는 뜻이 없다.
    scum_info, scum_mask = _scum(date, ds[prim], ds, log)
    for m in ms:
        blocks[m], bounds, gs[m] = _block(date, ds[m], sites_rows, log,
                                          scum=scum_mask if m == prim else None)
    others = [m for m in ms if m not in (prim, "ai_raw")]     # 원판은 대조 상대가 아니다

    rgb, rgb_bounds, rgb_src = raster.rgb_png(date, MAXDIM)
    if rgb:
        with open(index_png(date, "rgb"), "wb") as f:
            f.write(rgb)
        log("    원본 RGB — %s 굽기에서 (%d KB)" % (rgb_src, len(rgb) // 1024))

    d0 = ds[prim]
    idx = {
        "date": date,
        "suspects": _suspects(d0, gs[prim], ds),
        "scum": scum_info,
        "flight": flight_time(date),
        "scale": "fixed",                      # 앱이 "그날 기준" 과 헷갈리지 않게
        "res_m": round(d0["res"], 3),
        "water_ha": blocks[prim]["water_ha"],
        "quality": {
            "count_median": int(np.median(d0["count"][d0["wet"]])),
            "std_median": round(float(np.median(d0["std"][d0["wet"]])), 4),
            "shore_ratio": shore_bias(d0["val"], d0["water"], d0["water"], d0["res"]),
            "cov_frac": _meta(date).get("cov_frac"),
            "frames_used": _meta(date).get("used"),
        },
        "source": SRC,
        "rgb_png": os.path.basename(index_png(date, "rgb")) if rgb else None,
        "rgb_bounds": rgb_bounds,
        "rgb_src": rgb_src if rgb else None,
        # 보기용 0.5 m 판이 있으면 화면은 PNG 대신 타일(/api/rgbtile)로 받는다
        "rgb_tiles": os.path.exists(os.path.join(OUT_DIR, date, "map_rgb_view.tif")),
        "skipped": skipped,
        "shore_m": grade.SHORE_M,
        "primary": prim,
        "methods": blocks,
        "compare": _compare(ds, gs, prim, others[0]) if others else None,
        "bounds": bounds,
    }
    # 의심 덩어리와 겹치는 대응 대상에 표시를 남긴다. **순위에서 빼지 않는다** —
    # 물가라도 넓으면 사람이 나가야 하고, 나가기 전에 「의심」인 것을 알면 된다.
    _mark_suspect(idx)
    if idx["compare"]:
        c = idx["compare"]["act"]
        log("    대조 %s↔%s  짙음이상 IoU %.3f (겹침 %.2f ha)"
            % (idx["compare"]["a"], idx["compare"]["b"], c["iou"] or 0, c["both_ha"]))
    return idx


def _mark_suspect(idx, near_m=40.0):
    """의심 덩어리 가까이에 있는 핫스팟에 `suspect` 를 단다 (순위는 그대로).

    가까움만 본다 — 의심은 작은 조각이고 핫스팟은 그것을 품은 큰 덩어리일 수 있어서,
    포함 관계로 재면 대부분 놓친다. 40 m 는 화면에서 같은 자리로 읽히는 거리다.
    """
    sus = idx.get("suspects") or []
    if not sus:
        return
    for blk in (idx.get("methods") or {}).values():
        for h in blk.get("hotspots") or []:
            hit = None
            for u in sus:
                # 위도 1도 ≈ 111 km · 이 위도에서 경도 1도 ≈ 89 km
                dy = (u["lat"] - h["lat"]) * 111000.0
                dx = (u["lon"] - h["lon"]) * 89000.0
                if (dx * dx + dy * dy) ** 0.5 <= max(near_m, h.get("radius_m") or 0):
                    hit = u["id"]
                    break
            if hit:
                h["suspect"] = hit


# ── 전체 ─────────────────────────────────────────────────────────────
def link_prev(rows):
    """직전 비행과 비교 — 고정 눈금이라야 뜻이 있는 값이다. 주 판정 기준."""
    rows = sorted(rows, key=lambda r: r["date"])
    for i, r in enumerate(rows):
        p = rows[i - 1] if i else None
        r["prev"] = p["date"] if p else None
        a, b = (None, None) if not p else (_prim(p), _prim(r))
        r["delta"] = None if not p else {
            "days": _days(p["date"], r["date"]),
            "act_ha": round(b["act_ha"] - a["act_ha"], 2),
            "severe_ha": round(b["severe_ha"] - a["severe_ha"], 2),
            "act_pct": (None if a["act_ha"] < 0.01 else
                        round((b["act_ha"] - a["act_ha"]) / a["act_ha"] * 100.0, 1)),
            "p90": round(b["value"]["p90"] - a["value"]["p90"], 4),
        }
    return rows


def _prim(r):
    return r["methods"][r["primary"]]


def _days(a, b):
    from datetime import date as D
    f = lambda s: D(int(s[:4]), int(s[4:6]), int(s[6:]))
    return (f(b) - f(a)).days


def run(dates, log=print):
    ensure(INDEX_DIR)
    built = {d: build_one(d, log) for d in dates}
    keep = []
    for d in sorted(set(list(built) + [x for x in _existing() if x not in built])):
        keep.append(built.get(d) or _read(d))
    for r in link_prev(keep):
        with open(index_json(r["date"]), "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
    # 이번에 새로 구운 촬영일은 **지금 걸린 모델 이름 아래로도** 남긴다.
    # 모델을 바꿔 가며 돌려도 앞의 결과가 안 덮이고, 나란히 견줄 수 있다
    # (greenalgae/service/index/bymodel.py · 화면은 모델 › 결과 비교).
    from greenalgae.service.index import bymodel
    for d in built:
        try:
            bymodel.snapshot(d, log=log)
        except OSError as e:
            log("    모델별 보관 실패 %s — %s" % (d, e))
    return [r["date"] for r in keep]


def _shipped_dates():
    """저장소가 **일부러 함께 올린** 색인 촬영일.

    `final` 은 색인을 커밋한다 (9aac8d1 「받으면 그대로 뜨게」) — 굽기 없이 받아도
    화면이 뜨라고 넣은 것이다. 굽기(`greenalgae/out/`)는 추적하지 않으므로, 새로 clone 하면
    「색인 있고 굽기 없음」이 **정상**이다. 그것까지 지우면 화면이 통째로 빈다.

    그래서 git 이 추적하는 색인은 건드리지 않는다. git 이 없거나 저장소가 아니면
    아무것도 안 지운다 (모르면 지우지 않는 쪽).
    """
    import subprocess
    try:
        out = subprocess.run(["git", "ls-files", "--", INDEX_DIR],
                             cwd=os.path.dirname(os.path.dirname(
                                 os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                             capture_output=True, text=True, timeout=20)
        if out.returncode != 0:
            return None
        return {os.path.basename(p)[:8] for p in out.stdout.split() if p.endswith(".json")}
    except Exception:
        return None


def prune(dry=False):
    """굽기가 없어진 촬영일의 색인·경보를 걷어낸다. 지운 날짜 목록을 돌려준다.

    **색인은 굽기의 요약본이다.** 굽기(`greenalgae/out/<날짜>/`)가 없는데 색인만 남아 있으면
    화면은 그 날을 정상으로 그리지만 눌러도 원본이 없다 — 면적·핫스팟·경보가
    근거 없이 떠 있는 상태다. 촬영일을 빼거나 out/ 을 지우면 바로 이렇게 된다.

    그래서 색인을 만들 때마다(`greenalgae/index.py`) 맨 먼저 이 정리를 돌린다.

    ⚠ **저장소가 함께 올린 색인은 빼고 센다** (`_shipped_dates`). 그건 굽기 없이
    받아도 화면이 뜨라고 일부러 넣은 것이라, 지우면 새로 clone 한 사람의 화면이
    통째로 빈다. 지우는 것은 **이 PC 에서 만든 색인 중 굽기가 사라진 것**뿐이다.

    지우는 것 — `<날짜>.json` · `<날짜>_*.png` (미리보기) · 경보 `<날짜>.json`
    """
    have = set(bakeable_dates())
    shipped = _shipped_dates()
    if shipped is None:                       # git 을 못 읽으면 아무것도 안 지운다
        return []
    have |= shipped
    gone = sorted(d for d in _existing() if d not in have)
    if dry or not gone:
        return gone
    for d in gone:
        for p in [index_json(d)] + glob.glob(os.path.join(INDEX_DIR, d + "_*.png"))                  + [os.path.join(ALERT_DIR, d + ".json")]:
            try:
                os.remove(p)
            except OSError:
                pass
    return gone


def relink():
    """굽지 않고 색인끼리 직전 비행만 다시 잇는다 — 촬영일을 빼서 색인 파일을 지웠을 때.
    바뀐 날짜만 다시 쓰고 그 목록을 돌려준다 (경보는 그 날들만 다시 판정하면 된다)."""
    changed = []
    for r in link_prev([_read(d) for d in _existing()]):
        s = json.dumps(r, ensure_ascii=False, indent=1)
        with open(index_json(r["date"]), encoding="utf-8") as f:
            if f.read() == s:
                continue
        with open(index_json(r["date"]), "w", encoding="utf-8") as f:
            f.write(s)
        changed.append(r["date"])
    return changed


def _existing():
    if not os.path.isdir(INDEX_DIR):
        return []
    return [f[:-5] for f in os.listdir(INDEX_DIR) if f.endswith(".json")]


def _read(date):
    with open(index_json(date), encoding="utf-8") as f:
        return json.load(f)
