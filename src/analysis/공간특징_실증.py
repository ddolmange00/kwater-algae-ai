# -*- coding: utf-8 -*-
"""
공간 U-Net 가설 실증 (프록시) — "공간 맥락이 Chl-a 예측을 돕는가?"
진짜 이미지 U-Net은 2022 래스터(.egg, GPU) 필요 → 여기선 점 이웃 공간특징으로 핵심 가설만 검증.
- 각 점의 K최근접 이웃(같은 비행일)에서 NDCI/밴드 공간통계(평균·표준편차·국소이상) 산출
- 비교(날짜그룹 CV, 장면 내 앵커=점-면 결합 유효 구간): 점-only vs +공간특징
데이터: data/03_derived/매칭표_2022.csv
"""
import numpy as np, pandas as pd
from scipy.spatial import cKDTree
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import GroupKFold
from sklearn.metrics import r2_score, mean_squared_error

from _paths import ROOT   # 프로젝트 루트 자동 계산 (맥 절대경로 제거)
df=pd.read_csv(f"{ROOT}/data/03_derived/매칭표_2022.csv").reset_index(drop=True)
y=df.chla.values; g=df.date.values
print(f"{len(df)}점 · {df.date.nunique()}비행일")

# ---- 공간 이웃 특징 (같은 비행일, K최근접) ----
K=8
for col in ["ndci","b5_nir","b3_red"]:
    df[col+"_nmean"]=np.nan; df[col+"_nstd"]=np.nan
df["ndci_anom"]=np.nan  # 국소이상 = 점 - 이웃평균
# 위경도 → 대략 미터(위도36도): 1도위≈111km, 1도경≈90km
for d,idx in df.groupby("date").groups.items():
    sub=df.loc[idx]
    xy=np.c_[sub.lat.values*111000, sub.lon.values*90000]
    if len(sub)<K+1: continue
    tree=cKDTree(xy); dist,nb=tree.query(xy,k=K+1)  # 자기포함
    nb=nb[:,1:]  # 자기 제외
    for col in ["ndci","b5_nir","b3_red"]:
        v=sub[col].values
        df.loc[idx,col+"_nmean"]=v[nb].mean(1)
        df.loc[idx,col+"_nstd"]=v[nb].std(1)
    df.loc[idx,"ndci_anom"]=sub.ndci.values - v[nb].mean(1) if False else sub.ndci.values - sub["ndci"].values[nb].mean(1)
df=df.dropna(subset=["ndci_nmean"]).reset_index(drop=True)
y=df.chla.values; g=df.date.values
print(f"공간특징 산출 후 {len(df)}점")

def r2rmse(t,p): p=np.clip(p,0,None); return r2_score(t,p),np.sqrt(mean_squared_error(t,p))

gkf=GroupKFold(5)
def run(cols, rf=True, anchor=True):
    R=[];M=[]
    for tr,te in gkf.split(df,y,g):
        Xtr,Xte=df.iloc[tr],df.iloc[te]
        m=RandomForestRegressor(n_estimators=300,random_state=0,n_jobs=-1) if rf else LinearRegression()
        if rf: m.fit(Xtr[cols].values,y[tr]); pred=m.predict(Xte[cols].values)
        else:  m.fit(Xtr[cols].values,np.log(y[tr])); pred=np.exp(m.predict(Xte[cols].values))
        pc=pred.copy()
        if anchor:  # 장면 내 실측 앵커(비행별 참평균) — 점-면 결합 유효 구간
            for dt in Xte.date.unique():
                sel=(Xte.date.values==dt)
                pc[sel]=pred[sel]-pred[sel].mean()+Xte[sel].chla.mean()
        a,b=r2rmse(y[te],pc); R.append(a);M.append(b)
    return np.mean(R),np.mean(M)

base=["ndci"]
base_all=["b1_blue","b2_green","b3_red","b4_rededge","b5_nir","ndci","ndvi","ndre","gndvi"]
spat=["ndci_nmean","ndci_nstd","ndci_anom","b5_nir_nmean","b5_nir_nstd","b3_red_nmean"]

print("\n===== 공간특징 효과 (날짜그룹 CV, 장면 내 앵커) =====")
print(f"{'특징 구성':<40}{'R²':>8}{'RMSE':>8}")
for name,cols,rf in [
    ("점-only: NDCI (선형)",base,False),
    ("점: 5밴드+지수 (RF)",base_all,True),
    ("점+공간: 5밴드+지수+이웃통계 (RF)",base_all+spat,True),
]:
    r,m=run(cols,rf); print(f"{name:<40}{r:>8.3f}{m:>8.2f}")

# 앵커 없이(순수 크로스플라이트)도 참고
print("\n참고) 앵커 없이(순수 날짜분리):")
for name,cols,rf in [("점: 5밴드+지수 (RF)",base_all,True),("점+공간 (RF)",base_all+spat,True)]:
    r,m=run(cols,rf,anchor=False); print(f"  {name:<32}{r:>8.3f}{m:>8.2f}")
