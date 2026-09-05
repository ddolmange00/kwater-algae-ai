# -*- coding: utf-8 -*-
"""흰 스컴 찾기와 심기 — 지수가 아니라 **색과 위치**로.

왜 지수를 안 쓰는지는 `scum/__init__.py`. 여기는 그 규칙 한 벌이다. 계산은 순수하다 —
파일도 경로도 모르고 배열만 받는다 (부르는 쪽은 `apply.py` · `mask.py` · `formula.py`).

    find()      찾기 — AI 녹조 ∧ RedEdge/Green ≥ 0.15 (근적외 어깨)
    overlay()   심기 — 판정이 비워 둔 흰 구멍만 채운다
"""
from __future__ import annotations

import numpy as np


def whiteness(rgb, valid):
    """채널별 2~98% 스트레치 뒤 `min(R,G,B)`.

    **min** 인 것이 핵심이다 — 세 밴드가 **다** 밝아야 흰색이다. 합이나 평균으로 재면
    Green 만 튀는 초록 숲이 같이 걸린다. 스트레치를 촬영일마다 다시 잡는 것은 굽기가
    상대반사율이라 절대값을 믿을 수 없기 때문이다 (README 「알아 둘 것」).
    """
    S = np.zeros(rgb.shape[:2] + (3,), np.float32)
    for c in range(3):
        ch = rgb[..., c].astype(np.float32)
        lo, hi = np.nanpercentile(ch[valid], 2), np.nanpercentile(ch[valid], 98)
        S[..., c] = np.clip((ch - lo) / (hi - lo + 1e-6), 0, 1)
    return S, S.min(axis=2)
SCUM_REG = 0.15        # RedEdge/Green 문턱 — 아래 실측 근거
SCUM_MIN_PX = 60       # 이보다 작은 덩어리는 잡티


def reg_from_ndci(red, green, ndci):
    """RedEdge/Green — 굽기에 RE 밴드가 없어 NDCI 로 되살린다.

        NDCI = (RE − Red)/(RE + Red)   ⇒   RE = Red·(1 + NDCI)/(1 − NDCI)

    NDCI 가 1 에 가까우면 분모가 0 으로 가 불안정하다. 그때는 나눗셈 대신 큰 값을
    주는 편이 맞다 — RE 가 Red 보다 압도적이라는 뜻이고, 그것은 스컴 쪽이다.
    """
    den = 1.0 - ndci
    re = np.where(den > 1e-3, red * (1.0 + ndci) / np.where(den > 1e-3, den, 1.0),
                  red * 2000.0)
    return re / (green + 1e-9)


def find(algae, red, green, ndci, valid=None, t=SCUM_REG, min_px=SCUM_MIN_PX):
    """수면에 뜬 짙은 집적(스컴) → 이진 마스크(H,W).

    ## 기준 (2026-09-05 · 사람 라벨 4일치 32만 화소로 다시 잡음)

        스컴 = AI 가 녹조라 한 화소        ← 육지·그림자·맑은 물은 모델이 이미 뺐다
                ∧ RedEdge / Green ≥ 0.15   ← 근적외 어깨가 섰다 = 두꺼운 생체량

    ## 왜 RedEdge 인가

    사람이 **녹조**라 칠한 화소를 NDWI 부호로 갈라 보면 밴드가 이렇게 갈린다:

        밴드      보통 녹조   스컴    배수
        Blue        0.452   0.565   ×1.25
        Green       1.065   1.571   ×1.48
        Red         0.100   0.158   ×1.57
        RedEdge     0.110   0.374   ×3.40      ←
        NIR         0.338   1.940   ×5.74      ←

    **가시광은 1.2~1.6 배만 오르는데 근적외 쪽은 3.4·5.7 배로 뛴다.** 물에 뜬 두꺼운
    생체량의 서명이다.

    옛 기준은 「가시광 흰색」(촬영일마다 2~98 % 스트레치)이었는데 자가 날마다 바뀌어
    못 썼다 — 같은 「0.60」이 20230904 는 43.1 ha, 20220812 는 0.81 ha 였다.

    ## 왜 NDWI 가 아닌가 — 기존식은 너무 늦게 반응한다

    기존식(NDWI < 0)은 「NIR 이 Green 을 **넘어야**」 한다. 그것은 아주 두꺼워진 뒤다.
    RedEdge 는 그보다 훨씬 먼저 선다. 사람이 녹조라 칠했지만 NDWI 는 「물」이라 한
    화소를 RE/Green 으로 나눠 보면:

        RE/Green      화소     NDWI 중앙   NIR 중앙
        ~0.10       112,023     +0.652     0.218     ← 전형적인 녹조
        0.10~0.14    74,046     +0.466     0.429
        0.14~0.17    11,768     +0.340     0.676
        0.17~0.20     4,608     +0.196     0.920
        ≥0.20         3,265     +0.050     1.316     ← 맑은 물(0.287)의 4.6 배인데
        스컴         34,905     -0.087     1.939        NDWI 는 아직 「물」이라 한다

    연속체다. 0.15 에서 끊으면 기존식이 잡던 것의 98 % 를 지키면서 **기존식이 놓친
    것을 41 % 더** 얹고, 물 오탐은 0.20 % 다.

    정사영상 실측 (AI 녹조 안에서):

        촬영일      AI 녹조    기존 NDWI    이 식     배수
        20220812     8.1 ha    5.59 ha    6.00 ha   1.1
        20220831    50.8 ha    1.52 ha    4.72 ha   3.1
        20230831    72.4 ha    0.40 ha    1.19 ha   3.0
        20230904    73.6 ha    2.12 ha   17.09 ha   8.0
        20231012    22.9 ha    0.08 ha    0.39 ha   4.8

    20230831 은 녹조가 72 ha 나 되는데 스컴은 1.2 ha 다 — 넓게 깔렸지만 뜨지 않은 날.
    20230904 는 73 ha 중 17 ha 가 스컴이다. 출동 판단이 갈리는 차이다.

    ## 인자

        algae   AI 가 녹조라 한 곳 (bool) — `isfinite(ai.tif:ai)`
        red     정사영상 Red      green  정사영상 Green
        ndci    규칙식 NDCI (score.tif) — RedEdge 를 되살리는 데 쓴다
    """
    from scipy.ndimage import binary_opening, find_objects, label

    m = np.asarray(algae, bool) & np.isfinite(ndci) & np.isfinite(red) & np.isfinite(green)
    if valid is not None:
        m &= np.asarray(valid, bool)
    if not m.any():
        return m
    with np.errstate(invalid="ignore", divide="ignore"):
        reg = reg_from_ndci(np.asarray(red, np.float32), np.asarray(green, np.float32),
                            np.asarray(ndci, np.float32))
    m &= np.isfinite(reg) & (reg >= t)
    if not m.any():
        return m

    m = binary_opening(m, iterations=1)
    lab, n = label(m)
    keep = np.zeros(n + 1, bool)
    for i, sl in enumerate(find_objects(lab), 1):
        if sl is not None and (lab[sl] == i).sum() >= min_px:
            keep[i] = True
    return keep[lab]


def overlay(bands, scum, value):
    """판정 5밴드 + 스컴 마스크 → **후처리가 붙은** 판정 5밴드와 실제 채운 곳.

        판정이 이미 그린 곳  judged = isfinite(ai) ∧ water>0.5 ∧ alpha>0   ← 손대지 않는다
        채우는 곳            fill   = scum ∧ ¬judged                        ← 흰 구멍만
            ai    ← value       (지수값이 아니라 '짙은 스컴' 이라는 깃발. 이유는 docs/SCUM.md)
            water ← 1.0         물마스크가 밀어낸 것을 되돌린다
            alpha ← max(alpha, 1)

    `bands` 는 **후처리 이전** 판정이어야 한다 — `judged` 를 거기서 세기 때문이다. 이미 심은
    판을 넣으면 채울 곳이 없다고 나온다.

    파일을 굽는 것은 `apply.py`, 메모리에서 견주는 것은 `formula.py` 다. 규칙이 두 군데로
    갈리면 **검증한 판과 화면에 뜬 판이 언젠가 달라지므로** 여기 한 곳에 둔다.
    """
    aiv, std, cnt, wat, alp = (np.asarray(b, np.float32).copy() for b in bands)
    judged = np.isfinite(aiv) & (wat > 0.5) & (alp > 0)
    fill = scum & ~judged
    aiv = np.where(fill, value, aiv)
    wat = np.where(fill, 1.0, wat)
    alp = np.where(fill, np.maximum(alp, 1.0), alp)
    return (aiv, std, cnt, wat, alp), fill
