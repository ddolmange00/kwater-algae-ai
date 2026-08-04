# -*- coding: utf-8 -*-
"""DN → 복사휘도 L (W/m²/sr/nm). MicaSense 표준식.

    V = 1 / poly(r)                          비네팅 (렌즈 주변부 감광)
    R = 1 / (1 + a2·y/te − a3·y)             행 구배 (롤링셔터 — 줄마다 실효노출이 다름)
    L = max(V·R·(DN − BL), 0) / 65536 / (gain·te) · a1

v1 대비 달라지는 것:
    · a1 사용            v1 은 BandSensitivity(Pix4D 상대 가중치)를 대신 씀
    · 비네팅 보정 추가    없으면 화면 가장자리가 체계적으로 어둡게 나온다
    · 행 구배 보정 추가
    · /65536 · gain      계수가 정규화 DN(0~1) 기준이라 비트깊이로 나눠야 한다

`/65536` 은 임의 상수가 아니다. a1 이 "입력이 0~1 로 정규화됐을 때" 기준으로 교정돼
있어서 16bit DN 을 그 스케일로 되돌리는 항이다. (v1 의 GLOBAL_SCALE=1e-5 는 값을
0~1 근처로 끌어오려고 손으로 맞춘 수라 물리적 근거가 없다.)
"""
import numpy as np


def vignette_map(meta):
    """비네팅 보정맵 V — 곱해서 쓴다. 중심에서 멀수록 1보다 커진다.

    다항식은 XMP 에 낮은 차수부터 저장돼 있고 상수항 1 이 생략돼 있다.
    → 뒤집고 1.0 을 붙여 np.polyval 규약(높은 차수부터)에 맞춘다.
    """
    h, w = meta["shape"]
    xc, yc = meta["vcent"]
    poly = list(meta["vpoly"])[::-1] + [1.0]
    x, y = np.meshgrid(np.arange(w, dtype=np.float64),
                       np.arange(h, dtype=np.float64))
    r = np.hypot(x - xc, y - yc)
    return 1.0 / np.polyval(poly, r)


def row_gradient(meta):
    """행 구배 보정 R — 행 인덱스에만 의존하므로 (h,1) 로 브로드캐스트."""
    _, a2, a3 = meta["a"]
    h = meta["shape"][0]
    y = np.arange(h, dtype=np.float64).reshape(-1, 1)
    return 1.0 / (1.0 + a2 * y / meta["te"] - a3 * y)


def radiance(meta, dn=None):
    """복사휘도 (W/m²/sr/nm). meta 에 'dn' 이 있으면 그걸 쓰고, 없으면 인자로 받는다."""
    if dn is None:
        dn = meta.get("dn")
    if dn is None:
        raise ValueError("DN 이 없다 — read_band() 를 쓰거나 dn 을 넘길 것")
    if not meta.usable:
        raise ValueError(f"방사보정 계수 부족: {meta.missing} ({meta.get('path')})")

    a1 = meta["a"][0]
    L = vignette_map(meta) * row_gradient(meta) * (np.asarray(dn, np.float64) - meta["bl"])
    np.maximum(L, 0, out=L)                       # 흑색레벨 아래는 물리적으로 0
    return L / 65536.0 / (meta["gain"] * meta["te"]) * a1
