# -*- coding: utf-8 -*-
"""algae_ortho 산출이 나쁜 촬영일의 원인을 가른다.

    uv run python src/scripts/ao_forensics.py --date 20220920
    uv run python src/scripts/ao_forensics.py --date 20220920 20220916 20230910

왜 이 도구인가
--------------
`compare_sources.py --what fair` 가 "얼마나 나쁘다"를 재고, 여기서 "왜 나쁘다"를 가른다.
IoU 한 숫자로는 아래 네 원인이 구분되지 않는다.

    ① 지오레퍼런싱 오프셋   위치가 통째로 밀렸다        → shift 보정으로 회복되나?
    ② 물마스크 불일치       녹조를 물로 안 봤거나 반대   → All NDWI 와 교집합
    ③ 관측 밀도            뷰가 적어 평균이 취약        → count 구간별 오차
    ④ 뷰 간 불일치         glint·노출차가 평균을 오염    → score_std 구간별 오차

③④ 를 가르는 게 핵심이다. ③ 이면 촬영 계획(중복도)의 문제라 사후에 못 고치고,
④ 이면 **가중치·강건통계로 고칠 수 있다**. 둘을 섞어 보면 판단이 뒤집힌다.

읽는 것 (전부 기존 산출물 — 새로 계산하지 않는다)
    data/03_derived/algae/<날짜>/score.tif   ndci · score_std · count · water · alpha
    <촬영일>/Analysis/All.tif                기관 처리본 (대조군)
    <촬영일>/Analysis/greenalgae.tif+ndwi_b  라벨 (compare_sources 규약 재사용)
"""
import argparse
import json
import os
import sys

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import compare_sources as C                                    # noqa: E402  잣대 SSOT

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OUT = os.path.join(C.PROJ, "data", "03_derived", "ao_forensics")


# ── 두 소스를 AO 격자(1m)에 올린다 ────────────────────────────────────────
def on_ao_grid(date):
    """AO 산출 전 밴드 + All.tif NDCI + 라벨을 **AO 격자**에 함께 올린다."""
    p = C.src_path(date, "ao")
    if not os.path.exists(p):
        return None
    with rasterio.open(p) as s:
        nm = list(s.descriptions)
        need = ("ndci", "score_std", "count", "water", "alpha")
        if not all(n in nm for n in need):
            return None
        ao = {n: s.read(nm.index(n) + 1).astype(np.float32) for n in need}
        tr, crs = s.transform, s.crs
        shape = (s.height, s.width)

    ap = C.src_path(date, "all")
    if not os.path.exists(ap):
        return None
    with rasterio.open(ap) as s:                     # ds=2 로 읽어 메모리를 아낀다
        h, w = s.height // 2, s.width // 2
        b = np.stack([s.read(i, out_shape=(h, w), resampling=Resampling.average)
                      for i in (2, 3, 4, 5)]).astype(np.float32)   # G,R,RE,N
        atr = s.transform * s.transform.scale(s.width / w, s.height / h)
        acrs = s.crs
    all_ndci = C.nd(b[2], b[1])
    all_wat = (C.nd(b[0], b[3]) > 0).astype(np.uint8)
    del b

    def to_ao(src, dtype, resamp):
        dst = np.zeros(shape, dtype)
        reproject(src, dst, src_transform=atr, src_crs=acrs,
                  dst_transform=tr, dst_crs=crs, resampling=resamp)
        return dst

    an = to_ao(all_ndci, np.float32, Resampling.average)
    aw = to_ao(all_wat, np.uint8, Resampling.nearest) > 0
    lab, _ = C.label_on(date, shape, tr, crs)
    del all_ndci, all_wat
    return {"ao": ao, "all_ndci": an, "all_water": aw, "lab": lab,
            "tr": tr, "crs": crs, "gsd": abs(tr.a)}


# ── ① 지오레퍼런싱 오프셋 ─────────────────────────────────────────────────
def best_shift(a, b, m, gsd, rng_m=24.0, step_m=2.0):
    """b 를 (dy,dx) 만큼 밀었을 때 a 와의 상관이 최대가 되는 지점을 찾는다.

    상관을 쓰는 이유 — 두 소스의 NDCI 절대값이 달라도(반사도 보정 차이)
    **공간 패턴**이 같으면 상관은 높다. 위치 오차만 분리해 잰다.
    """
    k = int(round(rng_m / gsd))
    st = max(int(round(step_m / gsd)), 1)
    best = (None, -2.0)
    for dy in range(-k, k + 1, st):
        for dx in range(-k, k + 1, st):
            av = a[max(0, -dy):a.shape[0] - max(0, dy),
                   max(0, -dx):a.shape[1] - max(0, dx)]
            bv = b[max(0, dy):b.shape[0] - max(0, -dy),
                   max(0, dx):b.shape[1] - max(0, -dx)]
            mv = m[max(0, -dy):m.shape[0] - max(0, dy),
                   max(0, -dx):m.shape[1] - max(0, dx)]
            mv = mv & np.isfinite(av) & np.isfinite(bv)
            if mv.sum() < 20000:
                continue
            x, y = av[mv], bv[mv]
            sx, sy = x.std(), y.std()
            if sx < 1e-9 or sy < 1e-9:
                continue
            r = float(((x - x.mean()) * (y - y.mean())).mean() / (sx * sy))
            if r > best[1]:
                best = ((dy, dx), r)
    return best


def shifted(v, dy, dx):
    """(dy,dx) 만큼 민 배열 (빈자리는 NaN)."""
    out = np.full_like(v, np.nan)
    ys, xs = slice(max(0, dy), v.shape[0] + min(0, dy)), slice(max(0, dx), v.shape[1] + min(0, dx))
    yd, xd = slice(max(0, -dy), v.shape[0] + min(0, -dy)), slice(max(0, -dx), v.shape[1] + min(0, -dx))
    out[yd, xd] = v[ys, xs]
    return out


# ── ③④ 구간별 오차 ───────────────────────────────────────────────────────
def bins_table(title, key, ao_ndci, all_ndci, m, edges, unit=""):
    print(f"\n  【 {title} 】")
    print(f"    {'구간':<14}{'화소(만)':>9}{'|AO−All| 중앙':>15}{'상관 r':>9}")
    rows = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        b = m & (key >= lo) & (key < hi)
        n = int(b.sum())
        if n < 5000:
            continue
        e = float(np.median(np.abs(ao_ndci[b] - all_ndci[b])))
        x, y = ao_ndci[b], all_ndci[b]
        r = (float(np.corrcoef(x, y)[0, 1]) if x.std() > 1e-9 and y.std() > 1e-9
             else float("nan"))
        lbl = f"{lo:g}~{hi:g}{unit}" if np.isfinite(hi) else f"{lo:g}{unit} 이상"
        print(f"    {lbl:<14}{n / 1e4:>9.1f}{e:>15.4f}{r:>9.3f}")
        rows.append({"lo": float(lo), "hi": float(hi), "n": n, "err": e, "r": r})
    return rows


def run(date):
    print(f"\n{'=' * 74}\n  {date}  algae_ortho 원인 진단\n{'=' * 74}")
    g = on_ao_grid(date)
    if g is None:
        print("  산출물 또는 All.tif 없음 — 건너뜀")
        return None
    ao, an, aw, lab, gsd = g["ao"], g["all_ndci"], g["all_water"], g["lab"], g["gsd"]
    valid = (ao["alpha"] > 0) & np.isfinite(an) & (an != 0)
    aow = valid & (ao["water"] > 0.5)
    rep = {"date": date, "gsd": gsd}

    # ── ② 물마스크 일치도 ────────────────────────────────────────────────
    inter = int((aow & aw & valid).sum())
    uni = int(((aow | aw) & valid).sum())
    only_ao = int((aow & ~aw & valid).sum())
    only_all = int((~aow & aw & valid).sum())
    print(f"\n  【 ② 물마스크 】  (유효화소 {int(valid.sum()) / 1e4:.1f}만)")
    print(f"    IoU {inter / max(uni, 1):.4f}   "
          f"AO 만 물 {only_ao / max(uni, 1) * 100:5.1f}%   "
          f"기관 만 물 {only_all / max(uni, 1) * 100:5.1f}%")
    rep["water_iou"] = round(inter / max(uni, 1), 4)
    rep["water_only_ao"] = round(only_ao / max(uni, 1), 4)
    rep["water_only_all"] = round(only_all / max(uni, 1), 4)

    # ── ① 지오레퍼런싱 오프셋 ────────────────────────────────────────────
    m0 = aow & aw                        # 둘 다 물이라고 본 곳에서만 잰다
    (dy, dx), r0 = best_shift(an, ao["ndci"], m0, gsd)
    r_now = float(np.corrcoef(ao["ndci"][m0], an[m0])[0, 1]) if m0.sum() > 20000 else float("nan")
    print(f"\n  【 ① 지오레퍼런싱 】")
    print(f"    현재 상관        r = {r_now:.4f}")
    print(f"    최적 이동        dy={dy * gsd:+.0f} m  dx={dx * gsd:+.0f} m  →  r = {r0:.4f}")
    rep.update(shift_m=[round(dy * gsd, 1), round(dx * gsd, 1)],
               r_now=round(r_now, 4), r_shift=round(r0, 4))

    # 이동 보정 후 AUC·IoU 가 회복되는지 — 회복되면 원인은 위치 하나다
    def score_of(v, msk):
        k = max(int(round(C.CELL_M / gsd)) | 1, 3)
        sm = C.boxmean(np.nan_to_num(v), msk, k)
        rate = float(((lab == 1) & msk).sum()) / max(int(msk.sum()), 1)
        if not 0 < rate < 1:
            return float("nan"), float("nan"), rate
        return (C.auc_of(sm[msk], lab[msk] == 1),
                C.rule_iou(sm, msk, lab, rate), rate)

    base = score_of(ao["ndci"], aow)
    sh = shifted(ao["ndci"], dy, dx)
    mshift = aow & np.isfinite(sh)
    fix = score_of(sh, mshift)
    ref = score_of(an, aow)
    print(f"    {'':<16}{'AUC':>9}{'IoU':>9}{'정답%':>8}")
    print(f"    {'기관 All.tif':<16}{ref[0]:>9.4f}{ref[1]:>9.4f}{ref[2] * 100:>7.1f}%")
    print(f"    {'AO 현재':<16}{base[0]:>9.4f}{base[1]:>9.4f}{base[2] * 100:>7.1f}%")
    print(f"    {'AO 이동보정':<16}{fix[0]:>9.4f}{fix[1]:>9.4f}{fix[2] * 100:>7.1f}%")
    rep.update(auc_all=round(ref[0], 4), iou_all=round(ref[1], 4),
               auc_ao=round(base[0], 4), iou_ao=round(base[1], 4),
               auc_shift=round(fix[0], 4), iou_shift=round(fix[1], 4))
    del sh, mshift

    # ── ③ 관측 밀도 · ④ 뷰 간 불일치 ────────────────────────────────────
    cnt = ao["count"]
    rep["count_bins"] = bins_table("③ 관측 밀도 (뷰 수)", cnt, ao["ndci"], an, m0,
                                   [1, 2, 4, 6, 8, 12, np.inf], "뷰")
    sd = ao["score_std"]
    qs = [0.0] + [float(np.quantile(sd[m0], q)) for q in (0.5, 0.8, 0.95)] + [np.inf]
    rep["std_bins"] = bins_table("④ 뷰 간 불일치 (score_std)", sd, ao["ndci"], an, m0, qs)

    # 뷰 수와 불일치는 섞여 있다 — 서로 통제하고 본다
    hi_cnt = m0 & (cnt >= np.median(cnt[m0]))
    lo_cnt = m0 & (cnt < np.median(cnt[m0]))
    hi_sd = m0 & (sd >= np.median(sd[m0]))
    lo_sd = m0 & (sd < np.median(sd[m0]))
    print(f"\n  【 ③ vs ④ 교차 】  |AO−All| 중앙값")
    print(f"    {'':<12}{'불일치 낮음':>12}{'불일치 높음':>12}")
    for nmc, mc in (("뷰 많음", hi_cnt), ("뷰 적음", lo_cnt)):
        cells = []
        for ms in (lo_sd, hi_sd):
            b = mc & ms
            cells.append(float(np.median(np.abs(ao["ndci"][b] - an[b]))) if b.sum() > 5000
                         else float("nan"))
        print(f"    {nmc:<12}{cells[0]:>12.4f}{cells[1]:>12.4f}")
        rep[f"cross_{'hi' if mc is hi_cnt else 'lo'}cnt"] = [round(c, 4) for c in cells]
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", nargs="+", required=True)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    out = [r for r in (run(d) for d in a.date) if r]
    if out:
        p = os.path.join(OUT, "forensics.json")
        json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"\n  → {p}")


if __name__ == "__main__":
    main()
