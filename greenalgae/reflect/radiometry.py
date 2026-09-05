# -*- coding: utf-8 -*-
"""레거시 v1 방사 메타데이터의 단위 정규화.

일반 RedEdge-M XMP는 BandSensitivity를 실수, SpectralIrradiance를 보통 단위로
저장하지만 일부 RedEdge v2.0.5 촬영본은 각각 Q32, centi-unit으로 저장한다.
두 v1 소비자(`learn/make_algae_labels.py`, `reflect/v1.py`)가 반드시 같은 복원을 쓴다.
"""
from __future__ import annotations


SENSITIVITY_Q32 = float(1 << 32)


def normalize_legacy_radiometry(E, sensitivity):
    """``(irradiance, sensitivity)``를 v1 일반 단위로 반환한다."""
    if E is None or sensitivity is None:
        return E, sensitivity
    E, sensitivity = float(E), float(sensitivity)
    if abs(sensitivity) > 1e6:
        return E * 100.0, sensitivity / SENSITIVITY_Q32
    return E, sensitivity

