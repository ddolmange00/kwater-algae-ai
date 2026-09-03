# -*- coding: utf-8 -*-
"""프레임 선별 — 쓸 수 있는 것만 남긴다. 규칙은 greenalgae/pose/sfm.py `render_plane` 과 같다.

⚠ 왜 map-tool 에는 이 단계가 없는가
    map-tool 의 프레임 게이트는 GPS 잔차 40 m 하나뿐이다(`pose.py GPS_SHOT_MAX`).
    기울기 게이트가 없는 이유는 ODM 이 선회 중 크게 기운 프레임을 **애초에 못 풀어서**
    자세가 오지 않기 때문이다. 우리 6dof SfM 은 그것까지 풀어 준다.
        20230831 실측 — GPS 잔차 최대 6.5 m 로 전부 통과하는데 기울기는 최대 65.5°

⚠ 안 거르면 무슨 일이 나는가
    v1 주석: "기울기가 크면 코너 광선이 거의 수평이 되어 평면과 아주 멀리서 만난다.
              거르지 않으면 풋프린트가 폭주해 격자가 29 x 49 km 로 잡힌다"
    실측 — 안 걸렀을 때 격자 4355x3148 · 발자국 대각 최대 2765 m · 지도 왼쪽이 부채꼴로 번짐
           걸렀을 때 격자 2843x2260 (v1 정사영상 2811x2236 과 일치)
"""
from __future__ import annotations

import numpy as np

from .maptool import footprint

TILT_MAX_DEG = 40.0        # DLS 실측 최대 ~28°
FAR_FACTOR = 3.0           # 나디르 기대 코너거리의 몇 배까지 봐 주나
AREA_LO, AREA_HI = 0.5, 2.0    # 발자국 면적 / 중앙값


def tilt_deg(shot):
    """광축이 연직에서 벗어난 각(도)."""
    return float(np.degrees(np.arccos(np.clip(-shot["R"][2, 2], -1, 1))))


def _quad(g):
    """`footprint()` 는 코너를 TL, TR, BL, BR 로 준다 — **순환 순서가 아니다**.

    그대로 신발끈 공식에 넣으면 나비넥타이 면적이 나와 멀쩡한 프레임이 무더기로 걸린다
    (실측: 259장 중 144장이 '면적이상'으로 탈락).
    """
    return g[[0, 1, 3, 2]]


def _area(g):
    return 0.5 * abs(np.dot(g[:, 0], np.roll(g[:, 1], -1))
                     - np.dot(g[:, 1], np.roll(g[:, 0], -1)))


def select(shots, cam, z):
    """(남긴 shots, 통계) — 통계는 로그·meta.json 용."""
    agl = np.array([s["C"][2] - z for s in shots.values()])
    # 나디르에서 코너까지의 기대 거리 = 정규화 코너 반경 × 고도
    rn = np.hypot((cam["width"] - 1) * 0.5, (cam["height"] - 1) * 0.5) \
        / (cam["focal"] * max(cam["width"], cam["height"]))
    r_expect = float(np.median(agl)) * rn

    drop = {"tilt": 0, "agl": 0, "far": 0, "area": 0}
    tilts, cand = [], {}
    for nm, s in shots.items():
        t = tilt_deg(s)
        tilts.append(t)
        if not (0 < t < TILT_MAX_DEG):
            drop["tilt"] += 1; continue
        if s["C"][2] - z <= 0:
            drop["agl"] += 1; continue
        g = footprint(s, cam, z)
        if g is None or len(g) != 4 or not np.all(np.isfinite(g)):
            drop["far"] += 1; continue
        if np.hypot(*(g - s["C"][:2]).T).max() > FAR_FACTOR * r_expect:
            drop["far"] += 1; continue
        cand[nm] = _quad(g)

    keep = {}
    if cand:
        # 고도가 거의 일정하므로 발자국 면적도 다 비슷해야 한다
        area = {nm: _area(g) for nm, g in cand.items()}
        med = float(np.median(list(area.values())))
        for nm in cand:
            if AREA_LO <= area[nm] / med <= AREA_HI:
                keep[nm] = shots[nm]
            else:
                drop["area"] += 1

    t = np.array(tilts) if tilts else np.zeros(1)
    stat = {"kept": len(keep), "total": len(shots), "dropped": drop,
            "tilt_median": round(float(np.median(t)), 1),
            "tilt_p90": round(float(np.percentile(t, 90)), 1),
            "tilt_max": round(float(t.max()), 1)}
    return keep, stat


def describe(stat):
    d = stat["dropped"]
    return (f"기울기 중앙 {stat['tilt_median']}° · p90 {stat['tilt_p90']}° "
            f"· 최대 {stat['tilt_max']}°\n"
            f"      {stat['kept']}/{stat['total']}장 사용 — 제외: "
            f"기울기≥{TILT_MAX_DEG:.0f}° {d['tilt']} · 코너>{FAR_FACTOR:.0f}×기대 {d['far']} "
            f"· 면적이상 {d['area']} · 고도 {d['agl']}")
