# -*- coding: utf-8 -*-
"""
가설 검증: "비행일의 태양각(날짜·시간·위경도로 계산) + 대기상태(습도·기온)를 넣으면
비행별 반사도 불안정을 보정해 정확도가 오르는가?"
- 태양천정각을 표준 천문식으로 계산(시간 미상 → 정오 12:00 KST 가정)
- AI Hub CSV의 airtemp/humidity/windspeed = 대기 프록시(이미 있음)
- 날짜그룹 CV로 NDCI 단독 vs +태양각+대기 비교
"""
import numpy as np, pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import GroupKFold
from sklearn.metrics import r2_score, mean_squared_error

from _paths import ASSETS   # 프로젝트 루트 자동 계산 (맥 절대경로 제거)

LAT, LON, TZ = 36.4365, 127.583, 9

def solar_zenith(doy, hour_local, lat=LAT, lon=LON, tz=TZ):
    decl = 23.45*np.sin(np.radians(360*(284+doy)/365.0))
    B = np.radians(360*(doy-81)/365.0)
    EoT = 9.87*np.sin(2*B) - 7.53*np.cos(B) - 1.5*np.sin(B)      # 분
    tc = 4*(lon - 15*tz) + EoT                                    # 시간보정(분)
    lst = hour_local + tc/60.0
    hra = np.radians(15*(lst - 12))
    latr, dr = np.radians(lat), np.radians(decl)
    elev = np.degrees(np.arcsin(np.sin(latr)*np.sin(dr) + np.cos(latr)*np.cos(dr)*np.cos(hra)))
    return 90 - elev

df = pd.read_csv(f"{ASSETS}/aihub_features.csv")
df = df[(df.chla>0) & (df.watertemp<=40)].copy()
df["doy"] = pd.to_datetime(df.date.astype(str), format="%Y%m%d").dt.dayofyear
df["sza"] = solar_zenith(df.doy.values, 12.0)   # 정오 가정

# ---------- 직접 검증: 비행별 NDCI 기준선이 태양각/습도로 설명되나 ----------
g = df.groupby("date").agg(ndci=("ndci","mean"), chla=("chla","mean"),
                           sza=("sza","mean"), hum=("humidity","mean"),
                           at=("airtemp","mean")).reset_index()
# 같은 Chl-a 대비 NDCI 잔차 = NDCI - (Chl-a로 예측한 NDCI)
lr = LinearRegression().fit(g[["chla"]], g["ndci"])
g["ndci_resid"] = g["ndci"] - lr.predict(g[["chla"]])   # 비행별 offset
print("=== 비행별 NDCI offset(같은 Chl-a 대비 잔차)이 무엇과 상관되나 ===")
for k in ["sza","hum","at"]:
    print(f"  r(offset, {k}) = {g['ndci_resid'].corr(g[k]):+.2f}")
print("  (|r|이 크면 그 변수로 비행별 흔들림을 보정 가능하다는 뜻)")

# ---------- 모델 검증: 날짜그룹 CV, NDCI 단독 vs +보정변수 ----------
def cv(cols, logt=True, rf=False):
    gkf = GroupKFold(5); r2s=[]; rms=[]
    for tri,tei in gkf.split(df, df.chla, df.date.values):
        Xtr,Xte = df.iloc[tri][cols].values, df.iloc[tei][cols].values
        ytr,yte = df.iloc[tri].chla.values, df.iloc[tei].chla.values
        m = RandomForestRegressor(n_estimators=300,random_state=0,n_jobs=-1) if rf else LinearRegression()
        if logt and not rf:
            m.fit(Xtr, np.log(ytr)); pred=np.exp(m.predict(Xte))
        else:
            m.fit(Xtr, ytr); pred=m.predict(Xte)
        pred=np.clip(pred,0,None)
        r2s.append(r2_score(yte,pred)); rms.append(np.sqrt(mean_squared_error(yte,pred)))
    return np.mean(r2s), np.std(r2s), np.mean(rms)

print("\n=== 날짜그룹 5-fold (누수 차단) — 보정변수 추가 효과 ===")
tests = [
 ("NDCI 단독",                         ["ndci"], True, False),
 ("NDCI + 태양각",                     ["ndci","sza"], True, False),
 ("NDCI + 태양각 + 습도·기온",          ["ndci","sza","humidity","airtemp"], True, False),
 ("5밴드+지수 + 태양각+대기 (RF)",       ["b1_blue","b2_green","b3_red","b4_rededge","b5_nir","ndci","re_r","r_g","nir_r","sza","humidity","airtemp","windspeed"], False, True),
]
print(f"{'모델':<32}{'R²':>10}{'RMSE':>9}")
for name,cols,logt,rf in tests:
    r2,sd,rm = cv(cols,logt,rf)
    print(f"{name:<32}{r2:>7.3f}±{sd:.2f}{rm:>9.2f}")
