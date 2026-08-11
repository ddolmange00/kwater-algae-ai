# -*- coding: utf-8 -*-
"""Chl-a 기존식 — K-water 회남 지점 운영 알고리즘 (로그반사율 5 + 밴드비 8, 13항).

NDCI 와 **독립**이다. 밴드 5개를 전부 쓰므로 NDCI 가 못 보는 것을 볼 수 있고,
반대로 반사율 절대 눈금이 틀리면 통째로 흔들린다(로그 항이라 민감하다).

⚠ 보정 이전 반사율을 넣으면 0 µg/L 로 붕괴한다 (2026-08-11 실측)
    보정 이전  물 화소 중앙 Blue 0.457 · Green 1.090 → 지수부 −11.3 → 0.000 µg/L
    보정 후    Blue 0.00055 · Green 0.00090        → 지수부  +2.4 → 11.5 µg/L
  배율 문제가 아니다 — 로그항 계수합이 −0.45 라 전체 배율은 거의 영향이 없고,
  **밴드 간 비율**이 맞아야 산다.

원문 = map/판정/20_chla_kwater.py `chla_baseline`
"""
import numpy as np

LABEL = "Chl-a 기존식"
UNIT = "µg/L"
SOURCE = "raw"
RAMP = "chla"
RANGE = None
NOTE = "K-water 회남 13항 로그회귀 · NDCI 와 독립"

EPS = 1e-6


def _nd(a, b):
    d = a + b
    return np.where(np.abs(d) > EPS, (a - b) / np.where(d == 0, 1, d), 0.0)


def score(b):
    B, G, R, RE, N = (np.clip(b[i], EPS, None) for i in range(5))
    tot = B + R + G + N
    x = (102.948
         - 24.4753 * np.log(B) - 90.6903 * np.log(G) + 57.8104 * np.log(R)
         + 2.722 * np.log(RE) + 54.183 * np.log(N)
         + 49.9631 * _nd(N, R) + 4.8174 * _nd(N, RE)
         - 116.6939 * _nd(N, G) - 4.8862 * (N / G) - 76.5456 * _nd(N, B)
         - 139.2102 * B / tot - 299.3518 * R / tot + 28.6047 * G / tot)
    return np.clip(np.exp(np.clip(x, -30, 20)), 0, 200)
