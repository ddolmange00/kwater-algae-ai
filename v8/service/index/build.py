# -*- coding: utf-8 -*-
"""v8/out/<날짜>/*.tif → v8/data/ndci/index/<날짜>.json + <날짜>_<판정>.png

한 촬영일이 서비스 화면에서 필요한 전부를 한 파일에 담는다. 앱은 GeoTIFF 를 모르고,
서버는 계산을 안 한다 — **화면에서 도는 셈이 없어야 상황실에서 숫자가 흔들리지 않는다.**

판정 방식(`v8/service/methods.py`)마다 한 덩이씩 담고, 마지막에 **두 방식이 얼마나 겹치는지**를
같이 담는다. 경보와 출동 지시는 주 방식 하나만 본다.

    python v8/index.py                # 새로 구운 날짜만
    python v8/index.py --all          # 전부 다시 (눈금·규칙을 바꿨을 때)
    python v8/index.py 20230831
"""
from __future__ import annotations

import glob
import json
import os

import numpy as np

from .. import grade, methods
from ..ops import store
from v8.paths import INDEX_DIR, KST, RAW_ROOT, SRC, ensure, index_json, index_png
from . import raster, zones

MAXDIM = 1800     # 화면 PNG 긴 변 — LTE 로 받는 것을 전제로 진단 뷰어 기본(2000)보다 줄였다
MIN_SPREAD = 0.02  # 물 화소 p1~p99 가 눈금 폭의 이만큼도 안 되면 판정으로 안 본다


# ── 촬영 시각 ────────────────────────────────────────────────────────
def flight_time(date):
    """비행 시간대 (첫~마지막 프레임 EXIF). 원본이 없으면 None — 날짜만 쓴다.

    ⚠ 프레임 시각을 그대로 믿으면 안 된다. 20230831 첫 프레임의 DateTimeOriginal 은
      **2019-07-22** 다 — 카메라 시계가 안 맞은 채로 찍힌 장이 섞인다. 그래서
      폴더 날짜와 같은 날인 것만 남기고, 양 끝에서 몇 장씩만 읽는다(전부 읽으면 느리다).
    """
    try:
        from v8.capture import read_frame_meta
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
def _block(date, d, sites_rows, log):
    """판정 한 방식이 그 날 낸 것 — 등급 면적·핫스팟·감시지점·화면 PNG."""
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
    block = {
        "id": m, "label": spec["label"], "short": spec["short"],
        "unit": spec["unit"], "kind": spec["kind"], "note": spec["note"],
        "water_ha": round(raster.px_area_ha(d, d["wet"].sum()), 2),
        # 판정이 실제로 값을 준 물 면적. 규칙식은 수면과 같고, AI 는 게이트만큼 작다.
        "judged_ha": round(raster.px_area_ha(d, water.sum()), 2),
        "grade_ha": ha,
        "act_ha": round(sum(ha[grade.ACT:]), 2),
        "act_inner_ha": round(raster.px_area_ha(d, act_in.sum()), 2),
        "shore_share": (round(float(1 - act_in.sum() / act.sum()), 3)
                        if act.any() else None),
        "severe_ha": ha[grade.SEVERE],
        "value": zones._stat(v),
        "hotspots": zones.hotspots(d, g, water_op),
        "sites": zones.sites(d, g, sites_rows),
        "png": {"0": os.path.basename(index_png(date, m)),
                str(int(grade.SHORE_M)): os.path.basename(index_png(date, m + "_s%d" % grade.SHORE_M))},
    }
    log("    %-12s 심각 %6.2f ha · 대응대상 %6.2f ha · 핫스팟 %2d개"
        % (spec["label"], block["severe_ha"], block["act_ha"], len(block["hotspots"])))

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


# ── 한 날 ────────────────────────────────────────────────────────────
def build_one(date, log=print):
    from v8.viewer.render import shore_bias

    ms = raster.available(date)
    if not ms:
        raise SystemExit("%s — 굽기 산출물이 없습니다" % date)
    log("  %s  판정 %s  읽는 중…" % (date, "·".join(ms)))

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
        blocks[m], bounds, gs[m] = _block(date, d, sites_rows, log)
    ms = [m for m in ms if m in blocks]
    if not ms:
        raise SystemExit("%s — 쓸 수 있는 판정이 없습니다" % date)
    prim = methods.PRIMARY if methods.PRIMARY in ms else ms[0]
    others = [m for m in ms if m not in (prim, "ai_raw")]     # 원판은 대조 상대가 아니다

    rgb, rgb_bounds, rgb_src = raster.rgb_png(date, MAXDIM)
    if rgb:
        with open(index_png(date, "rgb"), "wb") as f:
            f.write(rgb)
        log("    원본 RGB — %s 굽기에서 (%d KB)" % (rgb_src, len(rgb) // 1024))

    d0 = ds[prim]
    idx = {
        "date": date,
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
        "skipped": skipped,
        "shore_m": grade.SHORE_M,
        "primary": prim,
        "methods": blocks,
        "compare": _compare(ds, gs, prim, others[0]) if others else None,
        "bounds": bounds,
    }
    if idx["compare"]:
        c = idx["compare"]["act"]
        log("    대조 %s↔%s  짙음이상 IoU %.3f (겹침 %.2f ha)"
            % (idx["compare"]["a"], idx["compare"]["b"], c["iou"] or 0, c["both_ha"]))
    return idx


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
    return [r["date"] for r in keep]


def _existing():
    if not os.path.isdir(INDEX_DIR):
        return []
    return [f[:-5] for f in os.listdir(INDEX_DIR) if f.endswith(".json")]


def _read(date):
    with open(index_json(date), encoding="utf-8") as f:
        return json.load(f)
