# -*- coding: utf-8 -*-
"""겹치는 관측을 어떻게 합칠 것인가 — 값 조정 규칙.

map-tool `ortho.mosaic()` 은 **그대로 둔다.** 그 결과를 1차로 받고, 필요하면 한 번 더
훑어 이상치를 뺀 값으로 판정값만 다시 낸다. 기하(투영·발자국·가중치)는 손대지 않는다.

    maptool   1차 그대로 — 물 = w 가중평균 · 육지 = w 최대 최선뷰
    clip      물 화소에 한해 **한쪽으로 튄 관측을 빼고 다시 평균** (기본 권장)

왜 조정이 필요한가 (20230831 실측)
    관측 산포(`score_std`)가 중앙의 2배를 넘는 물 화소가 **8.8%** 인데,
    그 화소들의 NDCI 중앙이 **+0.1917** 로 전체(+0.1260)보다 0.066 높다.
    NDCI 의 p10~p90 폭이 0.1258 이니 **폭의 절반만큼 위로 밀린 것**이다.
    엇갈림이 대칭 잡음이라면 이런 한쪽 쏠림이 나오지 않는다 — 태양반사(glint)처럼
    일부 프레임에서만 값이 튀어 오르는 신호다. 가중평균은 그걸 못 거른다.
    (v1 이 화소별 **중앙값**을 고른 이유도 같다: "소수 프레임에만 나타나는 태양반사가
     중앙값에서 통계적으로 지워진다". 다만 중앙값은 겹침의 1/√n 이득을 버린다.)

`clip` 이 하는 일 — 둘을 다 가져간다
    1차에서 나온 화소별 가중평균 μ 와 관측 산포 σ 를 기준으로, 2차에서 각 관측 x 를
        x > μ + HI·σ   또는   x < μ − LO·σ    이면 버리고
    남은 것만 가중평균한다. **위쪽 문턱을 아래쪽보다 좁게** 둔다 — 오염이 한쪽이기 때문이다.
    남은 관측이 MIN_KEEP 장 미만이면 1차 값을 그대로 쓴다(과하게 깎지 않는다).

⚠ 육지는 건드리지 않는다
    육지는 1차에서 이미 **최선 뷰 하나**라 평균이 아니다. 평면 가정이 깨져 평균하면
    이중상이 생기므로 그 규칙을 유지한다.

⚠ 이것으로 다 해결되지 않는다 — 남은 것의 주범은 **물가 혼합 화소**다 (20230831 실측)
    `clip` 효과   관측 4.4% 제외 · 물 화소 63.2% 값 변동
                  엇갈림 큰↔작은 화소 격차  +0.0750 → +0.0626  (**−17%**)
                  상위 10% 심각구역 IoU 0.873 (구역이 12.7% 옮겨진다)

    17% 밖에 못 줄이는 이유는 오염이 **소수 프레임의 이상치가 아니기** 때문이다.
    물가로부터의 거리로 갈라 보면 NDCI 가 단조로 떨어진다 —

        0~2 m   +0.2253   (엇갈림 큰 화소 43.1%)
        5~10 m  +0.1628   (14.3%)
        50 m~   +0.1142   ( 5.4%)

    물가 화소는 물과 육지가 섞여 육지 식생의 RedEdge 가 들어오므로 **모든 관측이 함께**
    높다. 어느 관측을 버려도 안 내려간다. 브랜치 실측도 같은 결론이다
    ("물가 오탐은 정합 잔차 때문이 아니다 — 원인은 혼합 화소 자체").

    그래서 물가는 **합성에서 깎지 않고 판정을 볼 때 조절한다** — map-tool 이 `read_layer`
    의 `shore_m` 을 화면 쪽 손잡이로 둔 이유다. 녹조는 실제로도 연안에 몰리므로
    침식은 진짜 신호도 함께 깎는다. 합성에 박아 넣으면 되돌릴 수 없다.
"""
from __future__ import annotations

import time

import numpy as np

from ..algae_ortho import mosaic
from ..algae_ortho.ortho import bilinear, footprint, project, weight

RULES = ("maptool", "clip")
DEFAULT_RULE = "clip"

HI_SIGMA = 1.5      # 위쪽(밝은 쪽) 문턱 — glint 가 미는 방향이라 좁게
LO_SIGMA = 2.5      # 아래쪽 문턱
MIN_KEEP = 3        # 이보다 적게 남으면 1차 값을 그대로 둔다


def combine(frames, shots, cam, z, res, rule=DEFAULT_RULE, engine=None, log=print):
    """1차 합성(map-tool) + 필요하면 정제 패스. `mosaic()` 과 같은 dict 를 돌려준다.

    `engine` 을 주면 판정을 **여러 개 한 번에** 낸다 (`compose/engine.py`).
    정제는 판정마다 자기 μ·σ 로 따로 한다 — 식이 다르면 이상치의 크기도 다르기 때문이다.
    """
    t = time.time()
    mo = mosaic(frames, shots, cam, z, res, layers=("score", "rgb"), engine=engine)
    log(f"      1차 {mo['bounds'][2]}x{mo['bounds'][3]} · 기여 {mo['used']}장 "
        f"· {time.time()-t:.0f}s")
    if rule == "maptool":
        mo["blend"] = "maptool"
        return mo

    t = time.time()
    stat = _clip_pass(frames, shots, cam, z, res, mo, engine)
    log(f"      정제 {stat['rejected_frac']*100:.1f}% 관측 제외 "
        f"· 값이 바뀐 물 화소 {stat['changed_frac']*100:.1f}% "
        f"· {time.time()-t:.0f}s")
    mo["blend"] = "clip"
    mo["clip"] = stat
    return mo


def _clip_pass(frames, shots, cam, z, res, mo, engine=None):
    """물 화소에서 튄 관측을 빼고 다시 가중평균한다. 판정이 여럿이면 각각 따로."""
    e0, n1, W, H = mo["bounds"]
    mu = np.asarray(mo["score"], np.float32)
    sd = np.asarray(mo["score_std"], np.float32)
    if mu.ndim == 2:
        mu, sd = mu[None], sd[None]
    K = mu.shape[0]
    water = mo["water"]

    ge = e0 + (np.arange(W) + .5) * res
    gn = n1 - (np.arange(H) + .5) * res
    S = np.zeros((K, H, W), np.float32)
    WT = np.zeros((K, H, W), np.float32)
    NOBS = np.zeros((H, W), np.float32)
    NKEEP = np.zeros((K, H, W), np.float32)

    for name in sorted(shots):
        arr = frames.read(name)
        if arr is None:
            continue
        s = shots[name]
        cs = footprint(s, cam, z)
        if cs is None:
            continue
        i0 = max(int((n1 - cs[:, 1].max()) / res) - 2, 0)
        i1 = min(int((n1 - cs[:, 1].min()) / res) + 2, H)
        j0 = max(int((cs[:, 0].min() - e0) / res) - 2, 0)
        j1 = min(int((cs[:, 0].max() - e0) / res) + 2, W)
        if i1 - i0 < 2 or j1 - j0 < 2:
            continue

        EE, NN = np.meshgrid(ge[j0:j1], gn[i0:i1])
        u, v, okp, cosang = project(EE, NN, z, s["R"], s["C"], cam)
        uc, vc = u - frames.crop, v - frames.crop
        w = weight(uc, vc, arr.shape[2], arr.shape[1], cosang)

        # 1차 합성과 **같은 유효 화소**를 쓴다 (ortho.mosaic 이 판정끼리 공유한다)
        raw = engine(arr, name)[0] if engine else frames.ndci(arr)
        raw = np.asarray(raw, np.float32)
        if raw.ndim == 2:
            raw = raw[None]
        vals = np.empty((K,) + EE.shape, np.float32)
        ok = okp & (w > 0)
        for k in range(K):
            vk, okk = bilinear(raw[k], uc, vc)
            vals[k] = vk
            ok = ok & okk & np.isfinite(vk)

        sl = (slice(i0, i1), slice(j0, j1))
        NOBS[sl] += ok
        wat = water[sl]
        for k in range(K):
            m, sg = mu[k][sl], sd[k][sl]
            # 산포가 0 이면(관측 1장) 문턱을 못 세우므로 통과시킨다
            lo = np.where(sg > 0, m - LO_SIGMA * sg, -np.inf)
            hi = np.where(sg > 0, m + HI_SIGMA * sg, np.inf)
            use = ok & ((~wat) | ((vals[k] >= lo) & (vals[k] <= hi)))
            NKEEP[k][sl] += use
            ws = np.where(use, w, 0.0).astype(np.float32)
            S[k][sl] += ws * np.where(use, vals[k], 0.0)
            WT[k][sl] += ws

    out = np.empty_like(mu)
    per = {}
    tot = NOBS.sum()
    for k in range(K):
        enough = (NKEEP[k] >= MIN_KEEP) & (WT[k] > 0) & water
        new = np.divide(S[k], WT[k], out=np.zeros_like(S[k]), where=WT[k] > 0)
        out[k] = np.where(enough, new, mu[k])
        changed = enough & (np.abs(out[k] - mu[k]) > 1e-6)
        per[k] = {"rejected_frac": float((tot - NKEEP[k].sum()) / max(tot, 1)),
                  "changed_frac": float(changed.sum() / max(water.sum(), 1)),
                  "shift_median": (float(np.median((out[k] - mu[k])[changed]))
                                   if changed.any() else 0.0)}

    if np.asarray(mo["score"]).ndim == 3:
        mo["score"] = out
    else:
        mo["score"] = out[0]

    stat = {"hi_sigma": HI_SIGMA, "lo_sigma": LO_SIGMA, "min_keep": MIN_KEEP}
    stat.update(per[0])                       # 주 판정 — 예전 meta 와 같은 자리
    if K > 1:
        stat["layers"] = {str(k): per[k] for k in range(K)}
    return stat
