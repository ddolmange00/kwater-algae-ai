# -*- coding: utf-8 -*-
"""① 자세 — `sfm/<날짜>/poses.npz` 를 map-tool 이 기대하는 모양으로.

map-tool 은 이 자리에서 ODM(Docker)을 돌린다(`map/algae_ortho/pose.py`).
우리는 v1 의 6dof SfM 이 이미 푼 것을 읽으므로 Docker 가 필요 없다.

두 가지 규약을 여기서 맞춘다 — 나머지 단계는 이걸 전제로 돈다.

좌표 — 왜 pyproj 가 필요 없나
    map-tool 은 ENU 로 합성한 뒤 `enu_to_utm_affine`(pyproj)로 UTM 에 붙인다.
    우리 R·C 는 **이미 UTM 52N 절대좌표**라(`greenalgae/pose/sfm.py:686`
    `np.savez(pp, R=R, C=C + ctr, ...)   # UTM 절대로 복귀`) 그 아핀이 항등이다.

        C[:,0] = UTM E      C[:,1] = UTM N      C[:,2] = 타원체고 − WATER_H(100 m)

    수면은 그래서 z ≈ 0 근처다. 정확한 값은 `plane.py` 가 찾는다.

카메라 — 왜 k1=k2=0 인가
    자세는 v1 이 **왜곡보정 좌표계**에서 풀었다(mosaic.py: "특징점도 리샘플도 전부
    왜곡보정 좌표계에서 한다"). map-tool 의 `project()` 는 k1·k2 만 있는 모형이라
    XMP 의 k3·접선왜곡을 못 담는다. 그래서 여기서는 왜곡을 0 으로 두고,
    프레임 쪽(`source.py`)에서 미리 펴서 넣는다.
"""
from __future__ import annotations

import os

import numpy as np

from .. import capture
from ..paths import RAW_ROOT, SFM_DIR


def load(date, raw_root=RAW_ROOT, sfm_dir=SFM_DIR):
    """(shots, cam, X, intrinsics) — shots 이름은 map-tool 규약 `IMG_0130_2.tif`.

    이름에 밴드 접미사와 확장자가 붙어야 한다 — `Frames.read` 가
    `shot_name.rsplit("_", 1)[0]` 로 스템을 떼기 때문이다.
    """
    meta = capture.list_flight_frames(raw_root, date)
    if not meta:
        raise SystemExit(f"비행 프레임을 못 찾았다: {raw_root}/{date}")
    K, dist = capture.camera_model(meta[0])
    W, H = meta[0]["W"], meta[0]["H"]

    p = os.path.join(sfm_dir, date, "poses.npz")
    if not os.path.exists(p):
        raise SystemExit(f"자세가 없다: {p}  (greenalgae/pose/sfm.py 로 먼저 풀 것)")
    z = np.load(p)
    idx, R, C, X = list(z["idx"]), z["R"], z["C"], z["X"]

    shots = {f'{meta[i]["name"]}_2.tif': {"R": R[k], "C": C[k]}
             for k, i in enumerate(idx)}
    cam = {"focal": float(K[0, 0]) / max(W, H),   # OpenSfM 규약 — 긴 변으로 정규화
           "k1": 0.0, "k2": 0.0, "width": W, "height": H}
    intr = {"K": K, "dist": dist, "width": W, "height": H, "n_flight": len(meta)}
    return shots, cam, X, intr


def water_plane_guess(X):
    """수면 평면의 첫 짐작 — 재구성 점 고도의 p5.

    수면 아래에는 특징점이 있을 수 없으므로 점 고도의 하위 분위수가 수면 근처다
    (greenalgae/pose/sfm.py 와 같은 규칙). `plane.py` 가 이 주변을 정밀 탐색한다.
    """
    return float(np.percentile(X[:, 2], 5))
