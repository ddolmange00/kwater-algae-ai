# -*- coding: utf-8 -*-
"""절대 반사율 — raw DN → ρ.

    meta.py         XMP/EXIF 파싱 (RadiometricCalibration · Vignetting* · DLS · GPS)
    radiance.py     micasense 표준 복사휘도  L = V·R·(DN−BL)/65536/(gain·te)·a1
    panel.py        반사판 교정면 검출 → C_band
    reflectance.py  ρ = π·L / HorizontalIrradiance · C_band

v1(v1/tools/make_algae_labels.to_reflectance)과의 차이는 v2/README.md ①② 참고.

사용 예:

    import sys; sys.path.insert(0, "v2")
    from radiometry import find_captures, load_c_band, reflectance_stack, ndci

    C = load_c_band("20220812")                 # 없으면 panel.py 를 먼저 돌린다
    caps = find_captures("data/.../20220812")
    stack, valid = reflectance_stack(caps["IMG_0100"], C)   # (5,H,W) float32
    idx = ndci(stack)

계수 만들기 (촬영일마다 한 번):

    python v2/radiometry/panel.py data/raw_kwater/daecheong_hoenam_2022/20220812
"""
import os as _os
import sys as _sys

# v2/ 를 import 경로에 넣어 `python v2/radiometry/panel.py` 와 `import radiometry` 가
# 둘 다 동작하게 한다 (v1 스크립트들이 쓰는 것과 같은 관례).
_V2 = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _V2 not in _sys.path:
    _sys.path.insert(0, _V2)

from radiometry.meta import (BANDS, Meta, find_captures, read_band,   # noqa: E402
                             read_meta, resolve_band, scan)
from radiometry.radiance import radiance, row_gradient, vignette_map  # noqa: E402
from radiometry.panel import (DEFAULT_PANEL_REFLECTANCE,              # noqa: E402
                              find_panel_capture, find_panel_square,
                              load_c_band, nearest_c_band, panel_factors,
                              save_c_band)
from radiometry.reflectance import (band_index, ndci, ndwi,           # noqa: E402
                                    norm_diff, reflectance, reflectance_stack)

__all__ = [
    "BANDS", "Meta", "find_captures", "read_band", "read_meta", "resolve_band", "scan",
    "radiance", "row_gradient", "vignette_map",
    "DEFAULT_PANEL_REFLECTANCE", "find_panel_capture", "find_panel_square",
    "load_c_band", "nearest_c_band", "panel_factors", "save_c_band",
    "band_index", "ndci", "ndwi", "norm_diff", "reflectance", "reflectance_stack",
]
