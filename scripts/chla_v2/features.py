# -*- coding: utf-8 -*-
"""Stage1 — offset-강건 분광 특징.  개발: 팀원

핵심: Chl-a 신호는 반사율의 '형태(shape)'에 있고, 비행별 offset은 주로 '크기·baseline'을 건드린다.
      → 곱셈불변(밴드비·SAM) + 가법불변(미분) 특징을 조합해 두 종류 offset을 상호보완 방어.

밴드 순서(입력) = [Blue490, Green560, Red668, RedEdge717, NIR840].
근거: Mishra&Mishra 2012(NDCI) · Dall'Olmo&Gitelson 2005(2-band) · Rundquist1996/Chen2013(미분) · SAM.
※ REP(red-edge position)는 700·740nm 밴드 부재로 산출 불가(기각). QAA/GIOP 5밴드 비권장(기각).
"""
import numpy as np

BAND_NM = np.array([490.0, 560.0, 668.0, 717.0, 840.0])   # MicaSense 중심파장
EPS = 1e-9


def ndci(R):
    """(RedEdge−Red)/(RedEdge+Red). 곱셈 offset 상쇄. R=(...,5) 마지막축 밴드."""
    red, re = R[..., 2], R[..., 3]
    return (re - red) / (re + red + EPS)


def ratio_2band(R):
    """RedEdge/Red (Dall'Olmo&Gitelson). 곱셈불변."""
    return R[..., 3] / (R[..., 2] + EPS)


def rededge_slope(R):
    """red-edge 이산 1차 미분 (R717−R668)/(717−668). 가법 baseline 제거(d/dλ[const]=0)."""
    return (R[..., 3] - R[..., 2]) / (717.0 - 668.0)


def nir_red_slope(R):
    """(R840−R668)/(840−668) — red→NIR 기울기(보조 가법불변)."""
    return (R[..., 4] - R[..., 2]) / (840.0 - 668.0)


def spectral_angle(R, ref_hi, ref_lo):
    """고농도·저농도 기준 스펙트럼과의 각도(라디안). 곱셈(조도)에 완전불변.
       ref_hi/ref_lo = (5,) 기준 반사율 벡터(예: 학습셋 상/하위 Chl-a 픽셀 평균)."""
    def ang(a, b):
        a = a / (np.linalg.norm(a, axis=-1, keepdims=True) + EPS)
        bn = b / (np.linalg.norm(b) + EPS)
        return np.arccos(np.clip((a * bn).sum(-1), -1, 1))
    return ang(R, ref_hi), ang(R, ref_lo)


def gons_chla(R, aw665=0.40, aw705=0.71, astar=0.0142, p=1.06, a=1.61):
    """Gons 반해석 Chl-a(보조). ★NIR840≠778이라 상수 재보정 필수 — sanity/잔차용, load-bearing 금지.
       근거 Gons 2005 / inrae SISPPEO CHLAGons."""
    red, re, nir = R[..., 2], R[..., 3], R[..., 4]
    bb = a * nir / (0.082 - 0.6 * nir + EPS)
    a_phy = (re / (red + EPS)) * (aw705 + bb) - aw665 - bb ** p
    return np.clip(a_phy / astar, 0, None)


def build(R, ref_hi=None, ref_lo=None, include_raw=True, include_gons=True):
    """offset-강건 특징벡터 조립. R=(N,5) 반사율 → (N, F). ref_hi/lo 없으면 SAM 생략.
       반환: (특징배열, 컬럼명 리스트)."""
    R = np.asarray(R, float)
    feats, names = [], []
    feats += [ndci(R), ratio_2band(R), rededge_slope(R), nir_red_slope(R)]
    names += ["ndci", "ratio_re_r", "slope_re", "slope_nir"]
    if include_gons:
        feats.append(gons_chla(R)); names.append("gons")
    if ref_hi is not None and ref_lo is not None:
        ah, al = spectral_angle(R, np.asarray(ref_hi, float), np.asarray(ref_lo, float))
        feats += [ah, al]; names += ["sam_hi", "sam_lo"]
    if include_raw:                       # 보정된 반사율(패널정규화 후)은 정보 보강
        for i, nm in enumerate(["blue", "green", "red", "rededge", "nir"]):
            feats.append(R[..., i]); names.append("b_" + nm)
    return np.stack(feats, -1), names


def anchor_spectra(R, y, q=0.1):
    """SAM 기준 스펙트럼: 상위/하위 q 분위 Chl-a 픽셀의 평균 반사율. (ref_hi, ref_lo)."""
    y = np.asarray(y); R = np.asarray(R, float)
    hi = y >= np.quantile(y, 1 - q); lo = y <= np.quantile(y, q)
    return R[hi].mean(0), R[lo].mean(0)
