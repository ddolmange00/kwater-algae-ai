# -*- coding: utf-8 -*-
"""
매칭표 생성 + 베이스라인 성능 (AI Hub 2022, 대청회남/서화천)
- 입력: aihub_features.csv (반사율·지수·Chl-a·현장공변량)
- 추가: 태양각(SZA, 2022 촬영시각 미상 → 11:00 KST 가정·근사), NDVI/NDRE/GNDVI
- 저장: data/03_derived/매칭표_2022.csv
- 베이스라인: ①회남13항식(고정) ②2019 NDCI식(고정) ③NDCI선형(적합) ④RandomForest
  검증 = 날짜그룹(정직) + 무작위(낙관 상한)
"""
import numpy as np, pandas as pd
from datetime import date
from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import GroupKFold, train_test_split
from sklearn.metrics import r2_score, mean_squared_error

from _paths import ROOT   # 프로젝트 루트 자동 계산 (맥 절대경로 제거)
df=pd.read_csv(f"{ROOT}/자료/aihub_features.csv")
n0=len(df)
df=df[(df.chla>0)&(df.watertemp<=40)].copy()
print(f"전체 {n0} → 정제 {len(df)} (chla>0 & 수온≤40)")

B,G,R,RE,NIR=df.b1_blue,df.b2_green,df.b3_red,df.b4_rededge,df.b5_nir
EPS=1e-10
# 파생지수
df["ndvi"]=(NIR-R)/(NIR+R+EPS)
df["ndre"]=(NIR-RE)/(NIR+RE+EPS)
df["gndvi"]=(NIR-G)/(NIR+G+EPS)
# 태양각 (2022 촬영시각 미상 → 11:00 KST 가정, 근사)
LAT,LON,TZ=36.44,127.58,9
doy=pd.to_datetime(df.date.astype(str),format="%Y%m%d").dt.dayofyear.values
def sza(doy,t=11.0):
    decl=23.45*np.sin(np.radians(360*(284+doy)/365))
    Bd=np.radians(360*(doy-81)/365); EoT=9.87*np.sin(2*Bd)-7.53*np.cos(Bd)-1.5*np.sin(Bd)
    LST=t+(4*(LON-15*TZ)+EoT)/60; H=np.radians(15*(LST-12))
    la,dr=np.radians(LAT),np.radians(decl)
    e=np.degrees(np.arcsin(np.sin(la)*np.sin(dr)+np.cos(la)*np.cos(dr)*np.cos(H)))
    return 90-e
df["sza"]=sza(doy)

# 매칭표 저장
cols=["key","site","date","lat","lon","b1_blue","b2_green","b3_red","b4_rededge","b5_nir",
      "ndci","ndwi","ndvi","ndre","gndvi","re_r","r_g","nir_r","sza",
      "airtemp","humidity","windspeed","watertemp","chla"]
import os; os.makedirs(f"{ROOT}/data/03_derived",exist_ok=True)
df[cols].to_csv(f"{ROOT}/data/03_derived/매칭표_2022.csv",index=False)
print(f"매칭표 저장: data/03_derived/매칭표_2022.csv ({len(df)}행 × {len(cols)}열)")

def r2rmse(y,p):
    p=np.clip(p,0,None)
    return r2_score(y,p), np.sqrt(mean_squared_error(y,p))

y=df.chla.values
print("\n===== 베이스라인 성능 =====")
print(f"{'모델':<34}{'R²':>9}{'RMSE':>9}   비고")

# ① 회남 13항식 (고정 — 적합 아님, 기존 운영 알고리즘 그대로 적용)
def honam13(B,G,R,RE,NIR):
    f=lambda a:np.clip(a,EPS,None); B_,G_,R_,RE_,N_=map(f,(B,G,R,RE,NIR)); tot=B_+R_+G_+N_
    x=(102.948-24.4753*np.log(B_)-90.6903*np.log(G_)+57.8104*np.log(R_)+2.722*np.log(RE_)+54.183*np.log(N_)
       +49.9631*(N_-R_)/(N_+R_)+4.8174*(N_-RE_)/(N_+RE_)-116.6939*(N_-G_)/(N_+G_)
       -4.8862*(N_/G_)-76.5456*(N_-B_)/(N_+B_)-139.2102*B_/tot-299.3518*R_/tot+28.6047*G_/tot)
    return np.clip(np.exp(np.clip(x,-30,20)),0,200)
p1=honam13(B.values,G.values,R.values,RE.values,NIR.values)
r,rm=r2rmse(y,p1); print(f"{'① 회남 13항식 (고정)':<34}{r:>9.3f}{rm:>9.2f}   기존 운영식 그대로 적용")

# ② 2019 보고서 NDCI 선형식 (고정)
p2=117.4*df.ndci.values+16.84
r,rm=r2rmse(y,p2); print(f"{'② 2019 NDCI식 117.4·NDCI+16.84':<34}{r:>9.3f}{rm:>9.2f}   기존 고정식")

# ③④ 적합 모델 — 날짜그룹 CV (정직) + 무작위 (낙관)
def cv_group(cols_,rf=False,logt=True):
    gkf=GroupKFold(5); rs=[];ms=[]
    for tr,te in gkf.split(df,y,df.date.values):
        Xtr,Xte=df.iloc[tr][cols_].values,df.iloc[te][cols_].values
        ytr,yte=y[tr],y[te]
        m=RandomForestRegressor(n_estimators=300,random_state=0,n_jobs=-1) if rf else LinearRegression()
        if logt and not rf: m.fit(Xtr,np.log(ytr)); p=np.exp(m.predict(Xte))
        else: m.fit(Xtr,ytr); p=m.predict(Xte)
        a,b=r2rmse(yte,p); rs.append(a);ms.append(b)
    return np.mean(rs),np.mean(ms)
def cv_rand(cols_,rf=False,logt=True):
    Xtr,Xte,ytr,yte=train_test_split(df[cols_].values,y,test_size=0.2,random_state=0)
    m=RandomForestRegressor(n_estimators=300,random_state=0,n_jobs=-1) if rf else LinearRegression()
    if logt and not rf: m.fit(Xtr,np.log(ytr)); p=np.exp(m.predict(Xte))
    else: m.fit(Xtr,ytr); p=m.predict(Xte)
    return r2rmse(yte,p)

spec=[("③ NDCI 선형(적합)",["ndci"],False,True),
      ("④ 5밴드+지수 RF",["b1_blue","b2_green","b3_red","b4_rededge","b5_nir","ndci","ndvi","ndre","gndvi","re_r","r_g","nir_r"],True,False),
      ("⑤ ④ + 공변량(태양각·수온·기상)",["b1_blue","b2_green","b3_red","b4_rededge","b5_nir","ndci","ndvi","ndre","gndvi","sza","watertemp","airtemp","humidity","windspeed"],True,False)]
print("  --- 적합 모델: 날짜그룹CV(정직) / 무작위(낙관 상한) ---")
for name,c,rf,lt in spec:
    rg,mg=cv_group(c,rf,lt); rr,mr=cv_rand(c,rf,lt)
    print(f"{name:<34}{rg:>9.3f}{mg:>9.2f}   (무작위 R²={rr:.3f})")

print("\n※ 참고: Chl-a 실측 중앙 %.2f, 표준편차 %.2f (µg/L) — 좁은 범위"%(np.median(y),np.std(y)))
