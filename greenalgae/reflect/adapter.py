# -*- coding: utf-8 -*-
"""① 반사율 어댑터 — 합성 파이프라인에 v1 반사율을 물린다.

`compose/source.py` 가 빌더 레지스트리라, 여기서 한 줄 등록하면 끝이다 (`@register("v1")`).

    python greenalgae/build.py 20230831 --frames v1 --out greenalgae/out
    python greenalgae/build.py 20230831                      # 같은 일을 하는 짧은 이름

읽는 규약은 map-tool `Frames` 그대로다 — 물마스크(NDWI>0) · NDCI · RGB 정의를 벤더 쪽과
공유하므로, 두 반사율의 차이는 **오직 반사율**에서 온다. 비교의 전제가 그것이다.

    crop = 0     자르지 않는다. 격자가 raw 원본(1280×960)이라 카메라 모델과 정확히 맞다.
                 v1 은 40px 사각형을 잘랐다 — 자세한 경위는 reflect.py 머리말.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from greenalgae.compose.maptool.frames import Frames
from greenalgae.compose.source import register, undistorted
from greenalgae.paths import RAW_ROOT

from .v1 import Reflectance

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")


class V1Frames(Frames):
    """map-tool `Frames` 에서 **반사율만** 갈아끼운 것.

    물/판정/RGB 정의는 상속으로 그대로 쓴다. 여기서 다시 정의하면 벤더 쪽과 달라지고,
    그러면 두 결과의 차이가 반사율 때문인지 판정식 때문인지 못 가린다.
    """

    def __init__(self, date, raw_root=RAW_ROOT, verbose=False):
        super().__init__(date, source="raw")
        self.crop = 0                      # 자르지 않는다 (v1 은 40px)
        self._refl = Reflectance(date, raw_dir=raw_root, cache_dir=CACHE, verbose=verbose)
        self._geo = None                   # 수면 평면 탐색 전용 (아래 primary 참고)
        self._raw_root = raw_root

    # ── 수면 평면만 보정된 밴드로 찾는다 ──────────────────────────────
    def primary(self, shot_name):
        """(주밴드, 물마스크) — **map-tool 보정 반사율**로 준다. 판정값은 v1 그대로다.

        평면 높이는 **기하** 문제라 어느 눈금에서 풀든 결과가 같아야 한다. 그런데 v1
        반사율로 풀면 안 풀린다 — 20230831 NCC 곡선 실측:

            map-tool   z=-22.0 에서 뚜렷한 봉우리      NCC 0.871
            v1         z=-16~-8 이 0.8064~0.8071      사실상 평지 → 아무 z 나 고른다
            v1+고역통과 더 평평 (0.60)                 기울기를 지워도 안 살아난다

        v1 은 비네팅을 생략해 프레임마다 자기 중심의 부드러운 밝기 무늬를 갖는다. 그
        무늬가 z 와 무관하게 상관을 끌어올려 봉우리를 덮는다. 평면이 13.5m 틀리면
        시선각만큼 어긋난 채 평균되어 그대로 번짐이 된다.

        그래서 **평면 탐색에만** 보정된 밴드를 쓴다. 라벨·임계값·학습모델이 걸린
        판정값(`read`)은 v1 그대로이므로 -0.03 은 그대로 유효하다.
        """
        if self._geo is None:
            from greenalgae.compose.maptool.reflect import Reflectance as MapToolReflectance
            self._geo = MapToolReflectance(self.date, raw_dir=self._raw_root)
        a = self._geo.read(shot_name.rsplit("_", 1)[0])
        if a is None:
            return super().primary(shot_name)      # 보정본을 못 읽으면 v1 로 되돌린다
        from greenalgae.compose.maptool.frames import BANDS, PRIMARY, nd
        g, n = a[BANDS.index("Green")], a[BANDS.index("NIR")]
        return a[BANDS.index(PRIMARY)], nd(g, n) > 0


@register("v1")
def _v1(date, intr, raw_root=RAW_ROOT, **kw):
    """v1 방사보정 + v1 밴드정합 + 화소별 NaN 테두리."""
    return undistorted(V1Frames(date, raw_root=raw_root), intr, "v1")
