# -*- coding: utf-8 -*-
"""프레임 소스 — **전처리를 갈아끼우는 자리**. 합성 단계는 이 계약만 본다.

계약 (map-tool `Frames` 와 같다)
    read(shot_name)     → (5, h, w) float32 · [Blue, Green, Red, RedEdge, NIR] · NaN = 결측
    primary(shot_name)  → (주밴드, 물마스크)      수면 평면 탐색용
    water(arr) / ndci(arr) / rgb(arr)
    .crop               프레임이 잘려 있으면 그 px (카메라 모델은 원본 기준)

어느 것을 쓸지는 이름으로 고른다. **새 전처리는 빌더 하나를 등록하면 끝난다.**

    @register("v2")
    def _v2(date, intr, **kw):
        ...  # Frames 계약을 만족하는 객체를 돌려준다
        return undistorted(obj, intr)

현재 등록된 것은 `maptool` 하나다 — 검증한 것만 둔다.

──────────────────────────────────────────────────────────────────────
v2 어댑터를 쓸 때 반드시 맞춰야 할 세 가지
──────────────────────────────────────────────────────────────────────
① **밴드 정합을 따로 넣어야 한다.**
   v2 `radiometry/reflectance.py` 는 방사보정만 한다 — 파일 머리말에 "밴드 정합은
   여기서 하지 않는다. 방사보정과 기하보정은 별개 단계다" 라고 적혀 있다.
   map-tool `reflect.py` 는 어파인 밴드정합을 같이 한다.
   NDCI 는 RedEdge 와 Red 의 **비율**이라 정합이 어긋나면 값이 통째로 틀어진다.
       브랜치 실측  잔차 40.9px → 0.42px · 2.6px 차이가 심각구역 위치의 60~75% 를 바꿈
       20230831     Blue (+8.2, −40.3)px · NIR (+25.7, −4.2)px — 작지 않다

② **격자는 raw 원본(1280×960)이어야 한다.**
   카메라 모델(자세를 푼 내부표정)이 원본 기준이다. 잘린 산출을 쓰면 `.crop` 에
   잘린 px 를 적어야 하고(map-tool `mosaic` 이 `u - frames.crop` 으로 뺀다),
   왜곡보정은 자르기 **전** 격자에서 해야 한다.

③ **왜곡보정은 `undistorted()` 로 감싸면 공통 처리된다.**
   자세가 왜곡보정 좌표계에서 풀렸으므로 프레임도 펴야 한다. 펼 때 주점을 영상
   정중앙으로 옮긴다 — map-tool `project()` 가 주점을 중앙으로 가정하기 때문이다.
       원래 주점 (634.8, 486.6) → 중앙 (639.5, 479.5)   7 px · 지상 약 2 m
"""
from __future__ import annotations

import numpy as np

from ..paths import RAW_ROOT

DEFAULT_SOURCE = "v1"
"""기본 반사율. **v1** 이다 — map-tool 계수는 2022 카메라(DA03-2002389-MS)가 미확정이라
그 해가 다른 눈금을 쓰게 되고, 임계값 −0.03 과 1차 학습모델이 안 통한다 (docs/REFLECT.md).
`maptool` 은 등록만 남겨 둔다 — 수면 평면 탐색은 여전히 이쪽 반사율로 푼다."""

BUILDERS = {}


def register(name):
    """프레임 소스 빌더 등록 — `(date, intr, **kw) -> Frames 계약`."""
    def deco(fn):
        BUILDERS[name] = fn
        return fn
    return deco


def sources():
    return tuple(BUILDERS)


def undistorted(frames, intr, tag):
    """읽은 프레임을 펴서 주는 껍데기. 소스가 무엇이든 이걸 통과시킨다."""
    import cv2

    K, dist, W, H = intr["K"], intr["dist"], intr["width"], intr["height"]
    centred = np.array([[K[0, 0], 0, (W - 1) * 0.5],
                        [0, K[1, 1], (H - 1) * 0.5],
                        [0, 0, 1.0]], np.float64)
    m1, m2 = cv2.initUndistortRectifyMap(K, dist, None, centred, (W, H), cv2.CV_32FC1)
    inner_read = frames.read

    def read(shot_name):
        a = inner_read(shot_name)
        if a is None:
            return None
        if a.shape[-2:] != (H, W):
            raise SystemExit(
                f"프레임 격자가 카메라 모델과 다르다: {a.shape[-2:]} != {(H, W)} "
                f"— source.py 머리말 ② 참고")
        out = np.empty_like(a)
        for i in range(a.shape[0]):
            out[i] = cv2.remap(a[i], m1, m2, cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_CONSTANT,
                               borderValue=float("nan"))
        return out

    inner_describe = frames.describe
    frames.read = read
    frames.describe = lambda: dict(inner_describe(), frames_source=tag)
    return frames


@register("maptool")
def _maptool(date, intr, raw_root=RAW_ROOT):
    """map-tool `reflect.py` — raw DN → 복사휘도 → 반사율 (밴드 정합 포함)."""
    from .maptool.frames import Frames
    from .maptool.reflect import Reflectance

    f = Frames(date, source="raw")
    f._refl = Reflectance(date, raw_dir=raw_root)   # 기본 `data/01_raw` 대신 우리 것
    return undistorted(f, intr, "maptool")


def open_frames(date, intr, source=DEFAULT_SOURCE, **kw):
    b = BUILDERS.get(source)
    if b is None:
        # "v1" 빌더는 reflect/adapter.py 가 임포트될 때 등록된다. 부르는 쪽이 그것을
        # 잊어도 여기서 한 번 얹어 준다 — 임포트 순서로 굽기가 갈리지 않게.
        import importlib
        try:
            importlib.import_module("greenalgae.reflect.adapter")
        except Exception:
            pass
        b = BUILDERS.get(source)
    if b is None:
        raise SystemExit(f"모르는 프레임 소스: {source} (등록됨: {', '.join(sources())})")
    return b(date, intr, **kw)
