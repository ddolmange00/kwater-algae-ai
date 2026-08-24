# -*- coding: utf-8 -*-
"""프레임 읽기 — 전처리 산출(권장) 또는 raw DN.

    frames = Frames("20230914")
    arr = frames.read("IMG_0100_2.tif")     # (5, h, w) float32 · 표준 밴드순서
    g, water = frames.primary("IMG_0100_2.tif")

밴드 순서는 어디서나 [Blue, Green, Red, RedEdge, NIR] 로 통일한다 (규격 §2).

⚠ 좌표 규약 — 전처리는 밴드정합 뒤 **40px crop** 한다
    전처리 (880,1200) 의 (0,0) = 원본 (960,1280) 의 (40,40)
    카메라 모델은 원본 기준이므로 표본 추출 시 `crop` 을 빼준다.

⚠ 반사율은 여기서 계산하지 않는다 — `reflect.py` 가 유일한 구현이다
    옛날엔 이 파일이 `BandSensitivity × 1e-5` 라는 **근거 없는 식**을 따로 갖고 있었다.
    그 조합이 밴드 비율을 정하는데 물리적 근거가 없어 RGB 색과 NDCI 가 함께 밀렸다.
    두 소스(`frames`/`raw`)가 같은 물리식을 쓰도록 구현을 하나로 모았다.
"""
from __future__ import annotations

import os

import numpy as np

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INTERIM = os.path.join(PROJ, "data", "02_interim")

BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]
PRIMARY = "Green"
FRAME_CROP = 40


def nd(a, b):
    d = a + b
    return np.where(np.abs(d) > 1e-12, (a - b) / np.where(d == 0, 1, d), 0.0)


class Frames:
    def __init__(self, date: str, source: str = "auto"):
        self.date = date
        if source == "auto":
            # ★ 기본은 raw 다. `data/02_interim` 은 **보정 이전**에 만들어진 것이라
            #   밴드 비율이 물리적으로 틀렸다 (2026-08-11 실측, 20230914 물 화소 중앙):
            #       interim  Blue 0.457 · Green 1.090 · Red 0.115 · RedEdge 0.083
            #                → Green 이 반사율 상한 1 을 넘고 Blue 가 Red 의 4 배다.
            #                  K-water 원래식(로그회귀)이 0 µg/L 로 붕괴한다.
            #       raw      Blue 0.00055 · Green 0.00090 · Red 0.00049 · RedEdge 0.00047
            #                → Green 최대·NIR 최소로 물 스펙트럼답고, 원래식이 11.5 µg/L
            #                  (회남 실측 자릿수와 같은 급)
            #   interim 을 보정된 식으로 다시 만들기 전까지는 auto 가 그쪽을 고르면 안 된다.
            source = "raw"
        self.source = source
        self.crop = FRAME_CROP if source == "frames" else 0
        self._refl = None

    @property
    def reflect(self):
        """raw 반사율 산출기 — 장비를 판정해 보정계수를 고른다 (reflect.py)."""
        if self._refl is None:
            from .reflect import Reflectance
            self._refl = Reflectance(self.date)
        return self._refl

    # ── 공개 ──────────────────────────────────────────────────────────
    def read(self, shot_name: str):
        """(5, h, w) float32 · [B,G,R,RE,N]. 없으면 None."""
        st = shot_name.rsplit("_", 1)[0]
        if self.source == "frames":
            p = os.path.join(INTERIM, self.date, f"{st}_x.npy")
            return np.asarray(np.load(p), np.float32) if os.path.exists(p) else None
        return self.reflect.read(st)

    def primary(self, shot_name: str):
        """(주밴드, 물마스크) — 수면 평면 탐색용.

        ★ 물마스크가 핵심이다. 평면을 육지까지 포함해 맞추면 **육지 표고로 끌린다**
          (실측 20221021: NCC 가 130m 를 골랐는데 점군 z 중앙이 127.5m 였고
           물 화소로만 맞추니 99.5m — 물리 추정 수면 101.5m 와 일치).
        """
        a = self.read(shot_name)
        if a is None:
            return None, None
        g, n = a[BANDS.index("Green")], a[BANDS.index("NIR")]
        return a[BANDS.index(PRIMARY)], nd(g, n) > 0

    def water(self, arr):
        """NDWI(Green, NIR) > 0"""
        return nd(arr[BANDS.index("Green")], arr[BANDS.index("NIR")]) > 0

    def ndci(self, arr):
        """NDCI = (RedEdge − Red)/(RedEdge + Red) — 규칙 엔진의 판정값."""
        return nd(arr[BANDS.index("RedEdge")], arr[BANDS.index("Red")])

    def rgb(self, arr):
        return arr[[BANDS.index("Red"), BANDS.index("Green"), BANDS.index("Blue")]]

    # ── 상태 ─────────────────────────────────────────────────────────
    def describe(self):
        d = {"date": self.date, "source": self.source, "crop": self.crop}
        if self.source == "raw":
            d.update(self.reflect.describe())
        return d
