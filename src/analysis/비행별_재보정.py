# -*- coding: utf-8 -*-
"""
비행별 재보정 실험 — 비행마다 NDCI 기준선이 흔들리는 문제를 보정하면 정확도가 회복되나?
데이터: 매칭표_2022.csv (5,494점, 17비행일)
방법 비교(모두 날짜그룹 5-fold, 누수 차단):
  A. 무보정(baseline)         : 전역 NDCI→Chl-a
  B. 비행별 NDCI 센터링        : 각 비행의 NDCI 평균을 빼서 offset 제거
  C. 비행별 앵커(1점 재보정)     : 각 비행의 실측 평균으로 bias 보정(현장 1점 있다고 가정)
참고: 비행 내부 상관 r(NDCI,Chl-a) — 분포도(상대 순위)의 상한
"""
import numpy as np, pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.model_selection import GroupKFold
from sklearn.metrics import r2_score, mean_squared_error

from _paths import ROOT   # 프로젝트 루트 자동 계산 (맥 절대경로 제거)
df=pd.read_csv(f"{ROOT}/data/03_derived/매칭표_2022.csv")
y=df.chla.values; g=df.date.values
print(f"{len(df)}점 · {df.date.nunique()}비행일")

def r2rmse(t,p): p=np.clip(p,0,None); return r2_score(t,p), np.sqrt(mean_squared_error(t,p))

# 비행 내부 상관 (분포도 상한)
rs=[]
for d,gg in df.groupby('date'):
    if len(gg)>30: rs.append(gg.ndci.corr(gg.chla))
print(f"\n비행 내부 상관 r(NDCI,Chl-a): 평균 {np.nanmean(rs):+.2f} (범위 {np.nanmin(rs):+.2f}~{np.nanmax(rs):+.2f})")
print(f"  → 같은 비행 안에선 NDCI가 Chl-a를 약하게 순위매김(분포도엔 유효). 절대예측이 어려운 것.")

gkf=GroupKFold(5)
def run(mode):
    R=[];M=[]
    for tr,te in gkf.split(df,y,g):
        Xtr,Xte=df.iloc[tr].copy(),df.iloc[te].copy()
        ntr=Xtr.ndci.values.copy(); nte=Xte.ndci.values.copy()
        if mode in ('B','C'):
            # 비행별 NDCI 센터링 (train은 각 비행평균, test는 자기 비행평균 — 추론시 그 영상 통계로 정규화 가능)
            ntr=ntr-Xtr.groupby('date')['ndci'].transform('mean').values
            nte=nte-Xte.groupby('date')['ndci'].transform('mean').values
        m=LinearRegression().fit(ntr.reshape(-1,1),np.log(y[tr]))
        pred=np.exp(m.predict(nte.reshape(-1,1)))
        if mode=='C':
            # 비행별 앵커: 각 test 비행의 실측 평균으로 bias 보정(현장 1점 가정)
            te_df=Xte.assign(pred=pred,true=y[te])
            for d,idx in te_df.groupby('date').groups.items():
                sel=te_df.index.get_indexer(idx)
                bias=te_df.loc[idx,'true'].mean()-te_df.loc[idx,'pred'].mean()
                pred[sel]=pred[sel]+bias
        a,b=r2rmse(y[te],pred); R.append(a);M.append(b)
    return np.mean(R),np.mean(M)

print("\n===== 재보정 효과 (날짜그룹 5-fold, 정직) =====")
print(f"{'방법':<28}{'R²':>9}{'RMSE':>9}")
for mode,name in [('A','A. 무보정(baseline)'),('B','B. 비행별 NDCI 센터링'),('C','C. 비행별 앵커(현장1점 재보정)')]:
    r,m=run(mode); print(f"{name:<28}{r:>9.3f}{m:>9.2f}")

# 비행 내부 절대예측(같은 비행 train/test, 상한 참고)
from sklearn.model_selection import train_test_split
wr=[]
for d,gg in df.groupby('date'):
    if len(gg)<60: continue
    Xt,Xv,yt,yv=train_test_split(gg.ndci.values,gg.chla.values,test_size=0.3,random_state=0)
    mm=LinearRegression().fit(Xt.reshape(-1,1),np.log(yt))
    a,_=r2rmse(yv,np.exp(mm.predict(Xv.reshape(-1,1)))); wr.append(a)
print(f"\n참고) 비행 내부 절대예측 평균 R² = {np.mean(wr):.3f} (같은 비행 안에서만)")
