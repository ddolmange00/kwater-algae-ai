# -*- coding: utf-8 -*-
"""Stage2 — 합성 radiometric offset 증강 (domain randomization).  개발: 팀원

원리: 16비행밖에 없어 모델이 비행별 offset을 못 배운다 → 각 비행 반사율에 무작위
      곱셈 gain·가법 path·조도 스케일을 합성 적용해 '가상 비행' 수천 개 생성(같은 Chl-a).
      모델이 offset에 강제 불변해지고, 16비행 소표본 한계를 증강으로 돌파.
근거: Tobin 2017(domain randomization) · PMC11665780 Calibration-Jitter(반사판 ±10%STD → F1 +3~4pp).
★규칙: 증강 범위는 '실제 변동원'만 반영 — 16비행 반사율 분산에서 실측 bound(비현실 증강은 소수클래스 악화).
"""
import numpy as np


def estimate_offset_stats(R, groups):
    """비행별 물픽셀 반사율에서 offset 변동을 실측 → 증강 범위 도출.
       R=(N,5) 반사율, groups=(N,) 비행일. 반환 dict(밴드별 gain σ, path σ)."""
    R = np.asarray(R, float); groups = np.asarray(groups)
    per_flight_mean = np.array([R[groups == g].mean(0) for g in np.unique(groups)])  # (F,5)
    band_mean = per_flight_mean.mean(0) + 1e-9
    gain_sigma = (per_flight_mean / band_mean).std(0)          # 비행간 곱셈 변동(밴드별)
    path_sigma = per_flight_mean.std(0)                        # 비행간 가법 변동(밴드별, 반사율 단위)
    return {"gain_sigma": gain_sigma, "path_sigma": path_sigma}


def augment_offset(R, stats, rng, gain_scale=1.0, path_scale=1.0):
    """한 배치에 무작위 offset 적용: ρ' = g·ρ + b (+ 전역 조도). 밴드별 g,b는 실측 σ에서.
       R=(N,5) → 같은 shape. rng=np.random.Generator."""
    R = np.asarray(R, float)
    g = rng.normal(1.0, stats["gain_sigma"] * gain_scale, size=(1, 5)).clip(0.6, 1.6)
    b = rng.normal(0.0, stats["path_sigma"] * path_scale, size=(1, 5))
    glob = rng.normal(1.0, 0.05)                              # 전역 조도(구름·태양각)
    return (R * g * glob + b).clip(0, None)


def make_virtual_flights(R, y, groups, stats, n_aug=5, seed=0):
    """각 실비행을 n_aug개 가상비행으로 증강해 (offset-불변) 학습 데이터 확장.
       반환: R_aug(N*(1+n_aug),5), y_aug, groups_aug(가상은 '<날짜>_aug<k>')."""
    rng = np.random.default_rng(seed)
    Rs, ys, gs = [np.asarray(R, float)], [np.asarray(y)], [np.asarray(groups).astype(str)]
    for k in range(n_aug):
        Ra = np.empty_like(Rs[0])
        for g in np.unique(groups):
            m = np.asarray(groups) == g
            Ra[m] = augment_offset(Rs[0][m], stats, rng)       # 비행 단위로 일관된 offset
        Rs.append(Ra); ys.append(ys[0]); gs.append(np.char.add(gs[0], f"_aug{k}"))
    return np.concatenate(Rs), np.concatenate(ys), np.concatenate(gs)
