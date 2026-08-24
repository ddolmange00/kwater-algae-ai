# -*- coding: utf-8 -*-
"""기존 회귀식 vs AI — **같은 날 · 같은 물 · 같은 면적**에서 어디를 그리나.

    python v8/formula.py 20220831
    python v8/formula.py 20220831 --out report/formula

## 왜 이 비교가 어려운가 — 단위가 다르다

    회남 13항식   µg/L        농도를 맞히려고 만든 식 (5밴드 로그회귀)
    NDCI · AI     무차원      "여기가 더 짙다" 만 말하는 지수

농도와 지수는 눈금이 없어서 값끼리 못 견준다. 그래서 참조 구현이 정한 규칙이 있다 —
*"단위가 다르니 **면적을 맞춘 뒤 위치를 봅니다**"* (`map/README.md:134`). 면적을 안 맞추면
"어느 식이 더 넓게 잡나"만 보이고, 정작 궁금한 **"같은 넓이를 어디에 그리나"** 가 안 보인다.

여기서 하는 일이 그것이다. AI 가 대응 대상이라 한 화소 수 N 을 세고, 회남식 상위 N 화소를
잘라 **면적이 같은 두 판**을 만든 뒤 겹침을 본다.

## 굽기가 둘인 이유

회남식은 로그항이라 **밴드 간 비율**이 맞아야 산다. 지금 기본 굽기(v1 반사율)는 상대반사율
이라 그 조건을 못 맞춰 물 화소가 전부 0 µg/L 로 깔린다 — 색인도 자동으로 뺀다
(`service/index/build.py:_usable`). 그래서 회남식은 map-tool 보정 반사율 굽기에서 읽는다.

    python v8/build.py 20220831 --frames maptool --out v8/out_mt     회남식이 사는 굽기
    python v8/build.py 20220831                                       AI 가 사는 굽기 (v1)

20220831 실측 — v1 물화소 중앙 **1.4e-06 µg/L** (죽음) · map-tool 중앙 **13.2 µg/L** (삶).

두 굽기는 격자 원점이 1.8 m 어긋나 있어서 회남식을 AI 격자로 **재투영해서** 겹친다.
비교는 두 굽기가 **다 물이라고 한 화소**에서만 한다 — 물 범위가 다르면 위치 비교가 아니라
물마스크 비교가 되어 버린다.

## 무엇을 남기나

    formula_vs_ai_<날짜>.png   원본 RGB · 회남식 · AI · 겹침 네 판
    formula_vs_ai_<날짜>.json  면적 · 겹침(IoU) · 물가 10 m 편중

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

from v8.console import use_stdout_utf8   # noqa: E402
from v8.paths import OUT_DIR             # noqa: E402
from v8.service import grade             # noqa: E402

use_stdout_utf8()

MT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out_mt")
SHORE_M = 10.0        # 물가 편중을 재는 띠 폭 (팀 분석과 같은 10 m)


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


def run(date, v1_dir=OUT_DIR, mt_dir=MT_DIR, out_dir="report/formula", log=print):
    ai_p = os.path.join(v1_dir, date, "ai.tif")
    nd_p = os.path.join(v1_dir, date, "score.tif")
    ch_p = os.path.join(mt_dir, date, "chla.tif")
    rgb_p = os.path.join(mt_dir, date, "map_rgb.tif")
    for p in (ai_p, nd_p, ch_p, rgb_p):
        if not os.path.exists(p):
            raise SystemExit(
                "없습니다: %s\n  회남식 굽기:  python v8/build.py %s --frames maptool --out v8/out_mt"
                "\n  AI 판정   :  python v8/detect/infer.py %s" % (p, date, date))

    ai, ref, _ = _read(ai_p)              # 기준 격자 = AI 가 사는 v1 굽기
    nd, _, _ = _read(nd_p)
    ch, chp, _ = _read(ch_p)
    rgb, rgbp, _ = _read(rgb_p)

    res_m = abs(ref["transform"].a)
    ai_v, ai_w = ai[0], ai[3] > 0.5
    nd_v = nd[0]
    ch_v = _to_grid(np.where(ch[3] > 0.5, ch[0], np.nan), chp, ref, Resampling.bilinear)
    ch_w = _to_grid((ch[3] > 0.5).astype(np.float32), chp, ref, Resampling.nearest) > 0.5

    # 두 굽기가 **다 물이라고 한 곳**에서만 견준다.
    water = ai_w & ch_w & np.isfinite(ch_v) & np.isfinite(ai_v)
    px_ha = res_m * res_m / 10000.0

    br_ai = grade.breaks("ai")           # (-0.03, 0.03, 0.10, 0.20)
    resp = float(br_ai[2])               # 대응 대상 기준선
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
            stat(nd_hit, "규칙식 NDCI"), stat(ai_hit, "AI 판정")]

    # 물가 편중은 **바탕과 견줘야** 뜻이 있다. 좁고 구불구불한 수역이면 물 전체가 이미
    # 물가에 가까워서, 아무 데나 찍어도 물가 비중이 높게 나온다.
    base_shore = round(100.0 * float(shore.sum()) / max(int(water.sum()), 1), 1)

    wv = ch_v[water]
    res = {"date": date, "res_m": res_m,
           "water_ha": round(int(water.sum()) * px_ha, 2),
           "threshold_ai": resp,
           "shore_baseline_pct": base_shore,
           "chla_ugL": {k: round(float(np.percentile(wv, q)), 3)
                        for k, q in (("p1", 1), ("p50", 50), ("p90", 90), ("p99", 99))},
           "chla_cut_ugL": round(float(ch_v[ch_hit].min()) if n else 0.0, 2),
           "methods": rows,
           "overlap": {"iou": round(inter / max(union, 1), 4),
                       "shared_ha": round(inter * px_ha, 3),
                       "only_formula_ha": round(int((ch_hit & ~ai_hit).sum()) * px_ha, 3),
                       "only_ai_ha": round(int((ai_hit & ~ch_hit).sum()) * px_ha, 3)}}

    log("\n%s — 같은 물 %.1f ha · 격자 %.1f m" % (date, res["water_ha"], res_m))
    log("  회남식 물화소 µg/L   p1 %(p1).2f · 중앙 %(p50).2f · p90 %(p90).2f · p99 %(p99).2f"
        % res["chla_ugL"])
    log("  물 전체 중 물가 10 m 비중(바탕)  %.1f%%" % base_shore)
    log("  %-28s %8s %8s %10s" % ("판정", "면적(ha)", "수면%", "물가10m%"))
    for r in rows:
        log("  %-28s %8.2f %8.1f %10.1f" % (r["name"], r["ha"], r["water_pct"], r["shore_pct"]))
    log("  겹침 — IoU %.3f · 공통 %.2f ha · 기존식만 %.2f ha · AI만 %.2f ha"
        % (res["overlap"]["iou"], res["overlap"]["shared_ha"],
           res["overlap"]["only_formula_ha"], res["overlap"]["only_ai_ha"]))

    os.makedirs(out_dir, exist_ok=True)
    jp = os.path.join(out_dir, "formula_vs_ai_%s.json" % date)
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    pngs = _figures(date, rgb, rgbp, ref, water, ch_v, ch_hit, ai_hit, res, out_dir)
    log("  → %s" % jp)
    for f in pngs:
        log("  → %s" % f)
    res["figures"] = pngs
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    return res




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


def _figures(date, rgb, rgbp, ref, water, ch_v, ch_hit, ai_hit, res, out_dir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    _korean_font()
    matplotlib.rcParams["axes.unicode_minus"] = False

    rgb_g = _stretch(np.stack(
        [_to_grid(rgb[i].astype(np.float32), rgbp, ref, Resampling.bilinear)
         for i in range(3)], -1))
    cut = _bbox(water)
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

    # 판정을 얹는 판은 바탕을 회색으로 눕힌다. 컬러 위에 컬러를 얹으면 수풀 초록과
    # 판정 색이 섞여 무엇이 판정인지 안 보인다.
    gray = rgb_g @ np.array([.299, .587, .114], np.float32)
    gray = np.clip(gray * .62 + .20, 0, 1)

    def dim(ax, c):
        ax.imshow(gray[c], cmap="gray", vmin=0, vmax=1)

    out, tag = [], os.path.join(out_dir, "%s_" % date)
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
        epilog="먼저:  python v8/build.py <날짜> --frames maptool --out v8/out_mt")
    ap.add_argument("date")
    ap.add_argument("--v1", default=OUT_DIR, help="AI 가 사는 굽기 (기본 v8/out)")
    ap.add_argument("--mt", default=MT_DIR, help="회남식이 사는 굽기 (기본 v8/out_mt)")
    ap.add_argument("--out", default="report/formula")
    a = ap.parse_args()
    run(a.date, v1_dir=a.v1, mt_dir=a.mt, out_dir=a.out)


if __name__ == "__main__":
    main()
