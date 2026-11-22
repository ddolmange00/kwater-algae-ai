# -*- coding: utf-8 -*-
"""판정 4종 전수 비교 — 22 촬영일 · 3축

    uv run python src/analysis/judge_compare_all.py

무엇을 재나
    ① 실측 대조   AI Hub 현장 실측점에서 각 판정이 실측 순위를 얼마나 맞히나
                 (Spearman ρ · 상위 10% AUC) — **유일하게 공정한 채점 기준**
    ② 물가 편중   상위 10% 판정이 물가 10m 띠에 몰린 배수 (1.0 = 편중 없음)
                 혼합 화소 오탐의 **대리 지표**
    ③ 판정 간 IoU 같은 상위 10% 로 잘랐을 때 서로 얼마나 같은 곳을 짚나

⚠ ①과 ②를 섞어 말하지 않는다
    ①은 정답이 있는 채점이고 ②는 정답 없는 대리 지표다.
    ②가 낮다고 "오탐이 적다"고 단정할 수 없다 — 물가에 진짜 녹조가 몰릴 수도 있다.
    ①이 있는 9일에서는 ①을 쓰고, 나머지 13일은 ②만 보고한다.

⚠ 왜 Chl-a 가 아니라 피코시아닌인가
    NDCI 는 남조류(피코시아닌) 지표에 가깝다. Chl-a 로 채점하면 어떤 방법도
    0.33~0.41 밖에 안 나온다(실측). 정답 기준을 뭘로 두느냐로 순위가 뒤집히므로
    **둘 다 낸다.**

산출  data/03_derived/judge_compare/
    per_date.csv     촬영일×판정  중앙·p95·물가편중·ρ·AUC
    pairwise.csv     촬영일×판정쌍 IoU
    summary.json     전체 집계
"""
from __future__ import annotations

import sys as _sys

if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import glob
import json
import os
from itertools import combinations

import numpy as np
import pandas as pd
import rasterio
from scipy import ndimage
from scipy.stats import spearmanr

from _paths import ROOT

ALGAE = os.path.join(ROOT, "data", "03_derived", "algae")
OUT = os.path.join(ROOT, "data", "03_derived", "judge_compare")
AIHUB = os.path.join(ROOT, "자료", "aihub_features.csv")

TOP_PCT = 10.0        # 상위 몇 % 를 "심각" 으로 볼 것인가
RING_M = 10.0         # 물가 띠 폭
MAXDIM = 1400         # 읽어들일 최대 변 (속도)
LABELS = {"ndci": "NDCI", "chla_kwater": "Chl-a 기존식",
          "unet": "U-Net(1차)", "attunet": "Attention(1차)",
          "local6": "로컬 U-Net(6ch)"}


# ══════════════════════════════════════════════════════════════════════
def read_date(date):
    """score.tif 를 통째로 읽는다 — (판정별 값, 물, 유효, transform, crs, 화소크기)."""
    p = os.path.join(ALGAE, date, "score.tif")
    if not os.path.isfile(p):
        return None
    with rasterio.open(p) as s:
        names = [(d or "").lower() for d in s.descriptions]
        f = max(max(s.height, s.width) // MAXDIM, 1)
        h, w = s.height // f, s.width // f
        get = lambda i: np.array(s.read(i + 1, out_shape=(h, w)), np.float32)
        idx = {n: i for i, n in enumerate(names)}
        if "water" not in idx or "alpha" not in idx:
            return None
        wat = get(idx["water"]) > 0.5
        cov = get(idx["alpha"]) > 0
        vals = {n: get(i) for n, i in idx.items() if n in LABELS}
        tr = s.transform * s.transform.scale(s.width / w, s.height / h)
        return dict(vals=vals, water=wat, cov=cov, transform=tr, crs=s.crs,
                    px_m=abs(tr.a))


def shore_ratio(d, v):
    """상위 TOP_PCT% 가 물가 띠에 몰린 배수. 1.0 = 편중 없음."""
    m = d["cov"] & d["water"] & np.isfinite(v)
    if m.sum() < 2000:
        return None
    k = max(int(round(RING_M / max(d["px_m"], 1e-6))), 1)
    ring = d["water"] & ~ndimage.binary_erosion(d["water"], iterations=k)
    base = float(ring[m].mean())
    if base <= 0:
        return None
    top = m & (v >= np.percentile(v[m], 100.0 - TOP_PCT))
    if top.sum() < 100:
        return None
    return round(float(ring[top].mean()) / base, 3)


def pair_iou(d, a, b):
    """같은 상위 TOP_PCT% 로 잘랐을 때의 IoU. 단위가 달라 면적을 맞추고 위치를 본다."""
    va, vb = d["vals"][a], d["vals"][b]
    m = d["cov"] & d["water"] & np.isfinite(va) & np.isfinite(vb)
    if m.sum() < 2000:
        return None
    A = m & (va >= np.percentile(va[m], 100.0 - TOP_PCT))
    B = m & (vb >= np.percentile(vb[m], 100.0 - TOP_PCT))
    u = int((A | B).sum())
    return round(int((A & B).sum()) / u, 4) if u else None


def sample_points(d, df):
    """실측점 위치에서 판정값을 뽑는다. (판정별 값 배열, 유효 마스크)"""
    import pyproj
    fwd = pyproj.Transformer.from_crs("EPSG:4326", d["crs"], always_xy=True)
    X, Y = fwd.transform(df["lon"].to_numpy(), df["lat"].to_numpy())
    inv = ~d["transform"]
    col, row = inv * (X, Y)
    r = np.round(row).astype(int)
    c = np.round(col).astype(int)
    H, W = d["water"].shape
    ok = (r >= 0) & (r < H) & (c >= 0) & (c < W)
    r, c = np.clip(r, 0, H - 1), np.clip(c, 0, W - 1)
    ok &= d["cov"][r, c] & d["water"][r, c]
    out = {}
    for n, v in d["vals"].items():
        s = v[r, c].astype(np.float64)
        out[n] = np.where(ok & np.isfinite(s), s, np.nan)
    return out, ok


def auc_top(pred, truth, pct=TOP_PCT):
    """실측 상위 pct% 를 양성으로 두고 예측값의 AUC (순위 기반, 결측 제외)."""
    m = np.isfinite(pred) & np.isfinite(truth)
    if m.sum() < 30:
        return None
    p, t = pred[m], truth[m]
    y = t >= np.percentile(t, 100.0 - pct)
    npos, nneg = int(y.sum()), int((~y).sum())
    if npos < 5 or nneg < 5:
        return None
    rank = pd.Series(p).rank().to_numpy()
    return round(float((rank[y].sum() - npos * (npos + 1) / 2) / (npos * nneg)), 4)


# ══════════════════════════════════════════════════════════════════════
def main():
    os.makedirs(OUT, exist_ok=True)
    dates = sorted(os.path.basename(os.path.dirname(p))
                   for p in glob.glob(os.path.join(ALGAE, "*", "meta.json")))
    hub = pd.read_csv(AIHUB)
    hub["date"] = hub["date"].astype(str)

    rows, prows = [], []
    print(f"촬영일 {len(dates)}일 · 상위 {TOP_PCT:.0f}% 기준 · 물가 띠 {RING_M:.0f} m\n")
    for date in dates:
        d = read_date(date)
        if d is None or not d["vals"]:
            print(f"  {date}  건너뜀 (score.tif 없음)")
            continue
        pts = hub[hub["date"] == date]
        smp, ok = (sample_points(d, pts) if len(pts) >= 50 else (None, None))
        n_pt = int(ok.sum()) if ok is not None else 0

        for n, v in d["vals"].items():
            m = d["cov"] & d["water"] & np.isfinite(v)
            r = {"date": date, "layer": n, "label": LABELS.get(n, n),
                 "n_water": int(m.sum()),
                 "median": round(float(np.median(v[m])), 5) if m.any() else None,
                 "p95": round(float(np.percentile(v[m], 95)), 5) if m.any() else None,
                 "shore_ratio": shore_ratio(d, v), "n_points": n_pt}
            if smp is not None and n_pt >= 30:
                for tgt in ("phyco", "chla"):
                    t = pts[tgt].to_numpy(float)
                    mm = np.isfinite(smp[n]) & np.isfinite(t)
                    r[f"rho_{tgt}"] = (round(float(spearmanr(smp[n][mm], t[mm]).statistic), 4)
                                       if mm.sum() >= 30 else None)
                    r[f"auc_{tgt}"] = auc_top(smp[n], t)
            rows.append(r)

        for a, b in combinations(sorted(d["vals"]), 2):
            prows.append({"date": date, "a": a, "b": b, "iou": pair_iou(d, a, b)})
        print(f"  {date}  판정 {len(d['vals'])}개 · 물 {int((d['cov'] & d['water']).sum()):,}화소"
              f" · 실측점 {n_pt}")

    per = pd.DataFrame(rows)
    pw = pd.DataFrame(prows)
    per.to_csv(os.path.join(OUT, "per_date.csv"), index=False, encoding="utf-8-sig")
    pw.to_csv(os.path.join(OUT, "pairwise.csv"), index=False, encoding="utf-8-sig")

    # ── 집계 ──────────────────────────────────────────────────────────
    def show(title, frame, cols):
        print(f"\n{title}")
        print("=" * 78)
        print(frame[cols].to_string(index=False))

    agg = (per.groupby(["layer", "label"])
              .agg(촬영일=("date", "nunique"),
                   물가편중=("shore_ratio", "median"),
                   실측일=("rho_phyco", lambda s: int(s.notna().sum())),
                   rho_피코=("rho_phyco", "median"),
                   AUC_피코=("auc_phyco", "median"),
                   rho_chla=("rho_chla", "median"),
                   AUC_chla=("auc_chla", "median"))
              .reset_index().sort_values("AUC_피코", ascending=False))
    show("■ 판정별 종합 (촬영일 중앙값)", agg,
         ["label", "촬영일", "물가편중", "실측일", "rho_피코", "AUC_피코", "rho_chla", "AUC_chla"])

    pa = (pw.dropna(subset=["iou"]).groupby(["a", "b"])["iou"]
            .agg(["median", "min", "max", "count"]).reset_index()
            .sort_values("median", ascending=False))
    pa["쌍"] = pa.apply(lambda r: f"{LABELS.get(r['a'], r['a'])} ↔ {LABELS.get(r['b'], r['b'])}", axis=1)
    show("■ 판정 간 일치도 (상위 10% IoU · 촬영일 중앙값)", pa,
         ["쌍", "median", "min", "max", "count"])

    js = {"top_pct": TOP_PCT, "ring_m": RING_M, "dates": len(dates),
          "by_layer": agg.to_dict("records"), "pairwise": pa.drop(columns=["쌍"]).to_dict("records")}
    json.dump(js, open(os.path.join(OUT, "summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"\n기록 → {os.path.relpath(OUT, ROOT)}  (per_date.csv · pairwise.csv · summary.json)")
    print("\n[읽는 법] AUC 0.5 = 우연. 물가편중 1.0 = 편중 없음.")
    print("          AUC 는 실측이 있는 9일에서만 나온다 — 나머지 13일은 물가편중만 유효하다.")


if __name__ == "__main__":
    main()
