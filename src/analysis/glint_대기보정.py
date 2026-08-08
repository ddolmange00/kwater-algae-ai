# -*- coding: utf-8 -*-
"""
glint/대기 보정 실증 — 환경/기하로 반사율을 "보정"하면 NDCI-Chl-a 정확도가 오르나?
(대표님 가설의 실현 가능한 형태: 환경을 피처로 넣는 게 아니라 영상을 고치는 것)
- glint 제거: 물은 NIR을 강흡수 → NIR 잔여=수면반사(glint). 밴드에서 glint(≈NIR 초과분) 차감(Hedley식).
- 대기보정(DOS): 비행별 각 밴드의 어두운값(p01) 차감(경로복사 제거).
- 비교: 원본 NDCI vs 보정 NDCI → 비행내부 상관 r + 앵커 R²
데이터: data/03_derived/매칭표_2022.csv
"""
import numpy as np, pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import GroupKFold
from sklearn.metrics import r2_score, mean_squared_error

from _paths import ROOT   # 프로젝트 루트 자동 계산 (맥 절대경로 제거)
df=pd.read_csv(f"{ROOT}/data/03_derived/매칭표_2022.csv").reset_index(drop=True)
y=df.chla.values; g=df.date.values
print(f"{len(df)}점 · {df.date.nunique()}비행일")
print(f"NIR(물) 중앙 {df.b5_nir.median():.4f} — 물은 NIR 낮아야 정상")

def ndci(re,r): return (re-r)/(re+r+1e-9)
df["ndci_raw"]=ndci(df.b4_rededge, df.b3_red)

# 비행별 보정
R_g=np.zeros(len(df)); RE_g=np.zeros(len(df))
R_a=np.zeros(len(df)); RE_a=np.zeros(len(df))
for d,idx in df.groupby("date").groups.items():
    s=df.loc[idx]
    # glint: NIR 5%분위=청정수 기준, 초과분을 밴드에서 차감(스펙트럼 평탄 가정)
    nb=np.percentile(s.b5_nir,5); glint=np.clip(s.b5_nir-nb,0,None)
    R_g[df.index.get_indexer(idx)]=np.clip(s.b3_red-glint,1e-6,None)
    RE_g[df.index.get_indexer(idx)]=np.clip(s.b4_rededge-glint,1e-6,None)
    # 대기보정(DOS): 밴드별 1%분위(경로복사) 차감
    R_a[df.index.get_indexer(idx)]=np.clip(s.b3_red-np.percentile(s.b3_red,1),1e-6,None)
    RE_a[df.index.get_indexer(idx)]=np.clip(s.b4_rededge-np.percentile(s.b4_rededge,1),1e-6,None)
df["ndci_glint"]=ndci(RE_g,R_g)
df["ndci_atm"]=ndci(RE_a,R_a)
# glint+대기 결합
R_ga=np.clip(R_g-np.array([np.percentile(R_g[df.date.values==d],1) for d in df.date.values]),1e-6,None)
RE_ga=np.clip(RE_g-np.array([np.percentile(RE_g[df.date.values==d],1) for d in df.date.values]),1e-6,None)
df["ndci_both"]=ndci(RE_ga,R_ga)

# 비행내부 상관 (보정 효과의 1차 지표)
print("\n비행내부 상관 r(NDCI, Chl-a) 평균:")
for c in ["ndci_raw","ndci_glint","ndci_atm","ndci_both"]:
    rs=[df[df.date==d][c].corr(df[df.date==d].chla) for d in df.date.unique() if (df.date==d).sum()>30]
    print(f"  {c:<12} {np.nanmean(rs):+.3f}")

# 앵커 R² (장면 내 실측 앵커)
def r2rmse(t,p): p=np.clip(p,0,None); return r2_score(t,p),np.sqrt(mean_squared_error(t,p))
gkf=GroupKFold(5)
def run(col):
    R=[];M=[]
    for tr,te in gkf.split(df,y,g):
        Xtr,Xte=df.iloc[tr],df.iloc[te]
        m=LinearRegression().fit(Xtr[[col]].values,np.log(y[tr]))
        pred=np.exp(m.predict(Xte[[col]].values)); pc=pred.copy()
        for dt in Xte.date.unique():
            sel=(Xte.date.values==dt); pc[sel]=pred[sel]-pred[sel].mean()+Xte[sel].chla.mean()
        a,b=r2rmse(y[te],pc); R.append(a);M.append(b)
    return np.mean(R),np.mean(M)
print("\n앵커 R² (날짜그룹 CV, 장면 내 실측 앵커):")
print(f"{'NDCI 종류':<14}{'R²':>8}{'RMSE':>8}")
for c in ["ndci_raw","ndci_glint","ndci_atm","ndci_both"]:
    r,m=run(c); print(f"{c:<14}{r:>8.3f}{m:>8.2f}")
