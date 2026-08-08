# -*- coding: utf-8 -*-
"""
NDCI → Chl-a 회귀 정확도 측정 (AI Hub 5809점 matchup)
- "정확도를 올리려면?"의 답을 실제 R²/RMSE로 확인.
- 여러 모델·검증방식 비교 → 무엇이 정확도를 얼마나 올리는지 정량화.
"""
import numpy as np, pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import r2_score, mean_squared_error
from sklearn.model_selection import GroupKFold

from _paths import ASSETS   # 프로젝트 루트 자동 계산 (맥 절대경로 제거)

df = pd.read_csv(f"{ASSETS}/aihub_features.csv")
print(f"전체 {len(df)}행")

# 정제: chla 유효 + 수온 이상치(>40℃, 물리불가) 제거 (QC 권고)
df = df[df["chla"].notna() & (df["chla"] > 0)].copy()
df = df[df["watertemp"] <= 40].copy()
print(f"정제 후 {len(df)}행 (수온≤40 필터)")
print(f"Chl-a: min={df.chla.min():.2f} 중앙={df.chla.median():.2f} 평균={df.chla.mean():.2f} max={df.chla.max():.2f}")
print(f"site: {df.site.value_counts().to_dict()}  split: {df.split.value_counts().to_dict()}")

def rmse(a,b): return float(np.sqrt(mean_squared_error(a,b)))

def evalset(model, Xtr, ytr, Xte, yte, logt=False):
    if logt:
        model.fit(Xtr, np.log(ytr))
        pred = np.exp(model.predict(Xte))
    else:
        model.fit(Xtr, ytr)
        pred = model.predict(Xte)
    pred = np.clip(pred, 0, None)
    return r2_score(yte, pred), rmse(yte, pred)

# ---------- 검증 A: 제공된 Train/Val 분할 ----------
tr = df[df.split=="Training"]; te = df[df.split=="Validation"]
print(f"\n[검증 A] 제공 분할  Train {len(tr)} / Val {len(te)}")
specs = {
 "① NDCI 선형 (2019 보고서식)":            (["ndci"], LinearRegression(), False),
 "② NDCI 선형 + log변환":                  (["ndci"], LinearRegression(), True),
 "③ 밴드비 3종(ndci,re_r,nir_r) 선형":     (["ndci","re_r","nir_r"], LinearRegression(), True),
 "④ 5밴드+지수 전체 선형":                 (["b1_blue","b2_green","b3_red","b4_rededge","b5_nir","ndci","re_r","r_g","nir_r"], LinearRegression(), True),
 "⑤ 5밴드+지수 RandomForest":             (["b1_blue","b2_green","b3_red","b4_rededge","b5_nir","ndci","re_r","r_g","nir_r"], RandomForestRegressor(n_estimators=300,random_state=0,n_jobs=-1), False),
 "⑥ ⑤ + 수온(현장공변량)":                (["b1_blue","b2_green","b3_red","b4_rededge","b5_nir","ndci","re_r","r_g","nir_r","watertemp"], RandomForestRegressor(n_estimators=300,random_state=0,n_jobs=-1), False),
}
print(f"{'모델':<34}{'R²':>8}{'RMSE(µg/L)':>12}")
for name,(cols,mdl,logt) in specs.items():
    r2,rm = evalset(mdl, tr[cols].values, tr.chla.values, te[cols].values, te.chla.values, logt)
    print(f"{name:<34}{r2:>8.3f}{rm:>12.2f}")

# ---------- 검증 B: 날짜 단위 분할(데이터 누수 차단) ----------
# 같은 날 인접점이 train/test 섞이면 과대평가 → 날짜(GroupKFold)로 정직 검증
print(f"\n[검증 B] 날짜 그룹 5-fold (누수 차단, 더 정직한 값)")
cols = ["b1_blue","b2_green","b3_red","b4_rededge","b5_nir","ndci","re_r","r_g","nir_r"]
groups = df.date.values
for label, mk, logt in [("NDCI 선형+log", None, True), ("5밴드+지수 RF", "rf", False)]:
    if label.startswith("NDCI"): use=["ndci"]
    else: use=cols
    gkf = GroupKFold(n_splits=5); r2s=[]; rms=[]
    for tri,tei in gkf.split(df, df.chla, groups):
        Xtr,Xte = df.iloc[tri][use].values, df.iloc[tei][use].values
        ytr,yte = df.iloc[tri].chla.values, df.iloc[tei].chla.values
        m = RandomForestRegressor(n_estimators=300,random_state=0,n_jobs=-1) if mk=="rf" else LinearRegression()
        r2,rm = evalset(m,Xtr,ytr,Xte,yte,logt); r2s.append(r2); rms.append(rm)
    print(f"  {label:<20} R²={np.mean(r2s):.3f}±{np.std(r2s):.3f}  RMSE={np.mean(rms):.2f}")

# ---------- 검증 C: 지역 교차(서화천→회남) 일반화 ----------
print(f"\n[검증 C] 서화천으로 학습 → 회남 예측 (타지역 일반화)")
tr2=df[df.site=="서화천"]; te2=df[df.site=="회남"]
if len(tr2) and len(te2):
    r2,rm = evalset(LinearRegression(), tr2[["ndci"]].values, tr2.chla.values, te2[["ndci"]].values, te2.chla.values, True)
    print(f"  NDCI+log: R²={r2:.3f} RMSE={rm:.2f}  (n_train={len(tr2)} n_test={len(te2)})")
