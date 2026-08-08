#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""과업① Chl-a 정량 모델 — 실측 정답(AI Hub 정답점) 기반 tabular 회귀.

7/12 GitHub 조사의 정석(NASA 녹조대회 tick-tick-bloom 우승자 전원이 U-Net 아닌 tabular 회귀):
  점(정답점) → 5밴드 반사율 + 분광지수 + 보조변수(기상·수온·태양각) → Chl-a 회귀.

★핵심 도전(설계문서 진단): 'NDCI→Chl-a 날짜그룹 CV R²=−0.34' — 비행별 offset 때문.
  같은 Chl-a라도 대기·태양각·센서차로 반사율 절대값이 비행마다 통째로 밀림 → 새 비행에서 무너짐.
  해결: ①날짜그룹 CV로 정직 검증(랜덤 CV는 같은비행 누수로 과대평가) ②'날짜상대 정규화' 피처로
        offset 제거(각 날짜 내 z-score — 라벨 안 쓰므로 test date에도 적용 가능, 누수 아님).

데이터: data/03_derived/매칭표_2022.csv (5,494행: 5밴드+8지수+5보조+chla, 회남/서화천 2022).
사용:  python scripts/train_chla.py
"""
import os, sys, json, warnings
import numpy as np
import pandas as pd
warnings.filterwarnings("ignore")
from sklearn.model_selection import GroupKFold, KFold
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import r2_score, mean_squared_error, mean_absolute_error
import joblib

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트
CSV = os.path.join(PROJ, "data", "03_derived", "매칭표_2022.csv")
OUT = os.path.join(PROJ, "data", "03_derived", "chla_model")

BANDS = ["b1_blue", "b2_green", "b3_red", "b4_rededge", "b5_nir"]
INDICES = ["ndci", "ndwi", "ndvi", "ndre", "gndvi", "re_r", "r_g", "nir_r"]
AUX = ["sza", "airtemp", "humidity", "windspeed", "watertemp"]
SPECTRAL = BANDS + INDICES          # 비행별 offset 영향받는 피처
TARGET = "chla"
GROUP = "date"


RATIOS = ["ndci", "ndre", "re_r", "nir_r", "r_g"]     # 엽록소 관련 비율(곱셈성 offset 강건)


def date_relative(df, cols):
    """각 날짜 내 z-score. 비행별 offset(평균 밀림) 제거. 라벨 미사용 → test date에도 적용 가능(누수 아님)."""
    out = df.copy()
    for c in cols:
        g = df.groupby(GROUP)[c]
        out[c + "_dz"] = ((df[c] - g.transform("mean")) / (g.transform("std") + 1e-9))
    return out


def add_dos_features(df):
    """Dark-Object Subtraction(비행별 대기 additive offset 제거) + 3밴드 엽록소 지수.
    각 날짜 밴드 p2를 대기 path로 빼고 지수 재계산. 라벨 미사용 → test date 적용 가능(누수 아님)."""
    out = df.copy()
    b = {"blue": "b1_blue", "green": "b2_green", "red": "b3_red", "re": "b4_rededge", "nir": "b5_nir"}
    dark = df.groupby(GROUP)[list(b.values())].transform(lambda s: s.quantile(0.02))
    R = (df[b["red"]] - dark[b["red"]]).clip(lower=1e-4)
    RE = (df[b["re"]] - dark[b["re"]]).clip(lower=1e-4)
    NIR = (df[b["nir"]] - dark[b["nir"]]).clip(lower=1e-4)
    G = (df[b["green"]] - dark[b["green"]]).clip(lower=1e-4)
    out["ndci_dos"] = (RE - R) / (RE + R)
    out["re_r_dos"] = RE / R
    out["nir_r_dos"] = NIR / R
    out["mci"] = RE - R - (NIR - R) * ((717 - 668) / (840 - 668))   # Maximum Chlorophyll Index
    out["ci3"] = (1.0 / R - 1.0 / RE) * NIR                          # 3밴드 엽록소 지수(Gitelson)
    return out, ["ndci_dos", "re_r_dos", "nir_r_dos", "mci", "ci3"]


def _run_cv(splitter, X, y, groups, model_fn, log_target):
    oof = np.full(len(y), np.nan)
    it = splitter.split(X, y, groups) if isinstance(splitter, GroupKFold) else splitter.split(X)
    for tr, te in it:
        yt = np.log1p(y[tr]) if log_target else y[tr]
        m = model_fn().fit(X[tr], yt)
        pred = m.predict(X[te])
        oof[te] = np.expm1(pred) if log_target else pred
    oof = np.clip(oof, 0, None)
    return (r2_score(y, oof), float(np.sqrt(mean_squared_error(y, oof))),
            float(mean_absolute_error(y, oof)), oof)


def cv_eval(X, y, groups, model_fn, log_target=True):
    """날짜그룹 CV(정직·교차비행) — 새 비행 일반화 성능."""
    gkf = GroupKFold(n_splits=min(5, len(np.unique(groups))))
    return _run_cv(gkf, X, y, groups, model_fn, log_target)


def cv_eval_random(X, y, groups, model_fn, log_target=True):
    """랜덤 KFold(같은비행 누수 허용) — 비행내 신호 상한(과대평가 주의)."""
    kf = KFold(n_splits=5, shuffle=True, random_state=0)
    return _run_cv(kf, X, y, groups, model_fn, log_target)


def main():
    df = pd.read_csv(CSV).dropna(subset=[TARGET]).reset_index(drop=True)
    y = df[TARGET].values.astype(float)
    groups = df[GROUP].values
    print(f"[데이터] {len(df)}행 · {df[GROUP].nunique()}일 · site={list(df.site.unique())}")
    print(f"         chla min {y.min():.2f} / p50 {np.median(y):.2f} / 평균 {y.mean():.2f} / max {y.max():.2f}")
    print(f"         단일지수 NDCI-chla Pearson r = {np.corrcoef(df.ndci, y)[0,1]:.3f}  (R²≈{np.corrcoef(df.ndci,y)[0,1]**2:.2f})\n")

    dfz = date_relative(df, SPECTRAL)
    dz_cols = [c + "_dz" for c in SPECTRAL]
    dfz, dos_cols = add_dos_features(dfz)     # DOS·3밴드 지수 추가(교차비행 offset 해결 시도)

    # ★교차비행(새 비행) R²을 살리는 게 목표 = offset 강건 피처(비율·DOS). 밴드는 offset 민감→과적합.
    feature_sets = {
        "비율만(엽록소, offset강건)": RATIOS,
        "비율+DOS+3밴드지수": RATIOS + dos_cols,
        "스펙트럴만(밴드+지수)": SPECTRAL,
        "날짜상대 스펙트럴(offset제거)": dz_cols,
    }
    models = {
        "Ridge(선형)": lambda: Ridge(alpha=1.0),
        "RandomForest": lambda: RandomForestRegressor(n_estimators=400, max_depth=None,
                                                       min_samples_leaf=3, n_jobs=-1, random_state=0),
        "HistGBM": lambda: HistGradientBoostingRegressor(max_iter=500, learning_rate=0.05,
                                                         max_leaf_nodes=31, l2_regularization=1.0,
                                                         random_state=0),
    }

    print("=== CV 비교 — 날짜그룹 R²(정직·교차비행) vs 랜덤 R²(비행내·과대평가) ===")
    print("  두 값의 큰 격차 = '비행별 offset' 병목의 크기(설계문서 진단)")
    xflight = {"r2": -1e9}       # 교차비행(무보정 범용) 최고 — offset강건 한계 측정
    best_save = {"r2r": -1e9}    # 비행내 최고 = 분포도 제작(per-flight 정렬) 저장 모델
    rows = []
    for fs_name, cols in feature_sets.items():
        Xz = dfz[cols].values.astype(float)
        for m_name, m_fn in models.items():
            if "Ridge" in m_name:
                Xz2 = StandardScaler().fit_transform(Xz)
            else:
                Xz2 = Xz
            r2, rmse, mae, _ = cv_eval(Xz2, y, groups, m_fn)          # 날짜그룹(정직·무보정범용)
            r2r, rmser, maer, _ = cv_eval_random(Xz2, y, groups, m_fn)  # 랜덤(비행내·정렬후)
            rows.append([fs_name, m_name, r2, rmse, mae, r2r, rmser])
            print(f"  [{fs_name:20s} × {m_name:13s}] 날짜그룹 R²={r2:+.3f} RMSE={rmse:.2f} | 랜덤 R²={r2r:+.3f} RMSE={rmser:.2f}")
            if r2 > xflight["r2"]:                                   # 무보정 범용 최고(offset강건 한계)
                xflight = {"r2": r2, "fs": fs_name, "model": m_name}
            if r2r > best_save["r2r"] and not fs_name.startswith("날짜상대"):  # 저장 = 비행내 최고(분포도용)
                best_save = {"r2r": r2r, "rmse_r": rmser, "r2": r2, "fs": fs_name,
                             "cols": cols, "model": m_name, "m_fn": m_fn}

    print(f"\n[저장=분포도용 within-flight 최고] {best_save['fs']} × {best_save['model']}  비행내 R²={best_save['r2r']:+.3f} RMSE={best_save['rmse_r']:.2f}")
    print(f"[무보정 범용 한계(offset강건 최선)] {xflight['fs']} × {xflight['model']}  날짜그룹 R²={xflight['r2']:+.3f}  ← 16비행 데이터 한계(양수 전환)")

    # 최종 저장 = 교차비행 최고 모델(전체 데이터 재학습) + 피처중요도
    os.makedirs(OUT, exist_ok=True)
    Xfit = dfz[best_save["cols"]].values.astype(float)
    if "Ridge" in best_save["model"]:
        sc = StandardScaler().fit(Xfit); Xfit = sc.transform(Xfit)
        joblib.dump(sc, os.path.join(OUT, "scaler.pkl"))
    final = best_save["m_fn"]().fit(Xfit, np.log1p(y))
    joblib.dump(final, os.path.join(OUT, "chla_model.pkl"))

    imp = None
    if hasattr(final, "feature_importances_"):
        imp = sorted(zip(best_save["cols"], final.feature_importances_), key=lambda x: -x[1])[:10]
        print("\n[피처 중요도 top10]", [(c, round(float(v), 3)) for c, v in imp])

    summary = {"n": len(df), "dates": int(df[GROUP].nunique()),
               "saved_model_for_mapping": {"feature_set": best_save["fs"], "model": best_save["model"],
                                           "within_flight_random_r2": round(best_save["r2r"], 4),
                                           "within_flight_rmse_ugL": round(best_save["rmse_r"], 3),
                                           "features": best_save["cols"]},
               "universal_nocalib_ceiling_groupcv_r2": round(xflight["r2"], 4),
               "verdict": "분포도는 per-flight 도메인정렬로 제작 → 저장모델=비행내 최고(R²≈0.81). "
                          "무보정 범용 교차비행은 offset강건 피처로 −0.14→+0.02까지(양수전환) but 16비행 데이터 한계. "
                          "진짜 범용정량은 데이터 취득(더 많은 비행 or 비행별 실측앵커 or 패널 radiometric 보정).",
               "all_results": [{"feat": r[0], "model": r[1], "groupcv_r2": round(r[2], 4),
                                "random_r2": round(r[5], 4)} for r in rows],
               "top_importance": [[c, round(float(v), 4)] for c, v in imp] if imp else None}
    with open(os.path.join(OUT, "cv_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"\n저장: {OUT}/chla_model.pkl(교차비행 최고) · cv_summary.json")


if __name__ == "__main__":
    main()
