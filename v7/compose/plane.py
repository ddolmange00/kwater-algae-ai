# -*- coding: utf-8 -*-
"""② 수면 평면 — map-tool 의 물화소 NCC 평면 스윕을 그대로 쓴다.

메시를 안 만들고 **수평 평면 하나**로 놓는다. 호소라 실제로 맞고, 무특징 수면에서
메시가 틀어지는 ODM 의 실패 모드가 소멸한다 (`algae_ortho/ortho.py` 머리말).

높이는 프레임을 두 장씩 짝지어 **겹침의 정규화 상호상관이 최대인 z** 로 정한다.
물 화소로만 맞춰야 한다 — 육지가 섞이면 육지 표고로 끌린다.

⚠ 선별이 먼저다
    크게 기운 프레임이 NCC 짝에 섞이면 겹침 영역이 엉뚱하게 잡혀 평면이 끌린다.
    그래서 `run.py` 는 `select` → `plane` 순으로 부른다.
"""
from __future__ import annotations

import numpy as np

from ..algae_ortho import find_water_plane

COARSE_HALF = 12.0     # 첫 짐작 주변 ± (m)
COARSE_STEP = 2.0
FINE_HALF = 2.0
FINE_STEP = 0.5


def solve(frames, shots, cam, guess):
    """성기게 훑어 봉우리를 찾고 그 주변을 0.5 m 로 좁힌다 → z (m).

    잔차가 곧 번짐이 된다: 평면이 Δz 틀리면 시선각 tan θ 만큼 어긋난 채 평균되고,
    그게 그대로 흐려짐으로 나타난다 (map-tool `solve_plane` 주석).
    """
    # reader(name) → (주밴드, 물마스크)
    z1, _ = find_water_plane(frames.primary, shots, cam,
                             np.arange(guess - COARSE_HALF,
                                       guess + COARSE_HALF + 1e-9, COARSE_STEP))
    if z1 is None:
        return None
    z2, _ = find_water_plane(frames.primary, shots, cam,
                             np.arange(z1 - FINE_HALF, z1 + FINE_HALF + 1e-9, FINE_STEP))
    return float(z1 if z2 is None else z2)
