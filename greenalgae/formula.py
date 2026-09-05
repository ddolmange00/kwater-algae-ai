# -*- coding: utf-8 -*-
"""기존 회귀식 vs AI — **같은 날 · 같은 물 · 같은 면적**에서 어디를 그리나.

    python greenalgae/formula.py 20220831
    python greenalgae/formula.py 20220831 --out report/formula
    python greenalgae/formula.py 20220831 --variant raw     후처리 없는 판만

## 왜 이 비교가 어려운가 — 단위가 다르다

    회남 13항식   µg/L        농도를 맞히려고 만든 식 (5밴드 로그회귀)
    NDCI · AI     무차원      "여기가 더 짙다" 만 말하는 지수

농도와 지수는 눈금이 없어서 값끼리 못 견준다. 그래서 참조 구현이 정한 규칙이 있다 —
*"단위가 다르니 **면적을 맞춘 뒤 위치를 봅니다**"* (`map/README.md:134`). 면적을 안 맞추면
"어느 식이 더 넓게 잡나"만 보이고, 정작 궁금한 **"같은 넓이를 어디에 그리나"** 가 안 보인다.

여기서 하는 일이 그것이다. AI 가 대응 대상이라 한 화소 수 N 을 세고, 회남식 상위 N 화소를
잘라 **면적이 같은 두 판**을 만든 뒤 겹침을 본다.

## AI 는 판이 둘이다 — 스컴 후처리 전 · 후

⑤ 후처리(`scum/apply.py`)는 판정이 비워 둔 흰 구멍을 심각값으로 채운다. 그러면 **N 이
바뀐다** — 그리고 N 이 바뀌면 대조군인 회남식 상위 N 컷도 같이 바뀌어서 겹침(IoU)·물가
편중이 통째로 다른 판이 된다 (`docs/SCUM.md`: 판정 47.6→49.2 ha · 심각 3.0→4.6 ha).

예전에는 그냥 `ai.tif` 하나를 읽었다. 그런데 후처리는 그 파일을 **제자리에서 덮으므로**,
같은 명령이 apply.py 를 돌렸느냐 아니냐에 따라 다른 것을 재고도 표에는 똑같이 "AI 판정"
이라고 찍혔다. 그래서 두 판을 **따로 재고 따로 남긴다**.

    raw    후처리 없음   ai_orig.tif 가 있으면 그쪽 · 없으면 ai.tif
    scum   후처리 있음   raw 에 detect.find → detect.overlay 를 **메모리에서** 다시 밟은 것

`scum` 을 파일이 아니라 메모리에서 만드는 이유: 파일을 읽으면 검증 결과가 "그 PC 에서
apply.py 를 돌렸나" 라는 파이프라인 상태에 묶인다. 규칙은 순수하므로(`scum/detect.py`)
여기서 다시 밟으면 같은 판이 나오고, apply.py 를 안 돌린 촬영일도 두 판이 다 나온다.

**두 판은 물 범위가 다르다.** 후처리는 물마스크가 밀어낸 화소를 되돌리므로(`water ← 1`)
비교 풀 자체가 커진다. 그래서 판마다 제 풀·제 N·제 회남식 컷을 따로 잡는다 — 풀을 하나로
고정하면 후처리가 되찾은 곳이 통째로 빠져 두 판이 같아 보인다. 대신 되찾은 곳 중 **회남식
쪽이 물로 안 보는 부분**(비교 불가)을 따로 세어 남긴다.

## 굽기가 둘인 이유

회남식은 로그항이라 **밴드 간 비율**이 맞아야 산다. 지금 기본 굽기(v1 반사율)는 상대반사율
이라 그 조건을 못 맞춰 물 화소가 전부 0 µg/L 로 깔린다 — 색인도 자동으로 뺀다
(`service/index/build.py:_usable`). 그래서 회남식은 map-tool 보정 반사율 굽기에서 읽는다.

    python greenalgae/build.py 20220831 --frames maptool --out greenalgae/out_mt     회남식이 사는 굽기
    python greenalgae/build.py 20220831                                       AI 가 사는 굽기 (v1)

20220831 실측 — v1 물화소 중앙 **1.4e-06 µg/L** (죽음) · map-tool 중앙 **13.2 µg/L** (삶).

두 굽기는 격자 원점이 1.8 m 어긋나 있어서 회남식을 AI 격자로 **재투영해서** 겹친다.
비교는 두 굽기가 **다 물이라고 한 화소**에서만 한다 — 물 범위가 다르면 위치 비교가 아니라
물마스크 비교가 되어 버린다.

## 무엇을 남기나

    formula_vs_ai_<날짜>.json        판별 면적 · 겹침(IoU) · 물가 10 m 편중 · 두 판의 차이
    <날짜>_<판>_1_rgb.png …          판마다 한 벌 (판 = raw · scum)
    <날짜>_scum_7_fill.png           후처리가 더한 곳만 (비교 안/밖을 색으로 가른다)

⚠ 절대 농도는 여전히 못 믿는다 (2022 카메라 밴드계수 미확정 — `compose/maptool/calib/`).
  **순서**(어디가 더 짙은가)만 쓴다. 이 비교가 쓰는 것도 순서뿐이다 — 상위 N 화소.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject
from scipy import ndimage as ndi

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from greenalgae import paths                     # noqa: E402
from greenalgae.console import use_stdout_utf8   # noqa: E402
from greenalgae.paths import OUT_DIR             # noqa: E402
from greenalgae.scum import detect as scum_detect, mask as scum_mask   # noqa: E402
from greenalgae.service import grade             # noqa: E402

use_stdout_utf8()

MT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out_mt")
SHORE_M = 10.0        # 물가 편중을 재는 띠 폭 (팀 분석과 같은 10 m)

VARIANTS = ("raw", "scum")
LABELS = {"raw": "AI 판정 (후처리 없음)", "scum": "AI 판정 (스컴 후처리)"}


def _read(path, layers=None):
    with rasterio.open(path) as d:
        arr = d.read()
        prof = d.profile
        names = list(d.descriptions)
    return arr, prof, names


def _to_grid(src, src_prof, ref_prof, resampling):
    """`src` (h,w) 를 기준 격자로 재투영한다."""
    dst = np.zeros((ref_prof["height"], ref_prof["width"]), np.float32)
    reproject(source=src, destination=dst,
              src_transform=src_prof["transform"], src_crs=src_prof["crs"],
              dst_transform=ref_prof["transform"], dst_crs=ref_prof["crs"],
              resampling=resampling, src_nodata=np.nan, dst_nodata=np.nan)
    return dst


def _shore_band(water, res_m, width_m=SHORE_M):
    """물가에서 `width_m` 안쪽 띠 — 물·육지가 섞인 화소에서 지수가 치솟는 자리다."""
    d = ndi.distance_transform_edt(water) * res_m
    return water & (d <= width_m)


def _topn(val, mask, n):
    """`mask` 안에서 값이 큰 순으로 n 화소 — 면적을 맞추는 방법."""
    out = np.zeros_like(mask)
    v = np.where(mask, val, -np.inf)
    if n <= 0:
        return out
    n = min(n, int(mask.sum()))
    idx = np.argpartition(v.ravel(), -n)[-n:]
    out.ravel()[idx] = True
    return out & mask


# ── AI 두 판 ─────────────────────────────────────────────────────────

def _raw_ai_path(date, v1_dir):
    """후처리가 **닿지 않은** 판정.

    ★ 여기가 함정이다. `scum/apply.py` 는 `ai.tif` 를 제자리에서 덮고 원본을 `ai_orig.tif`
      로 떠 둔다. 그러니 후처리를 한 번이라도 돌린 촬영일에서 `ai.tif` 를 읽으면 그건
      **이미 심어진 판**이다 — 원본 백업이 있으면 그쪽이 'raw' 다.
    """
    orig = os.path.join(v1_dir, date, "ai_orig.tif")
    return orig if os.path.exists(orig) else os.path.join(v1_dir, date, "ai.tif")


def _scum_variant(date, v1_dir, ai, nd, ref_prof, region, white, value, px_ha, log):
    """스컴 후처리가 붙은 판정을 메모리에서 만든다 → (밴드 5개, 채운 곳, 기록).

    찾는 규칙도 심는 규칙도 `scum/detect.py` 한 곳이라, apply.py 가 파일로 굽는 것과 같은
    판이 나온다. 물 마스크가 없으면 만들 수 없으므로 (None, None, 사유) 로 물러난다 —
    후처리 없는 판만이라도 내는 편이 통째로 죽는 것보다 낫다.
    """
    info = {"white_t": paths.SCUM_WHITE if white is None else float(white),
            "value": paths.SCUM_VALUE if value is None else float(value),
            "region": region or paths.REGION}

    rgb1_p = os.path.join(v1_dir, date, "map_rgb.tif")
    if not os.path.exists(rgb1_p):
        info["skipped"] = "map_rgb.tif 없음 (%s)" % rgb1_p
        return None, None, info

    # 유효영역 — apply.py 와 같은 규칙 (굽기가 실제로 값을 채운 곳).
    rgb1, _, _ = _read(rgb1_p)
    valid = np.isfinite(nd[0]) & (nd[4] > 0)
    if rgb1.shape[0] >= 4:
        valid &= rgb1[3] > 0

    ref_grid = (abs(ref_prof["transform"].a), ref_prof["transform"].c,
                ref_prof["transform"].f, ref_prof["height"], ref_prof["width"])
    lake = scum_mask.load("lake", ref_grid, region)
    if lake is None:
        info["skipped"] = ("물 마스크 없음 (%s) — python greenalgae/scum/mask.py --draft"
                           % (paths.mask_tif("lake", region), date))
        return None, None, info

    # 기준이 바뀌었다 (2026-09-05) — 가시광 흰색이 아니라 **물마스크 두 장의 차**다.
    # 모델은 수면이라 하고 NDWI 는 육지라 한 곳이 NIR 이 튄 자리다 (detect.find 머리말).
    # `white_t` 는 옛 손잡이라 안 먹지만, 표에 남는 값이라 지우지 않는다.
    from greenalgae.scum import apply as scum_apply
    scum = scum_detect.find(ai[3] > 0.5,          # 모델 물 (ai.tif 의 water)
                            nd[3] > 0.5,          # NDWI 물 (score.tif 의 water)
                            prob=scum_apply._prob(date, valid.shape),
                            valid=valid, lake=lake)
    bands, fill = scum_detect.overlay([ai[i] for i in range(5)], scum, info["value"])
    info["found_ha"] = round(float(scum.sum()) * px_ha, 3)
    info["filled_ha"] = round(float(fill.sum()) * px_ha, 3)
    return bands, fill, info


# ── 한 판 재기 ───────────────────────────────────────────────────────

def _measure(vid, ai_v, ai_w, ch_v, ch_w, nd_v, res_m, resp):
    """한 판을 회남식과 견준다 → (숫자, 그림에 쓸 마스크들).

    풀(`water`)을 판마다 다시 잡는 것이 요점이다 — 후처리는 물마스크가 밀어낸 화소를
    되돌리므로 풀을 raw 로 고정하면 되찾은 곳이 통째로 빠져 두 판이 같아 보인다.
    """
    water = ai_w & ch_w & np.isfinite(ch_v) & np.isfinite(ai_v)
    px_ha = res_m * res_m / 10000.0
    if not water.any():
        return None, None

    ai_hit = water & (ai_v >= resp)
    nd_hit = water & (nd_v >= resp)
    n = int(ai_hit.sum())
    ch_hit = _topn(ch_v, water, n)       # ← 면적을 AI 에 맞춘 회남식 상위 N
    shore = _shore_band(water, res_m)

    def stat(m, name):
        a = int(m.sum())
        return {"name": name, "px": a, "ha": round(a * px_ha, 3),
                "water_pct": round(100.0 * a / max(int(water.sum()), 1), 2),
                "shore_pct": round(100.0 * float((m & shore).sum()) / max(a, 1), 1)}

    inter = int((ai_hit & ch_hit).sum())
    union = int((ai_hit | ch_hit).sum())
    rows = [stat(ch_hit, "회남 13항식 (면적 맞춤 상위 N)"),
            stat(nd_hit, "규칙식 NDCI"), stat(ai_hit, LABELS[vid])]

    # 물가 편중은 **바탕과 견줘야** 뜻이 있다. 좁고 구불구불한 수역이면 물 전체가 이미
    # 물가에 가까워서, 아무 데나 찍어도 물가 비중이 높게 나온다.
    wv = ch_v[water]
    res = {"id": vid, "label": LABELS[vid],
           "water_ha": round(int(water.sum()) * px_ha, 2),
           "shore_baseline_pct": round(100.0 * float(shore.sum()) / max(int(water.sum()), 1), 1),
           "chla_ugL": {k: round(float(np.percentile(wv, q)), 3)
                        for k, q in (("p1", 1), ("p50", 50), ("p90", 90), ("p99", 99))},
           "chla_cut_ugL": round(float(ch_v[ch_hit].min()) if n else 0.0, 2),
           "methods": rows,
           "overlap": {"iou": round(inter / max(union, 1), 4),
                       "shared_ha": round(inter * px_ha, 3),
                       "only_formula_ha": round(int((ch_hit & ~ai_hit).sum()) * px_ha, 3),
                       "only_ai_ha": round(int((ai_hit & ~ch_hit).sum()) * px_ha, 3)}}
    return res, {"water": water, "ch_hit": ch_hit, "ai_hit": ai_hit}


def _log_variant(res, log):
    log("\n  ── %s ──" % res["label"])
    log("    같은 물 %.1f ha · 물가 10 m 바탕 %.1f%%"
        % (res["water_ha"], res["shore_baseline_pct"]))
    log("    회남식 물화소 µg/L   p1 %(p1).2f · 중앙 %(p50).2f · p90 %(p90).2f · p99 %(p99).2f"
        % res["chla_ugL"])
    log("    %-30s %8s %8s %10s" % ("판정", "면적(ha)", "수면%", "물가10m%"))
    for r in res["methods"]:
        log("    %-30s %8.2f %8.1f %10.1f" % (r["name"], r["ha"], r["water_pct"], r["shore_pct"]))
    o = res["overlap"]
    log("    겹침 — IoU %.3f · 공통 %.2f ha · 기존식만 %.2f ha · AI만 %.2f ha"
        % (o["iou"], o["shared_ha"], o["only_formula_ha"], o["only_ai_ha"]))


def run(date, v1_dir=OUT_DIR, mt_dir=MT_DIR, out_dir="report/formula",
        region=None, white=None, value=None, want=VARIANTS, log=print):
    ai_p = _raw_ai_path(date, v1_dir)
    nd_p = os.path.join(v1_dir, date, "score.tif")
    ch_p = os.path.join(mt_dir, date, "chla.tif")
    rgb_p = os.path.join(mt_dir, date, "map_rgb.tif")
    for p in (ai_p, nd_p, ch_p, rgb_p):
        if not os.path.exists(p):
            raise SystemExit(
                "없습니다: %s\n  회남식 굽기:  python greenalgae/build.py %s --frames maptool --out greenalgae/out_mt"
                "\n  AI 판정   :  python greenalgae/detect/infer.py %s" % (p, date, date))

    ai, ref, _ = _read(ai_p)              # 기준 격자 = AI 가 사는 v1 굽기
    nd, _, _ = _read(nd_p)
    ch, chp, _ = _read(ch_p)
    rgb, rgbp, _ = _read(rgb_p)

    res_m = abs(ref["transform"].a)
    px_ha = res_m * res_m / 10000.0
    nd_v = nd[0]
    ch_v = _to_grid(np.where(ch[3] > 0.5, ch[0], np.nan), chp, ref, Resampling.bilinear)
    ch_w = _to_grid((ch[3] > 0.5).astype(np.float32), chp, ref, Resampling.nearest) > 0.5

    br_ai = grade.breaks("ai")           # (-0.03, 0.03, 0.10, 0.20)
    resp = float(br_ai[2])               # 대응 대상 기준선

    log("\n%s — 격자 %.1f m · 대응 기준선 %.2f" % (date, res_m, resp))
    log("  raw 판정 원본: %s" % os.path.basename(ai_p))

    # ── 판 두 개를 세운다 ──
    plates = [{"id": "raw", "bands": [ai[i] for i in range(5)], "fill": None}]
    scum_info = {"requested": "scum" in want}
    if "scum" in want:
        bands, fill, scum_info = _scum_variant(
            date, v1_dir, ai, nd, ref, region, white, value, px_ha, log)
        scum_info["requested"] = True
        if bands is None:
            log("  [건너뜀] 스컴 후처리 판 — %s" % scum_info["skipped"])
        else:
            log("  스컴 %.1f ha 중 판정이 비워 둔 %.1f ha 를 심었다 (흰색 ≥ %.2f · 값 %.2f)"
                % (scum_info["found_ha"], scum_info["filled_ha"],
                   scum_info["white_t"], scum_info["value"]))
            plates.append({"id": "scum", "bands": bands, "fill": fill})
    if "raw" not in want:
        plates = [p for p in plates if p["id"] != "raw"]

    out = {"date": date, "res_m": res_m, "threshold_ai": resp,
           "raw_source": os.path.basename(ai_p), "scum": scum_info, "variants": {}}
    masks = {}
    for p in plates:
        r, m = _measure(p["id"], p["bands"][0], p["bands"][3] > 0.5,
                        ch_v, ch_w, nd_v, res_m, resp)
        if r is None:
            log("  [건너뜀] %s — 두 굽기가 다 물이라고 한 화소가 없다" % LABELS[p["id"]])
            continue
        out["variants"][p["id"]] = r
        masks[p["id"]] = m
        _log_variant(r, log)

    if not out["variants"]:
        raise SystemExit("겹치는 물 화소가 없다 — 좌표가 어긋났는지 확인할 것")

    # ── 두 판의 차이 — 후처리가 무엇을 바꿨나 ──
    if {"raw", "scum"} <= set(out["variants"]):
        out["delta"] = _delta(out, masks, plates, ch_w, px_ha, log)

    os.makedirs(out_dir, exist_ok=True)
    jp = os.path.join(out_dir, "formula_vs_ai_%s.json" % date)
    figs = {}
    for p in plates:
        if p["id"] not in masks:
            continue
        m = masks[p["id"]]
        figs[p["id"]] = _figures(date, p["id"], rgb, rgbp, ref, m["water"], ch_v,
                                 m["ch_hit"], m["ai_hit"], out["variants"][p["id"]], out_dir)
        if p["fill"] is not None:
            figs[p["id"]].append(_fill_figure(date, rgb, rgbp, ref, p["fill"], ch_w,
                                              m["water"], out_dir))
    out["figures"] = figs
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    log("\n  → %s" % jp)
    for v in figs.values():
        for f in v:
            log("  → %s" % f)
    return out


def _delta(out, masks, plates, ch_w, px_ha, log):
    """후처리 전/후의 차이 — 되찾은 곳이 **비교 대상 안인지 밖인지**까지 가른다.

    되찾은 곳 대부분은 물마스크가 밀어낸 자리다. 그런데 회남식 굽기도 같은 NDWI 를 쓰므로
    거기를 물로 안 볼 때가 많다. 그런 화소는 "회남식과 견줄 수 없는 곳"이라 겹침 숫자에
    안 들어간다 — 숨기면 후처리 효과를 과대·과소로 읽게 되므로 따로 센다.
    """
    fill = next(p["fill"] for p in plates if p["id"] == "scum")
    raw, scum = out["variants"]["raw"], out["variants"]["scum"]
    in_cmp = int((fill & ch_w).sum())
    d = {"ai_ha": round(scum["methods"][2]["ha"] - raw["methods"][2]["ha"], 3),
         "water_pool_ha": round(scum["water_ha"] - raw["water_ha"], 2),
         "iou": round(scum["overlap"]["iou"] - raw["overlap"]["iou"], 4),
         "shore_pct": round(scum["methods"][2]["shore_pct"] - raw["methods"][2]["shore_pct"], 1),
         "filled_in_compare_ha": round(in_cmp * px_ha, 3),
         "filled_outside_compare_ha": round(int((fill & ~ch_w).sum()) * px_ha, 3)}
    log("\n  ── 후처리가 바꾼 것 (scum − raw) ──")
    log("    대응 면적 %+.2f ha · 비교 풀 %+.2f ha · IoU %+.4f · 물가비중 %+.1f%%p"
        % (d["ai_ha"], d["water_pool_ha"], d["iou"], d["shore_pct"]))
    log("    되찾은 곳 중 회남식도 물로 본 곳 %.2f ha · 회남식이 물로 안 본 곳 %.2f ha"
        % (d["filled_in_compare_ha"], d["filled_outside_compare_ha"]))
    log("      (뒤쪽은 견줄 상대가 없어 겹침 숫자에 안 들어간다 — 없는 것이 아니라 비교 밖이다)")
    return d


# ── 그림 ─────────────────────────────────────────────────────────────
# 발표 장표가 자기 서체·자기 제목을 쓰므로, 여기서는 **판만** 굽는다. matplotlib 이
# 제목까지 그리면 장표 안에서 서체가 두 벌로 갈린다. 숫자는 JSON 으로 넘긴다.

def _stretch(rgb_g):
    lo, hi = np.nanpercentile(rgb_g, [1.0, 99.3])
    return np.nan_to_num(np.clip((rgb_g - lo) / max(hi - lo, 1e-6), 0, 1))


def _bbox(mask, pad=24):
    ys, xs = np.where(mask)
    return (slice(max(ys.min() - pad, 0), min(ys.max() + pad, mask.shape[0])),
            slice(max(xs.min() - pad, 0), min(xs.max() + pad, mask.shape[1])))


def _hot_window(diff, size=340):
    """의견이 가장 많이 갈리는 정사각 구간 — 확대해서 보여줄 자리."""
    from scipy.ndimage import uniform_filter
    k = min(size, min(diff.shape) - 1)
    dens = uniform_filter(diff.astype(np.float32), k, mode="constant")
    cy, cx = np.unravel_index(int(np.argmax(dens)), dens.shape)
    h = k // 2
    y0 = int(np.clip(cy - h, 0, diff.shape[0] - k))
    x0 = int(np.clip(cx - h, 0, diff.shape[1] - k))
    return (slice(y0, y0 + k), slice(x0, x0 + k))


def _save(fig, path):
    fig.savefig(path, facecolor="white", bbox_inches="tight", pad_inches=0.02)
    import matplotlib.pyplot as plt
    plt.close(fig)
    return path


def _panel(arr_or_fn, cut, path, dpi=200):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    h = cut[0].stop - cut[0].start
    w = cut[1].stop - cut[1].start
    fig = plt.figure(figsize=(w / 260, h / 260), dpi=dpi)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_axis_off()
    arr_or_fn(ax)
    return _save(fig, path)


ALGAE_CMAP = None


def _algae_cmap():
    """Chl-a 히트맵 색 — 무지개(turbo) 대신 **발표 팔레트의 파랑 한 줄 + 강조 하나**.
    무지개는 값 순서가 눈에 안 남고 장표의 다른 그림과 색이 따로 논다."""
    global ALGAE_CMAP
    if ALGAE_CMAP is None:
        from matplotlib.colors import LinearSegmentedColormap
        ALGAE_CMAP = LinearSegmentedColormap.from_list(
            "algae", ["#DCEAF9", "#8FC0EC", "#2E86D6", "#0B4F94", "#FF526E"])
    return ALGAE_CMAP


def _backdrop(rgb, rgbp, ref, water):
    """원본 RGB 를 기준 격자로 · 컬러판과 회색판 · 자를 상자."""
    rgb_g = _stretch(np.stack(
        [_to_grid(rgb[i].astype(np.float32), rgbp, ref, Resampling.bilinear)
         for i in range(3)], -1))
    # 판정을 얹는 판은 바탕을 회색으로 눕힌다. 컬러 위에 컬러를 얹으면 수풀 초록과
    # 판정 색이 섞여 무엇이 판정인지 안 보인다.
    gray = rgb_g @ np.array([.299, .587, .114], np.float32)
    return rgb_g, np.clip(gray * .62 + .20, 0, 1), _bbox(water)


def _figures(date, vid, rgb, rgbp, ref, water, ch_v, ch_hit, ai_hit, res, out_dir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    _korean_font()
    matplotlib.rcParams["axes.unicode_minus"] = False

    rgb_g, gray, cut = _backdrop(rgb, rgbp, ref, water)
    vmax = float(np.nanpercentile(ch_v[water], 98))
    cls = np.zeros(water.shape, np.uint8)
    cls[ch_hit & ~ai_hit] = 1
    cls[ai_hit & ~ch_hit] = 2
    cls[ch_hit & ai_hit] = 3
    # 바탕이 수풀이라 초록을 쓰면 안 된다. 발표 팔레트(파랑 + 강조 하나)를 그대로 쓴다.
    CMAP = ListedColormap([(0, 0, 0, 0), (1.000, 0.322, 0.431, .96),   # 기존식만 #FF526E
                           (0.063, 0.455, 0.820, .96),                  # AI만     #1074D1
                           (0.663, 0.804, 0.949, .94)])                 # 둘 다    #A9CDF2
    zoom = _hot_window(cls > 0)

    def base(ax, c):
        ax.imshow(rgb_g[c])

    def dim(ax, c):
        ax.imshow(gray[c], cmap="gray", vmin=0, vmax=1)

    # 판마다 한 벌을 굽는다 — 장표에서 두 판을 나란히 놓을 때 파일이 섞이면 안 된다.
    out, tag = [], os.path.join(out_dir, "%s_%s_" % (date, vid))
    out.append(_panel(lambda ax: base(ax, cut), cut, tag + "1_rgb.png"))
    # 히트맵도 바탕을 회색으로 눕힌다 — ① 원본은 컬러, ②③ 판정은 회색 바탕. 판이 갈린다.
    out.append(_panel(lambda ax: (dim(ax, cut), ax.imshow(
        np.where(water, ch_v, np.nan)[cut], cmap=_algae_cmap(), vmin=0, vmax=vmax, alpha=.95)),
        cut, tag + "2_chla.png"))
    # 판정 두 판은 바탕을 둘 다 굽는다 — 회색은 대조용, 컬러는 원본과 나란히 놓을 때.
    AI_C = ListedColormap([(0.063, 0.455, 0.820, .96)])
    FM_C = ListedColormap([(1.000, 0.322, 0.431, .96)])
    for nm, hit, cm in (("ai", ai_hit, AI_C), ("formula", ch_hit, FM_C)):
        layer = np.where(hit, 1.0, np.nan)[cut]
        out.append(_panel(lambda ax, l=layer, c=cm: (dim(ax, cut), ax.imshow(
            l, cmap=c, vmin=0, vmax=1)), cut, tag + "3_%s.png" % nm))
        out.append(_panel(lambda ax, l=layer, c=cm: (base(ax, cut), ax.imshow(
            l, cmap=c, vmin=0, vmax=1)), cut, tag + "3_%s_c.png" % nm))
    out.append(_panel(lambda ax: (dim(ax, cut), ax.imshow(
        cls[cut], cmap=CMAP, vmin=0, vmax=3, interpolation="nearest")),
        cut, tag + "4_overlap.png"))
    out.append(_panel(lambda ax: (dim(ax, zoom), ax.imshow(
        cls[zoom], cmap=CMAP, vmin=0, vmax=3, interpolation="nearest")),
        zoom, tag + "5_overlap_zoom.png"))
    out.append(_panel(lambda ax: base(ax, zoom), zoom, tag + "5_rgb_zoom.png"))

    # 눈금 막대 — 장표에 따로 얹을 수 있게 가로로 하나만 굽는다.
    fig = plt.figure(figsize=(3.4, 0.42), dpi=220)
    ax = fig.add_axes((0.02, 0.42, 0.96, 0.34))
    fig.colorbar(plt.cm.ScalarMappable(
        norm=matplotlib.colors.Normalize(0, vmax), cmap=_algae_cmap()),
        cax=ax, orientation="horizontal")
    ax.tick_params(labelsize=7.5, length=2.5, colors="#55606E")
    out.append(_save(fig, tag + "2_chla_scale.png"))

    # 물가 편중 막대 — 장표 색을 그대로 쓴다 (#1074D1 · #E2571E · #98A2B0)
    fig, ax = plt.subplots(figsize=(5.6, 2.3), dpi=220)
    fig.patch.set_facecolor("white")
    names = ["회남 13항식", "규칙식 NDCI", "AI 판정"]
    vals = [r["shore_pct"] for r in res["methods"]]
    cols = ["#FF526E", "#C3CBD6", "#1074D1"]
    b = ax.barh(names[::-1], vals[::-1], color=cols[::-1], height=.56)
    for bb, v in zip(b, vals[::-1]):
        ax.text(v + 1.4, bb.get_y() + bb.get_height() / 2, "%.1f%%" % v,
                va="center", fontsize=11.5, fontweight="bold", color="#16202E")
    bl = res["shore_baseline_pct"]
    ax.axvline(bl, color="#98A2B0", ls=(0, (4, 3)), lw=1.3)
    ax.annotate("물 전체 바탕 %.1f%%" % bl, xy=(bl, 2.45), fontsize=9.5,
                color="#7B8794", ha="center", va="bottom", annotation_clip=False)
    ax.set_xlim(0, max(max(vals), bl) * 1.22)
    ax.set_ylim(-.6, 2.4)
    ax.set_xlabel("판정 면적 중 물가 10 m 안의 비중 (%)", fontsize=10, color="#55606E")
    ax.tick_params(labelsize=11, colors="#16202E")
    ax.grid(axis="x", color="#EEF2F6", lw=.9)
    ax.set_axisbelow(True)
    for s_ in ("top", "right", "left"):
        ax.spines[s_].set_visible(False)
    ax.spines["bottom"].set_color("#CBD5E1")
    out.append(_save(fig, tag + "6_shore.png"))
    return out


def _fill_figure(date, rgb, rgbp, ref, fill, ch_w, water, out_dir):
    """후처리가 **더한 곳만** — 회남식과 견줄 수 있는 곳/없는 곳을 색으로 가른다.

    표의 IoU 가 왜 그만큼만 움직였는지는 이 그림이 설명한다. 되찾은 곳 대부분이 회남식
    쪽에서도 물이 아니면 겹침에 들어갈 수가 없다.
    """
    from matplotlib.colors import ListedColormap
    _korean_font()
    rgb_g, gray, _ = _backdrop(rgb, rgbp, ref, water)
    cls = np.zeros(fill.shape, np.uint8)
    cls[fill & ~ch_w] = 1                 # 비교 밖 — 회남식이 물로 안 본 곳
    cls[fill & ch_w] = 2                  # 비교 안 — 겹침 숫자에 들어간 곳
    CMAP = ListedColormap([(0, 0, 0, 0), (0.886, 0.341, 0.118, .96),    # 비교 밖 #E2571E
                           (0.063, 0.455, 0.820, .96)])                  # 비교 안 #1074D1
    cut = _bbox(fill) if fill.any() else _bbox(water)
    path = os.path.join(out_dir, "%s_scum_7_fill.png" % date)
    return _panel(lambda ax: (ax.imshow(gray[cut], cmap="gray", vmin=0, vmax=1),
                              ax.imshow(cls[cut], cmap=CMAP, vmin=0, vmax=2,
                                        interpolation="nearest")), cut, path)


def _korean_font():
    """한글이 깨지면 그림이 발표에 못 나간다 — 있는 한글 글꼴을 찾아 박는다."""
    import matplotlib
    from matplotlib import font_manager as fm
    for cand in ("Pretendard", "Malgun Gothic", "NanumGothic", "Gulim"):
        try:
            fm.findfont(cand, fallback_to_default=False)
            matplotlib.rcParams["font.family"] = cand
            return cand
        except Exception:
            continue
    for path in (r"C:\Windows\Fonts\malgun.ttf", r"C:\Windows\Fonts\gulim.ttc"):
        if os.path.exists(path):
            fm.fontManager.addfont(path)
            name = fm.FontProperties(fname=path).get_name()
            matplotlib.rcParams["font.family"] = name
            return name
    return None


def main():
    ap = argparse.ArgumentParser(
        description="기존 회귀식(회남 13항) vs AI — 면적을 맞춘 뒤 위치를 본다",
        epilog="먼저:  python greenalgae/build.py <날짜> --frames maptool --out greenalgae/out_mt")
    ap.add_argument("date")
    ap.add_argument("--v1", default=OUT_DIR, help="AI 가 사는 굽기 (기본 greenalgae/out)")
    ap.add_argument("--mt", default=MT_DIR, help="회남식이 사는 굽기 (기본 greenalgae/out_mt)")
    ap.add_argument("--out", default="report/formula")
    ap.add_argument("--variant", choices=("raw", "scum", "both"), default="both",
                    help="어느 판을 잴까 — raw(후처리 없음) · scum(후처리) · both(기본)")
    ap.add_argument("--white", type=float, default=None,
                    help="스컴 흰색 임계 (기본 %.2f · scum 판에만 쓴다)" % paths.SCUM_WHITE)
    ap.add_argument("--value", type=float, default=None,
                    help="스컴에 넣을 판정값 (기본 %.2f)" % paths.SCUM_VALUE)
    ap.add_argument("--region", default=None, help="고정마스크 지역 (기본 %s)" % paths.REGION)
    a = ap.parse_args()
    want = VARIANTS if a.variant == "both" else (a.variant,)
    run(a.date, v1_dir=a.v1, mt_dir=a.mt, out_dir=a.out,
        region=a.region, white=a.white, value=a.value, want=want)


if __name__ == "__main__":
    main()
