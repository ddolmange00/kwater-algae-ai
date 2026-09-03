# -*- coding: utf-8 -*-
"""③ 판정 — 무엇으로 녹조라고 할 것인가. 한 번 읽고 **여러 식을 같이** 낸다.

    ndci   (RedEdge − Red)/(RedEdge + Red)        분광지수 · 무차원
    chla   K-water 회남 13항 로그회귀             기존 운영식 · µg/L

`ortho.mosaic()` 은 engine 이 (k, h, w) 를 돌려주면 k 장을 같이 쌓는다
(`ortho.py:257` "판정은 여러 개를 한 번에"). 비교하려고 합성을 두 번 돌리면
프레임을 두 번 읽어 시간이 두 배가 된다 — 읽기가 비용의 대부분이다.

## 왜 이 두 식인가

같은 화소를 **독립인 두 방법**이 판정해야 비교에 뜻이 있다.

    ndci   RedEdge/Red 두 밴드의 **비율**. 반사율 절대 눈금이 틀려도 산다.
    chla   5밴드 전부를 **로그**로 쓴다. 밴드 간 비율이 맞아야 살고, 절대 눈금에 민감하다.

그래서 둘이 같은 곳을 가리키면 그 구역은 방법에 안 흔들리는 것이고, 갈라지면
어느 쪽이 물가·태양반사에 걸린 것인지 현장에서 가릴 거리가 생긴다.

## AI 가 붙을 자리

1차 학습 모델은 `map/algae_ortho/pipeline.py:make_compare_engine` 이 세 번째·네 번째
판정으로 같이 냈다. 여기도 같은 자리에 붙이면 된다 — `SCORES` 에 한 줄이다.
다만 참조 구현이 실측으로 확정한 제약이 있다:

    규칙식은 raw 보정 반사율을 써야 한다 (보정 이전을 넣으면 K-water 식이 0 µg/L 로 붕괴)
    1차 모델은 보정 이전 프레임을 써야 한다 (raw 를 넣으면 표준화 후 양성이 0% 가 된다)

즉 **판정마다 입력 소스가 다를 수 있다.** engine 이 프레임 이름을 같이 받는 이유다
(`ortho.py:309`). 재학습이 끝나 map-tool 반사율로 학습한 모델이 나오면 그 제약은 사라진다.

원문 = `map/판정/20_chla_kwater.py` · `map/algae_ortho/pipeline.py:chla_base`
"""
from __future__ import annotations

import numpy as np

from .maptool.frames import nd

EPS = 1e-6


def ndci(arr):
    """(RedEdge − Red)/(RedEdge + Red). `Frames.ndci` 와 같은 식이다."""
    return nd(arr[3], arr[2])


def chla_kwater(arr):
    """Chl-a 기존식 — K-water 회남 지점 운영 알고리즘 (로그반사율 5 + 밴드비 8, 13항).

    ⚠ 보정 이전 반사율을 넣으면 0 µg/L 로 붕괴한다 (참조 구현 2026-08-11 실측)
        보정 이전  물 화소 중앙 Blue 0.457 · Green 1.090 → 지수부 −11.3 → 0.000 µg/L
        보정 후    Blue 0.00055 · Green 0.00090        → 지수부  +2.4 → 11.5 µg/L
      배율 문제가 아니다 — 로그항 계수합이 −0.45 라 전체 배율은 거의 영향이 없고,
      **밴드 간 비율**이 맞아야 산다. map-tool 은 raw 보정 반사율을 쓰므로 조건을 만족한다.
    """
    B, G, R, RE, N = (np.clip(arr[i], EPS, None) for i in range(5))
    tot = B + R + G + N
    x = (102.948
         - 24.4753 * np.log(B) - 90.6903 * np.log(G) + 57.8104 * np.log(R)
         + 2.722 * np.log(RE) + 54.183 * np.log(N)
         + 49.9631 * nd(N, R) + 4.8174 * nd(N, RE)
         - 116.6939 * nd(N, G) - 4.8862 * (N / G) - 76.5456 * nd(N, B)
         - 139.2102 * B / tot - 299.3518 * R / tot + 28.6047 * G / tot)
    return np.clip(np.exp(np.clip(x, -30, 20)), 0, 200)


# 순서가 곧 저장 순서다. **0번이 주 판정** — 정제(clip)의 기준이고 경보가 보는 값이다.
SCORES = (
    {"id": "ndci", "fn": ndci, "file": "score.tif", "band": "ndci",
     "label": "NDCI", "unit": "", "note": "(RedEdge−Red)/(RedEdge+Red) · 무차원"},
    {"id": "chla", "fn": chla_kwater, "file": "chla.tif", "band": "chla",
     "label": "Chl-a 기존식", "unit": "µg/L",
     "note": "K-water 회남 13항 로그회귀 · NDCI 와 독립"},
)


class Engine:
    """`ortho.mosaic(engine=…)` 규약 — `engine(arr, name) → (k, h, w)`, `n_out`."""

    def __init__(self, scores=SCORES):
        self.scores = tuple(scores)
        self.n_out = len(self.scores)
        self.out_names = [x["id"] for x in self.scores]      # ortho.mosaic 이 읽는다

    def __call__(self, arr, name=None):
        return np.stack([np.asarray(s["fn"](arr), np.float32) for s in self.scores]), None

    def describe(self):
        return " · ".join("%d:%s" % (i, s["id"]) for i, s in enumerate(self.scores))
