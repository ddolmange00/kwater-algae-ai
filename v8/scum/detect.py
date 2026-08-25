# -*- coding: utf-8 -*-
"""흰 스컴 찾기와 심기 — 지수가 아니라 **색과 위치**로.

왜 지수를 안 쓰는지는 `scum/__init__.py`. 여기는 그 규칙 한 벌이다. 계산은 순수하다 —
파일도 경로도 모르고 배열만 받는다 (부르는 쪽은 `apply.py` · `mask.py` · `formula.py`).

    find()      찾기 — 가시광 흰색 ∩ 호수 − 도로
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


def find(rgb, valid, lake=None, road=None, judged=None,
         white_t=0.60, erode=3, road_buffer=2, min_px=60):
    """RGB(H,W,3+) → 짙은 스컴 이진 마스크(H,W).

        ① 가시광 흰색      white ≥ white_t
        ② 호수영역 안      ∩ lake            (주면. 육지·둑을 배제한다)
        ③ 도로 빼기        − dilate(road)    (주면. 스컴과 같은 흰색이라 색으로 못 가른다)
        ④ 얇은 것 정리     재구성 열기        (가는 선·작은 밝은 잡티)
        ⑤ 이미 잡은 곳 빼기 − judged         (주면. 판정이 이미 그린 곳은 더할 게 없다)
        ⑥ 잡티 제거        min_px 미만 덩어리

    ④의 **재구성** 열기(침식 → 원본을 틀 삼아 되불림)를 쓰는 이유: 그냥 침식하면 스컴
    덩어리까지 깎여 면적이 줄어든다. 씨앗만 침식으로 고르고 원래 모양을 되살리면
    "얇은 것은 지우되 두꺼운 것은 온전히" 가 된다.
    """
    from scipy.ndimage import (binary_dilation, binary_erosion, binary_opening,
                               binary_propagation, find_objects, label)

    _, white = whiteness(rgb, valid)
    wm = valid & (white >= white_t)                       # ①
    if lake is not None:                                  # ②
        wm &= lake
    if road is not None:                                  # ③
        wm &= ~binary_dilation(road, iterations=road_buffer)
    wm = binary_propagation(binary_erosion(wm, iterations=erode), mask=wm)   # ④
    if judged is not None:                                # ⑤
        wm &= ~judged
    wm = binary_opening(wm, iterations=1)

    lab, n = label(wm)                                    # ⑥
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
