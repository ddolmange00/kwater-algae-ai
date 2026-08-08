# -*- coding: utf-8 -*-
"""
앵커 현실화 — 이상적 앵커(참 평균) 대신 실제 회남 조류경보 실측값으로 비행별 offset 보정.
현실 조건: 조류경보는 주간(시간차) + 회남 고정지점(공간차 2.8km) + 실험실 Chl-a(측정법 차이).
비교: 이상적 앵커 R²=0.64 → 현실 앵커 R²=? (방어 가능한 실전 숫자)
"""
import numpy as np, pandas as pd, json
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import GroupKFold
from sklearn.metrics import r2_score, mean_squared_error

ROOT="/Users/ljm/한국수자원공사프로젝트"
df=pd.read_csv(f"{ROOT}/data/03_derived/매칭표_2022.csv")
df["d"]=pd.to_datetime(df.date.astype(str),format="%Y%m%d")

# 회남 조류경보 실측 (앵커 소스)
alg=json.load(open(f"{ROOT}/제작 자료/뷰어_2023-08-14/_source/조류경보_원자료.json",encoding='utf-8'))["data"]
hn=[(r["chckDe"].replace(".","-"),float(r["iemChla"])) for r in alg if r["swmnDetailNm"]=="회남" and r.get("iemChla") not in (None,"")]
hn=pd.DataFrame(hn,columns=["d","chla"]); hn["d"]=pd.to_datetime(hn.d)
hn=hn.sort_values("d")
print(f"회남 조류경보 실측 {len(hn)}건 (2022~2023)")

# 각 비행일 → 가장 가까운 회남 조류경보값 + 날짜차
anchor={}; gaps=[]
for dt in sorted(df.d.unique()):
    dt=pd.Timestamp(dt)
    i=(hn.d-dt).abs().idxmin(); gap=abs((hn.loc[i,"d"]-dt).days)
    anchor[dt]=hn.loc[i,"chla"]; gaps.append(gap)
    truemean=df[df.d==dt].chla.mean()
    print(f"  {dt.date()}: 조류경보앵커 {hn.loc[i,'chla']:.1f} (Δ{gap}일) vs 비행참평균 {truemean:.1f}")
print(f"평균 날짜차 {np.mean(gaps):.1f}일")

y=df.chla.values; g=df.date.values
def r2rmse(t,p): p=np.clip(p,0,None); return r2_score(t,p),np.sqrt(mean_squared_error(t,p))

# 앵커값 vs 비행 참평균 상관
tm=np.array([df[df.d==dt].chla.mean() for dt in sorted(df.d.unique())])
av=np.array([anchor[pd.Timestamp(dt)] for dt in sorted(df.d.unique())])
print(f"\n앵커(조류경보) vs 비행참평균 상관 r={np.corrcoef(av,tm)[0,1]:+.2f} · 조류경보/참평균 중앙비 {np.median(av/tm):.1f}배")

gkf=GroupKFold(5)
def run(mode):
    R=[];M=[]
    for tr,te in gkf.split(df,y,g):
        Xtr,Xte=df.iloc[tr],df.iloc[te]
        m=LinearRegression().fit(Xtr.ndci.values.reshape(-1,1),np.log(y[tr]))
        pred=np.exp(m.predict(Xte.ndci.values.reshape(-1,1)))
        # 역보정 계수: train 비행들의 log(참평균)-log(앵커) 평균 (station↔scene 오프셋)
        off=np.mean([np.log(Xtr[Xtr.d==dt].chla.mean())-np.log(anchor[pd.Timestamp(dt)]) for dt in Xtr.d.unique()])
        pc=pred.copy()
        for dt in Xte.d.unique():
            sel=(Xte.d.values==dt)
            if mode=='true': lvl=Xte[sel].chla.mean()
            elif mode=='raw': lvl=anchor[pd.Timestamp(dt)]
            else: lvl=anchor[pd.Timestamp(dt)]*np.exp(off)   # 역보정 앵커
            pc[sel]=pred[sel]-pred[sel].mean()+lvl
        a,b=r2rmse(y[te],pc); R.append(a);M.append(b)
    return np.mean(R),np.mean(M)

print("\n===== 앵커 현실화 (날짜그룹 CV, 정직) =====")
print(f"{'방법':<40}{'R²':>8}{'RMSE':>8}")
for mode,name in [('true','C. 이상적 앵커(참 평균) — 상한'),
                  ('raw','C-real1. 회남 조류경보 원값 앵커'),
                  ('cal','C-real2. 회남 조류경보 역보정 앵커(오프셋 학습)')]:
    r,m=run(mode); print(f"{name:<40}{r:>8.3f}{m:>8.2f}")
print("\n※ 무보정 baseline R²=-0.34. 앵커=회남 조류경보 주간값(2.8km·시간차 포함).")
