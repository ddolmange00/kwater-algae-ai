# -*- coding: utf-8 -*-
"""흰 스컴 찾기와 심기 — 지수가 아니라 **색과 위치**로.

왜 지수를 안 쓰는지는 `scum/__init__.py`. 여기는 그 규칙 한 벌이다. 계산은 순수하다 —
파일도 경로도 모르고 배열만 받는다 (부르는 쪽은 `apply.py` · `mask.py` · `formula.py`).

    find()      찾기 — 모델 물 ∧ ¬NDWI 물 ∧ 모델이 녹조 (NIR 튐)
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

SCUM_PROB = 0.50       # 모델 녹조 확률 문턱 (find 머리말 · 실측 근거)
SCUM_MIN_PX = 60       # 이보다 작은 덩어리는 잡티


def find(water_model, water_ndwi, prob=None, valid=None, lake=None,
         prob_t=SCUM_PROB, min_px=SCUM_MIN_PX):
    """수면에 뜬 짙은 집적(흰 스컴 · 조류 매트) → 이진 마스크(H,W).

    ## 기준을 다시 잡은 이유 (2026-09-05)

    옛 기준은 **가시광 흰색**이었다 — `min(R,G,B)` 를 촬영일마다 2~98 % 로 늘여
    0.60 이상. 두 군데가 무너진다.

        자가 날마다 바뀐다   스트레치가 그 날 장면의 밝기 폭에 맞춰지므로 「0.60」이
                             날마다 다른 것을 뜻한다. 실측: 흰정도 0.7~0.85 구간이
                             20230904 는 43.1 ha, 20220812 는 0.81 ha 였다.
        흰색이 안 갈린다     호수 전체가 녹조인 날은 물 자체가 밝아 스컴과 안 갈린다.
                             20230904 실측 — 스컴 후보 0.79 · 보통 물 0.69.

    ## 새 기준 — 물마스크 두 장의 차

    스컴의 물리는 하나다: **NIR 이 맑은 물의 몇 배로 튄다.** 그래서 NDWI 는 「육지」라
    밀어낸다. 옛날에는 그것이 판정을 죽이는 병이었지만(`__init__.py`), 2026-09-04 부터
    물 마스크를 **4-클래스 모델**이 낸다. 모델은 그 자리를 수면으로 본다.

        스컴 = 모델이 수면이라 한 곳  water_model
                ∧ NDWI 는 아니라 한 곳 ¬water_ndwi     ← 여기가 NIR 튐이다
                ∧ 모델이 녹조라 한 곳  prob ≥ prob_t   ← 물가 잡음을 뗀다
                ∧ 물 마스크 안        lake            (주면. 육지·둑·다리 배제)
                ∧ 잡티 제거           min_px

    두 물마스크의 **차**를 보는 것이 핵심이다. 흰색이라는 상대적인 자 대신, 같은 자리를
    두 방식이 다르게 본다는 **사실**을 쓴다 — 자가 필요 없다.

    실측 (4일 · prob_t 0.50):

        촬영일      스컴 ha   확률중앙   NDCI중앙   이미 심각
        20220812     4.97      0.98     +0.574      90 %
        20220831     1.17      0.96     +0.499     100 %
        20230831     0.08      0.78     +0.382      99 %
        20230904     1.57      1.00     +0.440      92 %

    NDCI 가 +0.38~0.57 로 심각 문턱(0.2)을 훌쩍 넘고 확률도 0.78~1.00 이다. **아주
    확실한 집합**이다. `prob_t` 를 0 으로 두면 20230831 이 0.13 ha 로 늘면서 심각
    비율이 59 % 로 떨어진다 — 물가 한 줄이 섞이기 때문이다. 0.5 가 그 선이다.

    ## 흰 스컴과 매트를 나누지 않는다

    옛 코드는 `find`(흰색)와 `find_mat`(진한 초록)을 따로 뒀다. 둘을 가르던 것은 색인데,
    새 기준은 색을 안 쓴다 — 둘 다 「NIR 이 튀어 NDWI 가 밀어낸 수면 집적」이라 **같은
    규칙 하나에 걸린다.** 나눌 이유가 없어졌다.

    ## 이것은 판정을 고치는 것이 아니다

    이 집합은 이미 모델 물 안이므로 **판정에 들어와 있고 90~100 % 가 이미 심각**이다.
    옛 후처리처럼 값을 심을 것이 없다(`overlay` 머리말). 쓸모는 **세어서 보여주는 것** —
    「그날 수면 집적이 몇 ha 였나」는 현장이 묻는 숫자다.
    """
    from scipy.ndimage import binary_opening, find_objects, label

    m = np.asarray(water_model, bool) & ~np.asarray(water_ndwi, bool)
    if valid is not None:
        m &= np.asarray(valid, bool)
    if lake is not None:
        m &= np.asarray(lake, bool)
    if prob is not None:
        m &= np.nan_to_num(np.asarray(prob, np.float32), nan=0.0) >= prob_t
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
