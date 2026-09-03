# -*- coding: utf-8 -*-
"""map-tool(`feature/map-tool` 브랜치 `map/algae_ortho/`)에서 **합성 부분만** 가져온 것.

가져온 것 — 겹침 처리가 여기 들어 있다
    ortho.py    투영 · 수면평면 · mosaic (가장자리 페더 × cos⁴ 가중 · 물 평균 · 육지 최선뷰)
    frames.py   프레임 읽기 · 물마스크 · NDCI
    reflect.py  raw DN → 복사휘도 → 반사율

안 가져온 것 — 우리는 자세를 이미 갖고 있다
    pose.py     ODM(Docker) 호출. 우리는 `sfm/<날짜>/poses.npz` 를 쓴다 (build.py)
    pipeline.py 촬영일 전체 실행기
    severity.py 심각구역 폴리곤 (pyproj 필요)

⚠ 원본은 ENU 로 작업하고 `enu_to_utm_affine`(pyproj)로 UTM 에 붙인다.
  우리 poses.npz 의 R·C 는 **이미 UTM 52N 절대좌표**라(greenalgae/pose/sfm.py:686)
  그 변환이 항등이고, 따라서 pyproj 없이 돈다. 자세한 것은 build.py.
"""
from .frames import Frames                                       # noqa: F401
from .ortho import (auto_plane_range, bounds_of, find_water_plane,  # noqa: F401
                    footprint, mosaic, project, solve_plane, weight)
