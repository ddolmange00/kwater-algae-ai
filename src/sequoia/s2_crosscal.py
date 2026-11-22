# -*- coding: utf-8 -*-
"""Sequoia 정사영상 ↔ Sentinel-2 L2A 교차보정 — RedEdge/Red 이득(K_REG/K_RED)을 위성으로 검증한다.

왜 위성인가
    앞선 회색표면 검증은 검사 대상 밴드(NIR·Red)로 마스크를 만들어 결과가 구조적으로 맞아 보였다.
    여기서는 **칸 선택을 Sentinel-2 값과 위치로만** 한다. Sequoia 값은 고르는 데 쓰지 않는다.
    Sentinel-2 B6(740 nm, 폭 14)은 Sequoia REG(735, 폭 10)와 거의 같은 파장이다.

비교량
    Sequoia: 정사영상 map_rgb.tif R(v1) 과 score.tif NDCI 로 RE 를 되살린다(육지는 R·NDCI 가 같은 최선뷰 프레임).
             RE = R·(1+NDCI)/(1−NDCI).  v1 → Sequoia 상대반사율: ÷ K (k_bands.json).
    S2:      DN × 1e-4. (Earth Search 의 BOA 오프셋은 이미 빠져 있다 — 물 화소 DN 이 1 까지 내려가는 것으로 확인.
             메타의 offset −0.1 을 또 적용하면 안 된다.)
    파장 차 보정 f = (Seq REG/RED) ÷ (S2 B6/B4), 라이브러리(USGS splib07a·ECOSTRESS, 가우스 응답, 태양광 가중)에서:
        평평한 재질(아스팔트·콘크리트·흙·모래 51개)  중앙 1.0020  (5~95% 0.9978~1.0075)
        식생(활엽·잔디 51개)                          중앙 0.9342  (5~95% 0.8870~0.9504)
    → g = (Seq RE/R) / (S2 B6/B4) / f.  g = 1 이면 Sequoia 상대반사율의 RE/R 비가 물리값과 맞다.

칸 선택 (Sequoia 값을 보기 전에 고정)
    20 m 칸(S2 B6 격자). Sequoia 덮임 ≥ 0.98, 3×3 이웃 덮임 ≥ 0.8(가장자리 깎기).
    SCL ∈ {4 식생, 5 비식생}, 3×3 이웃에 물(6)·구름그림자(3)·구름(8,9)·권운(10) 없음(물 인접효과 제거).
    균질: 칸 안 10 m B4·B8 네 화소의 (최대−최소)/평균 ≤ 0.20.
    평평: S2 NDVI(B8A·B4) < 0.30.  식생: NDVI > 0.60.
    정합: Sequoia R 을 10 m 로 모아 B4 와의 상관이 최대인 평행이동(±20 m, 1 m 간격)을 찾아 먼저 맞춘다.

판정 규칙 (사전 고정)
    평평 칸의 g 중앙값과 100 m 블록 부트스트랩 95% 구간을 낸다.
    구간 전체가 [0.95, 1.05] 안 → "±5% 이내".  구간 전체가 밖 → "K 비 수정 필요".  걸치면 "판정 불가".
    이 검사는 "Sequoia I/E 비 = 물리 비" 가정만 본다. MicaSense v1/물리 계수(148.5/173.2)는 검사하지 않는다.

    python src/sequoia/s2_crosscal.py <out/<비행>/<날짜>> <s2/<item>> --out <json> [--png <그림>]
"""
import argparse
import json
import os

import numpy as np
import rasterio
from rasterio.warp import reproject, Resampling
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
F_FLAT, F_FLAT_RANGE = 1.0020, (0.9978, 1.0075)
F_VEG, F_VEG_RANGE = 0.9342, (0.8870, 0.9504)
F_WATER = 1.0028                     # 물 대용 스펙트럼 4개 (5~95% 0.974~1.019) — 참고만
F_FLAT_GR = 0.9620                   # G/R 용 (5~95% 0.9247~0.9939 — 넓다, 참고만)
DECIDE = (0.95, 1.05)

# 위치로 고른 구조물 사각형. 좌표는 2026100710 정사영상(map_rgb_view) 위에서 고른 그 지도 좌표다
# — 위성 정합 좌표가 아니다. 첫 배치의 값(잔디 섞인 칸 등)을 본 뒤 순수한 면으로 한 번 다시 골랐다.
# 수면보다 높은 구조물은 비행마다 지도 위치가 달라(평면 투영 시차) 다른 비행 지도에서는 같은 표면이 아닐 수 있다.
SQUARES = {   # 이름: (x, y, 한 변 m)
    "S1 제방 포장": (451095, 3966172, 4), "S2 제방 포장": (451120, 3966180, 4), "S11 제방 포장": (451070, 3966158, 4),
    "A1 원형구조A 바닥": (451227, 3966311, 4), "A2 원형구조A 바닥": (451225, 3966335, 3),
    "B1 원형구조B 바닥": (451262, 3966288, 3), "B2 원형구조B 바닥": (451254, 3966300, 3),
    "D1 교량 상판": (451299, 3966393, 2), "D2 교량 상판": (451236, 3966296, 2),
}
SQ_BBOX = (451040, 3966140, 451360, 3966440)
LIB = {"concrete": (1.0114, 1.0196, 1.0772), "asphalt_road": (1.0231, 1.0995, 1.1062),
       "soil_eco_lab": (1.0286, 1.2009, 1.4177)}   # Seq REG/RED (최소·중앙·최대, 태양광 가중)


def read(path, names):
    with rasterio.open(path) as s:
        d = list(s.descriptions)
        out = {n: s.read(d.index(n) + 1).astype(np.float32) for n in names}
        return out, s.transform, s.crs


def s2band(d, b):
    with rasterio.open(os.path.join(d, b + ".tif")) as s:
        a = s.read(1).astype(np.float32)
        return a, s.transform, s.crs


def agg(arr, valid, src_T, crs, dst_T, shape, dx=0.0, dy=0.0):
    """1 m → 거친 격자 평균(유효 화소만) + 유효 비율."""
    T = rasterio.Affine(src_T.a, src_T.b, src_T.c + dx, src_T.d, src_T.e, src_T.f + dy)
    m = np.full(shape, np.nan, np.float32)
    f = np.zeros(shape, np.float32)
    reproject(np.where(valid, arr, np.nan).astype(np.float32), m, src_transform=T, src_crs=crs,
              dst_transform=dst_T, dst_crs=crs, resampling=Resampling.average,
              src_nodata=np.nan, dst_nodata=np.nan)
    reproject(valid.astype(np.float32), f, src_transform=T, src_crs=crs, dst_transform=dst_T, dst_crs=crs,
              resampling=Resampling.average)
    return m, f


def register(R, valid, T, crs, b4, T10):
    def score(dx, dy):
        m, f = agg(R, valid, T, crs, T10, b4.shape, dx, dy)
        ok = (f > 0.99) & np.isfinite(m) & (b4 > 0)
        return float(np.corrcoef(m[ok], b4[ok])[0, 1]) if ok.sum() > 50 else -1, int(ok.sum())
    best = (-2, 0, 0)
    for dx in range(-20, 21, 2):
        for dy in range(-20, 21, 2):
            c, _ = score(dx, dy)
            best = max(best, (c, dx, dy))
    c0, x0, y0 = best
    for dx in range(x0 - 2, x0 + 3):
        for dy in range(y0 - 2, y0 + 3):
            c, _ = score(dx, dy)
            best = max(best, (c, dx, dy))
    return dict(corr=best[0], dx=best[1], dy=best[2], corr_no_shift=score(0, 0)[0])


def local_shift(R, valid, T, crs, ref_day, bbox=SQ_BBOX, search=12):
    """ref 지도 좌표 (x,y) ↔ 이 지도 (x+sx, y+sy). 구조물 구역에서 log R 상관 최대인 정수 m 이동."""
    ref, Tr, _ = read(os.path.join(ref_day, "map_rgb.tif"), ["R", "alpha"])
    rv = (ref["alpha"] > 0) & np.isfinite(ref["R"]) & (ref["R"] > 0)
    inv = ~T
    c0, r0 = inv * (bbox[0], bbox[3])
    c1, r1 = inv * (bbox[2], bbox[1])
    sl = (slice(int(r0), int(r1)), slice(int(c0), int(c1)))
    this = np.where(valid, np.log(np.maximum(R, 1e-6)), np.nan)[sl]
    Tw = rasterio.Affine(T.a, T.b, T.c + int(c0) * T.a, T.d, T.e, T.f + int(r0) * T.e)
    best = (-2.0, 0, 0)
    src = np.where(rv, np.log(np.maximum(ref["R"], 1e-6)), np.nan).astype(np.float32)
    for dx in range(-search, search + 1):
        for dy in range(-search, search + 1):
            o = np.full(this.shape, np.nan, np.float32)
            reproject(src, o, src_transform=rasterio.Affine(Tr.a, Tr.b, Tr.c + dx, Tr.d, Tr.e, Tr.f + dy),
                      src_crs=crs, dst_transform=Tw, dst_crs=crs, resampling=Resampling.nearest,
                      src_nodata=np.nan, dst_nodata=np.nan)
            ok = np.isfinite(o) & np.isfinite(this)
            if ok.sum() > 2000:
                c = float(np.corrcoef(o[ok], this[ok])[0, 1])
                best = max(best, (c, dx, dy))
    return best[1], best[2], best[0]


def block_boot(vals, xy, block=100.0, n=2000, seed=0):
    """100 m 블록 부트스트랩 — 이웃 칸끼리 상관이 있어 칸 단위 부트스트랩은 구간이 너무 좁다."""
    rng = np.random.default_rng(seed)
    keys = [tuple(k) for k in np.floor(xy / block).astype(int)]
    blocks = {}
    for i, k in enumerate(keys):
        blocks.setdefault(k, []).append(i)
    B = list(blocks.values())
    meds = []
    for _ in range(n):
        idx = np.concatenate([B[j] for j in rng.integers(0, len(B), len(B))])
        meds.append(np.median(vals[idx]))
    return [float(np.percentile(meds, 2.5)), float(np.percentile(meds, 97.5))], len(B)


def decide(ci):
    lo, hi = ci
    if lo >= DECIDE[0] and hi <= DECIDE[1]:
        return "±5% 이내"
    if hi < DECIDE[0] or lo > DECIDE[1]:
        return "K 비 수정 필요"
    return "판정 불가(구간이 경계에 걸침)"


def theil(x, y):
    from scipy.stats import theilslopes
    s, b, lo, hi = theilslopes(y, x)
    return dict(slope=float(s), intercept=float(b), slope_ci=[float(lo), float(hi)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("day")
    ap.add_argument("s2")
    ap.add_argument("--out", required=True)
    ap.add_argument("--png")
    ap.add_argument("--k", default=os.path.join(HERE, "k_bands.json"))
    ap.add_argument("--ref", default=os.path.join(os.path.dirname(os.path.dirname(HERE)), "data", "07_sequoia",
                                                  "out", "2026100710", "20261007"),
                    help="구조물 사각형 좌표의 기준 지도 (사각형은 이 지도 위에서 골랐다)")
    ap.add_argument("--s2-other", help="같은 날 다른 S2 장면 — 위성끼리의 물 NDCI 일치(잡음 바닥)를 같이 잰다")
    ap.add_argument("--shift", type=float, nargs=2, default=None,
                    help="위성 정합 이동(m)을 직접 준다 — 자동 탐색이 경계(±20 m)로 가면 쓴다")
    a = ap.parse_args()
    K = json.load(open(a.k, encoding="utf-8"))["k"]

    rgb, T, crs = read(os.path.join(a.day, "map_rgb.tif"), ["R", "G", "alpha"])
    sc, T2, _ = read(os.path.join(a.day, "score.tif"), ["ndci", "water", "alpha"])
    assert T == T2
    R, G, nd = rgb["R"], rgb["G"], sc["ndci"]
    valid = (rgb["alpha"] > 0) & (sc["alpha"] > 0) & np.isfinite(R) & np.isfinite(G) & np.isfinite(nd) \
        & (R > 0) & (G > 0) & (np.abs(nd) < 0.99)
    RE = R * (1 + nd) / (1 - nd)
    rel = dict(R=R / K["RED"], RE=RE / K["REG"], G=G / K["GRE"])
    res = dict(day=a.day, s2=a.s2, k=K, f_flat=F_FLAT, f_veg=F_VEG, decide=DECIDE,
               seq_valid_px=int(valid.sum()), seq_R_v1_p50_land=float(np.median(R[valid & (sc["water"] < 0.5)])))

    item = json.load(open(os.path.join(a.s2, "item.json"), encoding="utf-8"))
    res["s2_datetime"] = item["properties"]["datetime"]
    b4_10, T10, crs10 = s2band(a.s2, "red")
    b8_10, _, _ = s2band(a.s2, "nir")
    assert crs10 == crs
    b4_10, b8_10 = b4_10 * 1e-4, b8_10 * 1e-4
    raw = {b: s2band(a.s2, b)[0] for b in ("green", "rededge2", "nir08", "scl")}
    _, T20, _ = s2band(a.s2, "rededge2")
    assert (T10.c, T10.f) == (T20.c, T20.f), "10 m·20 m 창 원점이 달라 칸 안 10 m 화소를 못 묶는다"
    b3, b6, b8a, scl = raw["green"], raw["rededge2"] * 1e-4, raw["nir08"] * 1e-4, raw["scl"]
    # B3 는 10 m → 20 m 평균
    b3_20 = np.full(b6.shape, np.nan, np.float32)
    with rasterio.open(os.path.join(a.s2, "green.tif")) as s:
        reproject(s.read(1).astype(np.float32) * 1e-4, b3_20, src_transform=s.transform, src_crs=crs,
                  dst_transform=T20, dst_crs=crs, resampling=Resampling.average)
    b4_20 = np.full(b6.shape, np.nan, np.float32)
    reproject(b4_10, b4_20, src_transform=T10, src_crs=crs, dst_transform=T20, dst_crs=crs,
              resampling=Resampling.average)
    res["s2_dn_below_1000_frac"] = float((raw["nir08"][raw["nir08"] > 0] < 1000).mean())

    # 정합
    reg = register(rel["R"], valid, T, crs, b4_10, T10)
    if a.shift is not None:          # 상관면이 평평해 탐색이 경계로 가면 다른 비행 정합을 이어 쓴다
        reg.update(searched=dict(dx=reg["dx"], dy=reg["dy"]), dx=a.shift[0], dy=a.shift[1], override=True)
    res["registration"] = reg
    dx, dy = reg["dx"], reg["dy"]

    # 20 m 집계
    sh = b6.shape
    mR, fcov = agg(rel["R"], valid, T, crs, T20, sh, dx, dy)
    mRE, _ = agg(rel["RE"], valid, T, crs, T20, sh, dx, dy)
    mG, _ = agg(rel["G"], valid, T, crs, T20, sh, dx, dy)

    # 선택 (S2 와 위치만)
    covok = (fcov >= 0.98) & (ndimage.minimum_filter(fcov, 3, mode="constant") >= 0.8)
    land = np.isin(scl, [4, 5])
    bad = np.isin(scl, [3, 6, 8, 9, 10])
    landok = land & ~ndimage.maximum_filter(bad, 3, mode="constant")

    def subrng(x10):
        H, W = sh
        x = x10[: 2 * H, : 2 * W].reshape(H, 2, W, 2)
        mx, mn, mean = x.max((1, 3)), x.min((1, 3)), x.mean((1, 3))
        return (mx - mn) / np.maximum(mean, 1e-6)
    homog = (subrng(b4_10) <= 0.20) & (subrng(b8_10) <= 0.20)
    ndvi = (b8a - b4_20) / (b8a + b4_20)
    base = covok & landok & homog & (b4_20 > 0) & (b6 > 0) & np.isfinite(mRE) & np.isfinite(mR)
    classes = dict(flat=base & (ndvi < 0.30), veg=base & (ndvi > 0.60))
    res["cells"] = dict(cov=int(covok.sum()), cov_land=int((covok & landok).sum()),
                        cov_land_homog=int(base.sum()), **{k: int(v.sum()) for k, v in classes.items()})

    rows, cols = np.indices(sh)
    X = T20.c + (cols + 0.5) * T20.a
    Y = T20.f + (rows + 0.5) * T20.e
    for cname, m in classes.items():
        n = int(m.sum())
        if n < 5:
            res[cname] = dict(n=n, note="칸 부족")
            continue
        f = F_FLAT if cname == "flat" else F_VEG
        seq_rr = mRE[m] / mR[m]
        s2_rr = b6[m] / b4_20[m]
        g = seq_rr / s2_rr / f
        xy = np.stack([X[m], Y[m]], 1)
        ci, nb = block_boot(g, xy)
        d = dict(n=n, blocks_100m=nb, g_median=float(np.median(g)), g_ci95=ci,
                 g_p10_p90=[float(np.percentile(g, 10)), float(np.percentile(g, 90))],
                 seq_RE_R_median=float(np.median(seq_rr)), s2_B6_B4_median=float(np.median(s2_rr)),
                 decision=decide(ci) if cname == "flat" else "참고(식생은 파장 차 보정 폭이 넓다)",
                 f_range_effect=[float(np.median(seq_rr / s2_rr) / F_FLAT_RANGE[1]),
                                 float(np.median(seq_rr / s2_rr) / F_FLAT_RANGE[0])] if cname == "flat" else None,
                 fit_RE_vs_B6=theil(b6[m], mRE[m]), fit_R_vs_B4=theil(b4_20[m], mR[m]),
                 ndvi_median=float(np.median(ndvi[m])))
        d["slope_ratio_RE_R"] = d["fit_RE_vs_B6"]["slope"] / d["fit_R_vs_B4"]["slope"] / f
        if cname == "flat":
            gg = (mG[m] / mR[m]) / (b3_20[m] / b4_20[m]) / F_FLAT_GR
            d["G_R_g_median"] = float(np.median(gg))
            d["G_R_g_ci95"] = block_boot(gg, xy)[0]
            d["abs_scale_R"] = float(np.median(mR[m] / b4_20[m]))       # Sequoia 상대반사율 / S2 반사율 (공통 규모)
            d["abs_scale_RE"] = float(np.median(mRE[m] / b6[m]))
        res[cname] = d

    # ── 물 칸: 제품(판정) 자체를 위성과 비교 ──
    # 선택: S2 SCL=물이고 3×3 이웃도 전부 물(기슭 인접효과 제거), Sequoia 덮임 조건. Sequoia 값은 고르는 데 안 쓴다.
    water_c = covok & ndimage.minimum_filter(scl == 6, 3, mode="constant") & (b4_20 > 0) & (b6 > 0) \
        & np.isfinite(mRE) & np.isfinite(mR)
    b5 = s2band(a.s2, "rededge1")[0] * 1e-4
    ap_, _, _ = read(os.path.join(a.day, "ai_prob.tif"), ["ai_prob", "ai_wet"])
    tau = float(json.load(open(os.path.join(a.day, "ai_meta.json"), encoding="utf-8")).get("tau") or 0.9)
    wet = (ap_["ai_wet"] > 0.5) & np.isfinite(ap_["ai_prob"]) & valid
    mP, fwet = agg(ap_["ai_prob"], wet, T, crs, T20, sh, dx, dy)
    mA, _ = agg((ap_["ai_prob"] > tau).astype(np.float32), wet, T, crs, T20, sh, dx, dy)
    rw = valid & (sc["water"] > 0.5)
    mRule, frw = agg((nd > -0.03).astype(np.float32), rw, T, crs, T20, sh, dx, dy)
    w = water_c & (fwet >= 0.9) & (frw >= 0.9)
    res["cells"]["water"] = int(w.sum())
    if w.sum() >= 20:
        from scipy.stats import spearmanr
        sp = lambda x, y: float(spearmanr(x, y).correlation)
        seq_rr = mRE[w] / mR[w]
        s2_rr6 = b6[w] / b4_20[w]
        nd_seq = (mRE[w] - mR[w]) / (mRE[w] + mR[w])
        nd5 = (b5[w] - b4_20[w]) / (b5[w] + b4_20[w])
        nd6 = (b6[w] - b4_20[w]) / (b6[w] + b4_20[w])
        xy = np.stack([X[w], Y[w]], 1)
        g = seq_rr / s2_rr6 / F_WATER
        d = dict(n=int(w.sum()), g_median=float(np.median(g)), g_ci95=block_boot(g, xy)[0],
                 note_f="f_water %.3f 는 물 대용 스펙트럼 4개뿐 — 절대 비교는 참고" % F_WATER,
                 seq_RE_R_median=float(np.median(seq_rr)), s2_B6_B4_median=float(np.median(s2_rr6)),
                 s2_ndci_B5_median=float(np.median(nd5)), seq_ndci_median=float(np.median(nd_seq)),
                 spearman_seqNDCI_vs_s2NDCI_B5=sp(nd_seq, nd5), spearman_seqNDCI_vs_s2NDCI_B6=sp(nd_seq, nd6),
                 spearman_AIprob_vs_s2NDCI_B5=sp(mP[w], nd5), spearman_AIfrac_vs_s2NDCI_B5=sp(mA[w], nd5),
                 spearman_rule_vs_s2NDCI_B5=sp(mRule[w], nd5),
                 spearman_s2NDCI_B6_vs_B5=sp(nd6, nd5), s2_ndci_B6_median=float(np.median(nd6)),
                 s2_ndci_B5_iqr=[float(np.percentile(nd5, 25)), float(np.percentile(nd5, 75))],
                 ai_algae_frac=float(np.mean(mA[w])), rule_algae_frac=float(np.mean(mRule[w])))
        # 100 m 블록 평균끼리 (작은 위치 오차·잡음 줄인 비교)
        kb = [tuple(k) for k in np.floor(xy / 100.0).astype(int)]
        blk = {}
        for i, k in enumerate(kb):
            blk.setdefault(k, []).append(i)
        B = [v for v in blk.values() if len(v) >= 5]
        if len(B) >= 8:
            bm = lambda arr: np.array([np.mean(arr[v]) for v in B])
            d["blocks_100m"] = len(B)
            d["block_spearman_seqNDCI_vs_s2NDCI_B5"] = sp(bm(nd_seq), bm(nd5))
            d["block_spearman_AIprob_vs_s2NDCI_B5"] = sp(bm(mP[w]), bm(nd5))
        if a.s2_other:
            o5 = s2band(a.s2_other, "rededge1")[0] * 1e-4
            o4 = np.full(sh, np.nan, np.float32)
            with rasterio.open(os.path.join(a.s2_other, "red.tif")) as s:
                reproject(s.read(1).astype(np.float32) * 1e-4, o4, src_transform=s.transform, src_crs=crs,
                          dst_transform=T20, dst_crs=crs, resampling=Resampling.average)
            on5 = (o5[w] - o4[w]) / (o5[w] + o4[w])
            d["s2_vs_other_scene_spearman_NDCI_B5"] = sp(nd5, on5)
            d["seqNDCI_vs_other_scene_spearman"] = sp(nd_seq, on5)
            d["other_scene"] = os.path.basename(a.s2_other)
        res["water"] = d
        if a.png:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            plt.rcParams["font.family"] = "Malgun Gothic"
            plt.rcParams["axes.unicode_minus"] = False
            ext = [T20.c, T20.c + T20.a * sh[1], T20.f + T20.e * sh[0], T20.f]

            def mapof(v):
                z = np.full(sh, np.nan)
                z[w] = v
                return z
            fig, ax = plt.subplots(1, 4, figsize=(22, 5))
            for k, (z, t) in enumerate([(mapof(nd_seq), "Sequoia NDCI (20 m)"), (mapof(nd5), "S2 NDCI B5/B4"),
                                        (mapof(mP[w]), "AI 확률 평균 (20 m)")]):
                im = ax[k].imshow(z, extent=ext, cmap="RdYlGn_r" if k < 2 else "magma")
                plt.colorbar(im, ax=ax[k], fraction=0.03)
                ax[k].set_title(t)
            ax[3].scatter(nd5, nd_seq, s=6)
            ax[3].set_xlabel("S2 NDCI (B5,B4)")
            ax[3].set_ylabel("Sequoia NDCI")
            ax[3].set_title("물 칸 n=%d  순위상관 %.2f" % (w.sum(), d["spearman_seqNDCI_vs_s2NDCI_B5"]))
            plt.tight_layout()
            plt.savefig(a.png.replace(".png", "_water.png"), dpi=80)

    # 위치로 고른 구조물 사각형 — 좌표는 10시 비행(--ref) 정사영상 기준. 이 비행 지도와 1 m 로 직접 맞춘다.
    sq = {}
    sx, sy, scc = local_shift(R, valid, T, crs, a.ref) if a.ref else (0, 0, None)
    res["squares_shift_to_ref"] = dict(sx=sx, sy=sy, corr=scc, ref=a.ref)
    inv = ~T
    for nm, (x, y, side) in SQUARES.items():
        h = side / 2.0
        c0, r0 = inv * (x + sx - h, y + sy + h)
        c1, r1 = inv * (x + sx + h, y + sy - h)
        r0, r1, c0, c1 = int(round(r0)), int(round(r1)), int(round(c0)), int(round(c1))
        sl = (slice(max(r0, 0), r1), slice(max(c0, 0), c1))
        v = valid[sl]
        if v.sum() < 3:
            sq[nm] = dict(valid_px=int(v.sum()))
            continue
        rr = (rel["RE"][sl] / rel["R"][sl])[v]
        sq[nm] = dict(valid_px=int(v.sum()), valid_frac=float(v.mean()), RE_R_median=float(np.median(rr)),
                      RE_R_iqr=[float(np.percentile(rr, 25)), float(np.percentile(rr, 75))],
                      G_R_median=float(np.median(((rel["G"][sl] / rel["R"][sl])[v]))),
                      R_rel_median=float(np.median(rel["R"][sl][v])))
    res["squares"] = sq
    res["library_SEQ_REG_RED"] = LIB

    json.dump(res, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: res[k] for k in ("registration", "cells", "flat", "veg") if k in res},
                     ensure_ascii=False, indent=1))
    for nm, d in sq.items():
        print("%-26s %s" % (nm, "RE/R %.3f (IQR %.3f~%.3f)  G/R %.3f  유효 %d" % (
            d["RE_R_median"], *d["RE_R_iqr"], d["G_R_median"], d["valid_px"]) if "RE_R_median" in d else d))

    if a.png:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["font.family"] = "Malgun Gothic"
        plt.rcParams["axes.unicode_minus"] = False
        fig, ax = plt.subplots(1, 3, figsize=(18, 5.5))
        for cname, col in (("flat", "tab:orange"), ("veg", "tab:green")):
            m = classes[cname]
            if m.sum():
                f = F_FLAT if cname == "flat" else F_VEG
                ax[0].scatter(b6[m] / b4_20[m] * f, mRE[m] / mR[m], s=12, c=col,
                              label="%s n=%d" % ("평평" if cname == "flat" else "식생", m.sum()))
        lim = ax[0].get_xlim()
        t = np.linspace(min(lim), max(lim), 10)
        ax[0].plot(t, t, "k--", lw=1, label="1:1")
        ax[0].plot(t, t * 1.05, "k:", lw=0.8)
        ax[0].plot(t, t * 0.95, "k:", lw=0.8, label="±5%")
        ax[0].set_xlabel("S2 B6/B4 × 파장보정 f")
        ax[0].set_ylabel("Sequoia RE/R (상대반사율)")
        ax[0].legend()
        ax[0].set_title("RedEdge/Red 비 — 칸 선택은 S2·위치로만")
        m = classes["flat"]
        if m.sum():
            ax[1].scatter(b4_20[m], mR[m], s=10, label="R vs B4")
            ax[1].scatter(b6[m], mRE[m], s=10, label="RE vs B6")
            ax[1].set_xlabel("S2 반사율")
            ax[1].set_ylabel("Sequoia 상대반사율")
            ax[1].legend()
            ax[1].set_title("밴드별 (평평 칸) — 절편 = 더해지는 어두운 오차")
        ext = [T20.c, T20.c + T20.a * sh[1], T20.f + T20.e * sh[0], T20.f]
        img = np.zeros(sh + (3,))
        img[covok] = 0.3
        img[classes["flat"]] = [1, 0.6, 0]
        img[classes["veg"]] = [0, 0.7, 0]
        ax[2].imshow(img, extent=ext)
        for nm, (x, y, _) in SQUARES.items():
            ax[2].plot(x, y, "c+", ms=6)
        ax[2].set_title("고른 칸 (주황 평평 · 초록 식생 · 회색 덮임) · + 구조물 사각형")
        plt.tight_layout()
        plt.savefig(a.png, dpi=85)


if __name__ == "__main__":
    main()
