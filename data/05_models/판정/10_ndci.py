# -*- coding: utf-8 -*-
"""NDCI — 정규화 녹조지수."""
import numpy as np

LABEL = "NDCI"
UNIT = ""
SOURCE = "raw"          # 보정된 반사율 (밴드 비율이 맞아야 한다)
RAMP = "algae"
RANGE = None            # 그날 물 화소 분위수로 색범위를 잡는다
NOTE = "(RedEdge − Red) / (RedEdge + Red)"


def score(b):
    """b = (5, h, w) · [Blue, Green, Red, RedEdge, NIR] → (h, w)"""
    re_, r = b[3], b[2]
    d = re_ + r
    return np.where(np.abs(d) > 1e-12, (re_ - r) / np.where(d == 0, 1, d), 0.0)
