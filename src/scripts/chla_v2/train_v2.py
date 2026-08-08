#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Stage2·4 — 차세대 Chl-a 모델 학습 + LOFO-CV(정직한 교차비행 검증).  개발: 팀원

설계(설계문서_ChlaV2): offset을 4전선에서 공격.
  ① 보정(radiometric.py, 프레임 적용시) ② offset-강건 특징(features.py)
  ③ 합성 offset 증강(augment.py) ④ 비행-내 rank→few-shot 앵커 절대화.
검증 = LOFO-CV(Leave-One-Flight-Out): 각 비행을 통째 held-out → "무보정/소앵커 새 비행" 정직 성능.
  (현재 within-flight R²0.81은 누수. 이 스크립트가 진짜 cross-flight 수치를 준다.)

데이터: data/03_derived/매칭표_2022.csv (5밴드 반사율 + 실측 chla, 16 비행일).
사용:  python scripts/chla_v2/train_v2.py     # 로컬 미실행 전제로 작성 — 팀원이 실행
"""
import os, sys, json, warnings
import numpy as np
import pandas as pd
warnings.filterwarnings("ignore")
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import r2_score, mean_squared_error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import features as F
import augment as A

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))  # src/scripts/chla_v2/ -> 프로젝트 루트
CSV = os.path.join(PROJ, "data", "03_derived", "매칭표_2022.csv")
OUT = os.path.join(PROJ, "data", "03_derived", "chla_v2")
BANDS = ["b1_blue", "b2_green", "b3_red", "b4_rededge", "b5_nir"]


def gbm():
    return HistGradientBoostingRegressor(max_iter=400, learning_rate=0.05,
                                         max_leaf_nodes=31, l2_regularization=1.0, random_state=0)


def _feats(R, ref_hi, ref_lo, mode):
    if mode == "raw":                                   # 베이스라인: 원시 밴드만
        return R.copy(), BANDS
    return F.build(R, ref_hi, ref_lo, include_raw=True, include_gons=True)


def lofo(R, y, groups, mode="robust", n_aug=0, anchor_k=0, seed=0):
    """Leave-One-Flight-Out CV. mode=raw|robust, n_aug=합성증강 배수, anchor_k=held-out 앵커점수.
       반환: (oof예측, LOFO R², RMSE)."""
    flights = np.unique(groups)
    oof = np.full(len(y), np.nan)
    stats = A.estimate_offset_stats(R, groups) if n_aug else None
    for f in flights:
        te = groups == f; tr = ~te
        Rtr, ytr, gtr = R[tr], y[tr], groups[tr]
        if n_aug:                                       # ③ 합성 offset 증강(train만)
            Rtr, ytr, gtr = A.make_virtual_flights(Rtr, ytr, gtr, stats, n_aug=n_aug, seed=seed)
        ref_hi, ref_lo = F.anchor_spectra(Rtr, ytr)     # SAM 기준(train에서만)
        Xtr, _ = _feats(Rtr, ref_hi, ref_lo, mode)
        Xte, _ = _feats(R[te], ref_hi, ref_lo, mode)
        m = gbm().fit(Xtr, np.log1p(ytr))
        pred = np.expm1(m.predict(Xte))
        if anchor_k > 0:                                # ④ few-shot 앵커 절대화(held-out k점)
            idx = np.where(te)[0]
            rng = np.random.default_rng(seed)
            a = rng.choice(len(idx), size=min(anchor_k, len(idx)), replace=False)
            iso = IsotonicRegression(out_of_bounds="clip")
            iso.fit(pred[a], y[idx][a])                 # 순위보존 절대화(앵커 실측으로)
            pred = iso.predict(pred)
        oof[te] = np.clip(pred, 0, None)
    return oof, r2_score(y, oof), float(np.sqrt(mean_squared_error(y, oof)))


def split_conformal(y, oof, alpha=0.1):
    """split-conformal 예측구간 반폭(±). |잔차| 분위수(MAPIE 없이 numpy)."""
    res = np.abs(y - oof)
    return float(np.quantile(res, 1 - alpha))


def main():
    df = pd.read_csv(CSV).dropna(subset=["chla"]).reset_index(drop=True)
    R = df[BANDS].values.astype(float)
    y = df["chla"].values.astype(float)
    groups = df["date"].astype(str).values
    print(f"[데이터] {len(df)}행 · {len(np.unique(groups))}비행일")
    print("=== LOFO-CV (정직한 교차비행 R²) — 설계 각 단계의 기여 측정 ===")
    print("  (현재 v1 within-flight R²0.81은 누수. 아래가 진짜 새 비행 성능.)")

    configs = [
        ("① 베이스라인(원시밴드)",              dict(mode="raw",    n_aug=0, anchor_k=0)),
        ("②강건특징",                           dict(mode="robust", n_aug=0, anchor_k=0)),
        ("②+③합성증강",                         dict(mode="robust", n_aug=5, anchor_k=0)),
        ("②+③+④앵커1점",                        dict(mode="robust", n_aug=5, anchor_k=1)),
        ("②+③+④앵커2점",                        dict(mode="robust", n_aug=5, anchor_k=2)),
    ]
    rows = []
    best = {"r2": -1e9}
    for name, cfg in configs:
        oof, r2, rmse = lofo(R, y, groups, **cfg)
        half = split_conformal(y, oof)
        rows.append({"config": name, "lofo_r2": round(r2, 4), "rmse": round(rmse, 3),
                     "conformal_pm": round(half, 3)})
        print(f"  [{name:20s}] LOFO R²={r2:+.3f}  RMSE={rmse:.2f}  ±{half:.1f}(90%CI)")
        if r2 > best["r2"]:
            best = {"r2": r2, "name": name, "cfg": cfg}

    print(f"\n[최고] {best['name']}  LOFO R²={best['r2']:+.3f}")
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "lofo_results.json"), "w", encoding="utf-8") as f:
        json.dump({"results": rows, "best": best["name"],
                   "note": "LOFO-CV=새 비행 통째 held-out. v1 대비 offset 4전선 방어의 실제 기여."},
                  f, ensure_ascii=False, indent=2)
    print(f"저장: {OUT}/lofo_results.json")
    print("  ※ 로컬 미실행(설계·구현까지). 팀원이 실행해 ①→⑤로 cross-flight R²이 오르는지 확인.")


if __name__ == "__main__":
    main()
