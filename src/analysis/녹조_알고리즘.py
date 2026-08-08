# -*- coding: utf-8 -*-
"""
K-water 녹조(Chl-a) 분포도 — 기본 알고리즘 식 (팀원 핸드오프용)
================================================================
밴드 순서(절대 고정): 1=Blue 2=Green 3=Red 4=RedEdge(717nm) 5=NIR(840nm), 반사율 0~1.

이 모듈은 "정답지(현장 실측)가 영상 안에 없어" 로컬 학습이 불가한 상황에서,
문헌·경험식 눈금으로 Chl-a 분포도를 만드는 기본식(baseline)을 제공한다.
팀원은 이 식의 출력을 '기준'으로 삼아, 수천 장으로 학습한 딥러닝/머신러닝이
이 기준과 얼마나·어떻게 달라지는지로 개선을 판단할 수 있다.

⚠️ 한계(반드시 인지):
 - 두 식 모두 문헌/경험 계수이며 대청호 실측으로 보정된 값이 아니다.
 - RedEdge 중심이 717nm라 NDCI 문헌 최적(705nm)과 달라, 실측 확보 시 계수 재보정 필요.
 - 따라서 산출 Chl-a의 '절대값'은 불확실하고, 신뢰할 수 있는 것은 주로 '공간 패턴(상대분포)'이다.
"""
import numpy as np
EPS = 1e-6

# ---- 분광 지수 ----
def ndwi(G, NIR):   # 물>0
    return (G - NIR) / (G + NIR + EPS)

def ndci(RE, R):    # 녹조 지수
    return (RE - R) / (RE + R + EPS)

def ndvi(NIR, R):   # 식생 지수 (스컴 vs 그림자 산림 판별용)
    return (NIR - R) / (NIR + R + EPS)

def water_mask(B, G, R, RE, NIR, ndwi_thr=0.0, ndci_thr=0.25, nir_cap=0.15,
               ndvi_cap=0.45, zone_frac=0.0125):
    """물마스킹 v2 — 맑은 물 + 저수지 녹조 스컴을 유지하되 그림자 산림은 배제.
       물 = NDWI>ndwi_thr  OR  (NDCI>ndci_thr AND NIR<nir_cap AND NDVI<ndvi_cap AND [주수체 인접대])
       근거(All.tif 실측): NDWI 단독은 물속 스컴의 절반을 놓침(스컴은 NIR 높아 NDWI 음수).
       그러나 NDCI만 되살리면 이 산림 우세 씬에서 '스컴후보'의 76%가 그림자 산림이 새어든다.
       NDVI가 저수지 스컴(~0.33)과 산림(~0.82)을 분리 → NDVI<ndvi_cap 캡 + 주수체 인접대(zone) 한정으로
       저수지 스컴 89% 회복·산림 오포함 0.8%(=NDWI 원본 수준). zone_frac은 해상도 비례(영상폭×frac px)."""
    from scipy import ndimage
    w = ndwi(G, NIR) > ndwi_thr
    algae = (ndci(RE, R) > ndci_thr) & (NIR < nir_cap) & (ndvi(NIR, R) < ndvi_cap)
    if zone_frac:
        lbl, n = ndimage.label(w)
        if n:
            sz = ndimage.sum(np.ones(lbl.shape), lbl, range(1, n + 1))
            mainw = np.isin(lbl, list(np.where(sz > sz.max() * 0.1)[0] + 1))
            zone = ndimage.binary_dilation(mainw, iterations=max(1, int(zone_frac * w.shape[1])))
            algae &= zone
    return w | algae

def water_mask_buffered(B, G, R, RE, NIR, erode_px=3, **kw):
    """물마스크에서 연안 얕은띠를 erode_px 만큼 침식(바닥반사 오탐 최소 차단).
       ⚠️ 녹조는 연안·정체수역에 몰리므로 과도한 침식은 신호를 표적 제거함(실측: 10px→녹조 21% 손실).
       기본 3px로 축소. 얕은띠 정밀 제거는 boundary 벡터 경계 사용 권장."""
    from scipy import ndimage
    return ndimage.binary_erosion(water_mask(B, G, R, RE, NIR, **kw), iterations=int(erode_px))

# ---- 알고리즘 ① 우리 식 (문헌 NDCI 변환) ----
def chla_ours(B, G, R, RE, NIR):
    """우리 식 — NDCI 선형 변환 (최은영 2021 드론 다중분광 계보, R²=0.86 보고).
       Chl-a = 95·NDCI + 3  [µg/L]
       ⚠️ 임시 계수: 우리 RedEdge=717nm는 문헌 705nm보다 파장이 커 NDCI가 낮게 나오므로,
          Sentinel-2용 3차식(chla_ours_s2cubic)은 우리 데이터를 크게 과소추정한다(검증됨).
          이 선형 기울기95·절편3은 가까운 회남 측정소 자릿수(2023-08-14 ≈ 20µg/L)에
          앵커한 provisional 값이며, 영상이 측정소를 덮는 실측 확보 시 반드시 재적합한다."""
    nd = ndci(RE, R)
    return np.clip(95.0 * nd + 3.0, 0, 200)

def chla_ours_s2cubic(B, G, R, RE, NIR):
    """참고용(우리 데이터엔 부적합): Sentinel-2용 NDCI 3차식(Mishra&Mishra 2012).
       717nm 센서에선 NDCI가 낮아 과소추정 → median ~6µg/L로 '녹조 없음'처럼 보임."""
    nd = ndci(RE, R)
    return np.clip(826.57*nd**3 - 176.43*nd**2 + 19.0*nd + 4.071, 0, 200)

# ---- 알고리즘 ② 원래 식 (K-water 회남 운영 경험식, 13항 로그회귀) ----
def chla_baseline(B, G, R, RE, NIR):
    """K-water 회남 지점 운영 알고리즘 원문(로그반사율 5 + 밴드비 지수 8)."""
    f = lambda a: np.clip(a, EPS, None)
    B_, G_, R_, RE_, N_ = map(f, (B, G, R, RE, NIR))
    tot = B_ + R_ + G_ + N_
    x = (102.948
         - 24.4753*np.log(B_) - 90.6903*np.log(G_) + 57.8104*np.log(R_)
         + 2.722*np.log(RE_) + 54.183*np.log(N_)
         + 49.9631*(N_-R_)/(N_+R_) + 4.8174*(N_-RE_)/(N_+RE_)
         - 116.6939*(N_-G_)/(N_+G_) - 4.8862*(N_/G_) - 76.5456*(N_-B_)/(N_+B_)
         - 139.2102*B_/tot - 299.3518*R_/tot + 28.6047*G_/tot)
    return np.clip(np.exp(np.clip(x, -30, 20)), 0, 200)

# ---- 두 식 차이(%) ----
def diff_percent(ours, baseline):
    """(우리 − 원래)/원래 × 100. 양수=우리 식이 더 높게 추정."""
    return (ours - baseline) / (baseline + EPS) * 100.0

if __name__ == "__main__":
    # 간단 자기검증(합성 반사율)
    b = np.array([0.03]); g = np.array([0.05]); r = np.array([0.025])
    re = np.array([0.06]); nir = np.array([0.11])
    print("water:", water_mask(b,g,r,re,nir))
    print("우리식 Chl-a:", chla_ours(b,g,r,re,nir))
    print("원래식 Chl-a:", chla_baseline(b,g,r,re,nir))
