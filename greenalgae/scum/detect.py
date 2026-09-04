# -*- coding: utf-8 -*-
"""흰 스컴 찾기와 심기 — 지수가 아니라 **색과 위치**로.

왜 지수를 안 쓰는지는 `scum/__init__.py`. 여기는 그 규칙 한 벌이다. 계산은 순수하다 —
파일도 경로도 모르고 배열만 받는다 (부르는 쪽은 `apply.py` · `mask.py` · `formula.py`).

    find()      찾기 — 가시광 흰색 ∩ 호수
    overlay()   심기 — 판정이 비워 둔 흰 구멍만 채운다
"""
from __future__ import annotations

import numpy as np


def whiteness(rgb, valid, ref=None):
    """채널별 2~98% 스트레치 뒤 `min(R,G,B)`.

    **min** 인 것이 핵심이다 — 세 밴드가 **다** 밝아야 흰색이다. 합이나 평균으로 재면
    Green 만 튀는 초록 숲이 같이 걸린다. 스트레치를 촬영일마다 다시 잡는 것은 굽기가
    상대반사율이라 절대값을 믿을 수 없기 때문이다 (README 「알아 둘 것」).

    `ref` = 눈금을 정하는 기준 화소. **물을 주면 「물보다 얼마나 밝은가」가 된다.**
    기본값(valid = 비행 커버리지 전체)은 표본의 대부분이 육지라, 나대지·지붕이 눈금의
    위쪽을 정하고 수면 위 스컴은 그 아래로 눌린다 — 밝은 육지를 많이 물고 난 날일수록
    같은 스컴이 덜 잡힌다(검출이 촬영 경로에 종속된다). 실측(20230904): 기준을 물로
    바꾸면 흰색 후보가 25.78 → 33.07 ha, 20230831 은 8.12 → 10.45 ha.

    ⚠ 한계 — 이것도 **장면 상대** 눈금이다. 호수 대부분이 녹조인 날은 그 녹조가 눈금의
      기준이 되어 여전히 덜 잡힌다(20230904 실측: 검출 화소의 중앙값이 물 중앙값보다
      겨우 0.5 σ 위). 절대 기준은 실측 라벨이 붙은 뒤에라야 정할 수 있다.
    """
    base = valid if ref is None else (ref & valid)
    if int(base.sum()) < 5000:            # 기준이 너무 좁으면 눈금이 요동친다 — 원래대로
        base = valid
    S = np.zeros(rgb.shape[:2] + (3,), np.float32)
    los, his = [], []
    for c in range(3):
        ch = rgb[..., c].astype(np.float32)
        lo, hi = np.nanpercentile(ch[base], 2), np.nanpercentile(ch[base], 98)
        los.append(round(float(lo), 5)); his.append(round(float(hi), 5))
        S[..., c] = np.clip((ch - lo) / (hi - lo + 1e-6), 0, 1)
    return S, S.min(axis=2), {"lo": los, "hi": his, "basis": "water" if ref is not None else "all"}


def outlier_t(x, base, k, gap, hard=None):
    """`base` 안의 분포에서 **이상치 문턱**을 정한다 → (문턱, 근거 dict).

        문턱 = 중앙값 + k × 강건σ        (강건σ = 1.4826 × MAD)
        단, 중앙값 + `gap` 보다는 높게      (분포가 지나치게 좁은 날의 바닥)
        `hard` 를 주면 그보다도 높게        (절대 하한)

    ## 왜 고정 문턱을 버리는가

    흰기·ExG 는 **그 날 그 장면 안에서만 뜻이 있는 상대 눈금**이다(굽기가 상대반사율이라
    2~98 % 로 늘여 쓴다 — `whiteness` 머리말). 그 위에 고정 숫자를 놓으면, 같은 숫자가
    날마다 **다른 분위**에 떨어진다. 실측:

        20230831   흰기 0.60 = 물의 상위  9 %  →  9.93 ha   ← 실제로 흰 스컴이 있던 날
        20230904   흰기 0.60 = 물의 상위 27 %  → 31.66 ha   ← 물의 27.7 %. 스컴일 리 없다

    9/4 는 호수 전체가 고르게 밝았던 날이다. 그런 날 고정 문턱은 **평범한 물을 상위
    몇 %씩 잘라 스컴이라 부른다.** 그 31.66 ha 가 구역 1순위(97 % 스컴)를 만들었고,
    실제로 짙었던 붉은 띠는 2순위로 밀렸다.

    ## 대신 무엇을 재는가 — "이 물치고 유별나게 밝은가"

    스컴은 **주위 물보다 유별난 것**이지 어떤 절대값을 넘는 것이 아니다. 그래서 문턱을
    그 날 물 분포에서 뽑는다. 물이 고르면(σ 작음) 조금만 밝아도 유별나고, 물이 들쭉날쭉
    하면(σ 큼) 웬만큼 밝아선 유별나지 않다 — 후자가 바로 9/4 다.

        20230831  중앙 0.346 σ 0.147 → k=2 문턱 0.640 →  8.49 ha   (스컴 유지)
        20230904  중앙 0.457 σ 0.264 → k=2 문턱 0.986 →  0.10 ha   (허깨비 소멸)

    중앙값·MAD 를 쓰는 것은 스컴 자체가 표본에 섞여 있어서다 — 평균·표준편차면 스컴이
    자기 문턱을 끌어올려 자기를 지운다.
    """
    v = x[base]
    if v.size < 500:                     # 표본이 없으면 정할 수 없다 — 아무것도 안 잡는다
        return float("inf"), {"n": int(v.size), "med": None, "sigma": None, "basis": "empty"}
    med = float(np.median(v))
    sig = 1.4826 * float(np.median(np.abs(v - med)))
    t = max(med + k * sig, med + gap)
    if hard is not None:
        t = max(t, hard)
    return t, {"n": int(v.size), "med": round(med, 4), "sigma": round(sig, 4),
               "k": k, "gap": gap, "t": round(float(t), 4), "basis": "outlier"}


def white_threshold(rgb, valid, ref=None, k=None, gap=None):
    """그 날의 흰 스컴 문턱 → (문턱, 근거). 부르는 쪽이 기록에 남길 수 있게 갈라 뒀다."""
    from greenalgae import paths
    _, white, _ = whiteness(rgb, valid, ref=ref)
    base = (ref & valid) if ref is not None else valid
    return outlier_t(white, base,
                     paths.SCUM_K if k is None else float(k),
                     paths.SCUM_GAP if gap is None else float(gap))


def ndci_threshold(ndci, base, k=None, gap=None):
    """그 날의 스컴 NDCI 문턱 → (문턱, 근거). 흰 후보가 「물보다 유별나게 붉은가」의 자.

    `base` = 물(호수∩물마스크). 흰기와 같은 `outlier_t` 다 — 물이 고른 날은 조금만 튀어도
    유별나고, 호수가 온통 녹조인 날(20230904 σ 0.195)은 문턱이 같이 올라간다. 바닥
    `SCUM_NDCI_GAP` 은 물 중앙값보다 최소 이만큼은 붉어야 한다는 뜻이다.
    """
    from greenalgae import paths
    return outlier_t(np.nan_to_num(np.asarray(ndci, np.float32), nan=-9.0), base,
                     paths.SCUM_K if k is None else float(k),
                     paths.SCUM_NDCI_GAP if gap is None else float(gap))


def mat_threshold(rgb, valid, water, lake=None, k=None, gap=None):
    """그 날의 조류 매트(ExG) 문턱 → (문턱, 근거).

    기준 표본은 **물마스크가 뺀 호수 안**이다 — 매트·물가식생·얕은곳이 다 거기 모인다
    (`find_mat` ①). 그 안에서 유별나게 초록인 것이 매트다.
    """
    from greenalgae import paths
    S, _, _ = whiteness(rgb, valid)
    exg = 2 * S[..., 1] - S[..., 0] - S[..., 2]
    base = valid & ~water
    if lake is not None:
        base = base & lake
    return outlier_t(exg, base,
                     paths.SCUM_K if k is None else float(k),
                     paths.SCUM_MAT_GAP if gap is None else float(gap))


def find(rgb, valid, lake=None, judged=None, white_t=None, erode=3, min_px=60, ref=None,
         land=None, k=None, gap=None, ndci=None, ndci_t=None, count=None, min_count=None):
    """RGB(H,W,3+) → 짙은 스컴 이진 마스크(H,W).

        ⓪ 모델이 육지라 한 곳 빼기  − land   (주면 · 스컴 게이트)
        ① 가시광 흰색      white ≥ 문턱      (문턱 = 물 분포의 이상치 · `outlier_t`)
        ①' 분광 근거       ndci ≥ ndci_t     (주면 · 밝기만으로는 스컴이 아니다 — 아래)
        ①'' 프레임 수      count ≥ min_count (주면 · 한두 장만 겹친 가장자리는 못 믿는다)
        ② 호수영역 안      ∩ lake            (주면. 육지·둑·도로·다리를 배제한다)
        ③ 얇은 것 정리     재구성 열기        (가는 선·작은 밝은 잡티)
        ④ 이미 잡은 곳 빼기 − judged         (주면. 판정이 이미 그린 곳은 더할 게 없다)
        ⑤ 잡티 제거        min_px 미만 덩어리

    도로 마스크는 없다. 예전엔 「도로·다리가 스컴과 같은 흰색」이라 따로 그렸는데, 실측
    (회남)에서 도로 마스크 5.75 ha 중 호수 마스크 **안**에 남는 것이 0.05 ha, ③의 침식
    3px 까지 치면 0.009 ha 였다 — 호수 마스크가 이미 다 하고 있었다. 육지는 호수 마스크
    밖, 그 한 규칙이면 된다. 다리도 호수 마스크에서 지우면 된다 (수역이 두 조각 나도
    검출은 화소 단위라 상관없다).

    ①'·①'' 은 2026-09-03 원본 12일 재판정에서 나온 게이트다. **흰기 하나로는 스컴과
    「밝은 물」(태양 글린트·연무·탁수)을 못 가른다** — 둘 다 세 밴드가 다 밝다. 갈리는
    것은 분광이다: 스컴은 수면에 뜬 조류라 RedEdge 가 튀어 NDCI 가 물과 확연히 다르고,
    글린트는 모든 밴드에 같은 빛을 얹어 NDCI 가 물 그대로다. 실측(1 m 굽기·물 = 호수∩물마스크):

        20220831  흰색 후보 3.34 ha · 후보 NDCI 중앙 +0.318 vs 물 −0.017  → 스컴 (3.31 ha 유지)
        20230904  흰색 후보 0.26 ha · 후보 NDCI 중앙 +0.464 vs 물 +0.050  → 스컴 (0.19 ha 유지)
        20220819  흰색 후보 6.61 ha · 후보 NDCI 중앙 −0.097 vs 물 −0.101  → 밝은 물 (1.09 ha)
        20220916  흰색 후보 2.56 ha · 후보 NDCI 중앙 −0.094 vs 물 −0.085  → 밝은 물 (0.12 ha)
        20230831  흰색 후보 8.64 ha · 후보 NDCI 중앙 −0.048 vs 물 −0.027  → 밝은 물 (0.64 ha)

    NDCI 문턱도 흰기와 같은 방식으로 **그 날 물 분포의 이상치**에서 뽑는다(`ndci_threshold`).
    프레임 수 게이트는 굽기의 값 조정(clip)이 3장부터 작동하는 것과 같은 자다 — 1~2장만
    겹친 모자이크 가장자리는 한 장의 글린트·노출이 그대로 남는다(20220812: 후보 6.60 ha 중
    5.43 ha 가 count≤2 · 가장자리 단일 프레임의 밝은 물).

    ③의 **재구성** 열기(침식 → 원본을 틀 삼아 되불림)를 쓰는 이유: 그냥 침식하면 스컴
    덩어리까지 깎여 면적이 줄어든다. 씨앗만 침식으로 고르고 원래 모양을 되살리면
    "얇은 것은 지우되 두꺼운 것은 온전히" 가 된다.
    """
    from scipy.ndimage import (binary_erosion, binary_opening, binary_propagation,
                               find_objects, label)

    _, white, _ = whiteness(rgb, valid, ref=ref)
    if white_t is None:                                   # 안 주면 물 분포에서 뽑는다
        white_t = white_threshold(rgb, valid, ref, k, gap)[0]
    wm = valid & (white >= white_t)                       # ①
    if ndci is not None and ndci_t is not None:           # ①' 분광 근거 — 밝기만으론 안 된다
        wm &= np.nan_to_num(ndci, nan=-np.inf) >= ndci_t
    if count is not None:                                 # ①'' 프레임 수 — 가장자리 단일 프레임
        wm &= _count_ok(count, min_count)
    if land is not None:                                  # ⓪ 모델이 육지라 한 곳
        wm &= ~land
    if lake is not None:                                  # ②
        wm &= lake
    wm = binary_propagation(binary_erosion(wm, iterations=erode), mask=wm)   # ③
    if judged is not None:                                # ④
        wm &= ~judged
    wm = binary_opening(wm, iterations=1)

    lab, n = label(wm)                                    # ⑤
    keep = np.zeros(n + 1, bool)
    for i, sl in enumerate(find_objects(lab), 1):
        if sl is not None and (lab[sl] == i).sum() >= min_px:
            keep[i] = True
    return keep[lab]


def _count_ok(count, min_count=None):
    """굽기에 겹친 프레임 수가 충분한 곳. 기본 = `paths.SCUM_MIN_COUNT`(clip 의 min_keep 과 같다)."""
    from greenalgae import paths
    n = paths.SCUM_MIN_COUNT if min_count is None else int(min_count)
    return np.nan_to_num(count, nan=0) >= n


def find_mat(rgb, valid, water, lake=None, exg_t=None, min_px=200, land=None, k=None, gap=None,
             count=None, min_count=None):
    """RGB(H,W,3+) → **조류 매트**(진한 초록 수면집적) 이진 마스크(H,W).

    흰 스컴과 매트는 판정에서 **같은 이유로, 반대쪽으로** 빠진다. 둘 다 NIR 이 튀어
    물마스크(NDWI)가 '육지'로 밀어내는데, 흰 스컴은 가시광이 다 밝아 희고 매트는
    Green 만 밝아 **진한 초록**이다. 그래서 `find` 의 흰색 임계로는 매트가 안 걸린다 —
    희지 않기 때문이다. 규칙 한 벌을 따로 둔다.

        ① 물마스크가 뺀 곳   ∩ ¬water        ← 여기가 핵심. NIR 이 튄 수면 부유물이 모인다
        ② 호수영역 안        ∩ lake          (주면. 육지 배제)
        ③ 진한 초록          ExG ≥ 문턱       ← 물가식생·얕은곳을 여기서 가른다
                                             (문턱 = ①∩② 안 분포의 이상치 · `outlier_t`)
        ④ 잡티 제거          열기 + min_px 미만 덩어리

    ①이 왜 되는가: 물마스크가 뺀 곳은 '호수 안인데 물이 아니라고 한 곳' 이다. 매트·
    물가식생·얕은곳이 다 여기 있다. 셋을 가르는 것이 ③다 — 매트가 훨씬 진한 초록이다
    (20220812 실측: 매트 ExG 0.29 · 물가 0.12).

    `min_px` 가 `find`(60)보다 큰 것은 매트가 덩어리로 뜨기 때문이다. 작게 두면 물가
    풀 몇 포기가 같이 걸린다.

    ExG(excess green)는 `2G − R − B`. 스트레치는 `whiteness` 와 같은 자를 쓴다 —
    촬영일마다 다시 잡는 이유도 같다(굽기가 상대반사율이다). 그래서 ③의 문턱도 고정
    숫자가 아니라 **그 표본 안의 이상치**로 잡는다 (실측 20230904: 고정 0.22 는 2.59 ha,
    이상치 문턱은 0.75 ha — 고정값은 흐린 날 얕은곳을 매트로 부른다. `outlier_t` 머리말).
    """
    from scipy.ndimage import binary_opening, find_objects, label

    S, _, _ = whiteness(rgb, valid)
    exg = 2 * S[..., 1] - S[..., 0] - S[..., 2]           # ③ 초록 우세도
    cand = valid & ~water                                  # ①
    if count is not None:                                  # ①'' 프레임 수 (find 와 같은 이유)
        cand &= _count_ok(count, min_count)
    if land is not None:                                   # ⓪ 모델이 육지라 한 곳
        cand &= ~land
    if lake is not None:                                   # ②
        cand &= lake
    if exg_t is None:                                      # 안 주면 그 표본 안 이상치로
        exg_t = mat_threshold(rgb, valid, water, lake, k, gap)[0]
    cand &= exg >= exg_t
    cand = binary_opening(cand, iterations=1)              # ④

    lab, n = label(cand)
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
    # 심는 집합에도 최소 크기를 건다 — 후보(min_px 60 통과)의 대부분이 judged 면
    # 남는 1~2화소 조각이 심각으로 흩뿌려진다. 판정 덩어리 테두리의 혼합화소 잡음이라
    # 대응 대상이 아니다 (20 px = 1 m 격자에서 20 m²).
    if fill.any():
        from scipy.ndimage import find_objects, label
        lab, n = label(fill)
        keep = np.zeros(n + 1, bool)
        for i, sl in enumerate(find_objects(lab), 1):
            if sl is not None and (lab[sl] == i).sum() >= 20:
                keep[i] = True
        fill = keep[lab]
    aiv = np.where(fill, value, aiv)
    wat = np.where(fill, 1.0, wat)
    alp = np.where(fill, np.maximum(alp, 1.0), alp)
    return (aiv, std, cnt, wat, alp), fill
