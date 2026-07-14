# -*- coding: utf-8 -*-
"""캘리브레이션 패널 기반 밴드 간 상대보정.

> **패널은 버리는 게 아니라 쓰는 것이다** (DATA.md).
> 학습 프레임에서는 제외하되, 여기서 **DLS 를 밴드별로 교정**하는 데 쓴다.

## 왜 필요한가

이 기체의 DLS 는 **DLS1** (`DL06-...`, SwVersion v1.0.1) 이라 **카메라와 밴드별로
라디오메트릭 정합이 안 돼 있다.** DLS 값을 그대로 쓰면 밴드마다 스케일이 어긋나고,
**NDCI 가 통째로 뒤틀린다** (실측: 보정 전 물 NDCI +0.374 / 보정 후 목표 +0.127).

## 방법 (MicaSense 표준)

    패널 프레임에서:   E_true,b  =  π · L_panel,b / ρ_panel        ρ_panel = 패널 반사율
    같은 프레임 DLS:   E_dls,b
    밴드별 교정계수:   k_b = E_true,b / E_dls,b

    비행 프레임에서:   ρ = π · L / (k_b · E_dls)                   ← DLS 가 시간 변화를,
                                                                     패널이 밴드 스케일을 맡는다

`ρ_panel` 은 패널 QR 에 인코딩돼 있지만 디코더가 없다.
**MicaSense CRP 는 400~900nm 에서 거의 평탄하므로 상수로 가정한다** (기본 0.50).
→ **전역 스케일만 틀리고 밴드 비율은 맞는다.** NDWI·NDCI 는 정규화 지수라 영향이 없다.
"""
from typing import Dict, List, Optional, Tuple

import numpy as np

from tools.micasense import BAND_ORDER, Capture, radiance

PANEL_REFLECTANCE = 0.50      # MicaSense CRP 근사 (평탄 가정). 전역 스케일에만 영향.
MIN_PANEL_PX = 90             # 패널은 코앞에서 찍어 크게 나온다. 이보다 작으면 오검출.

# ── 검증 (20221011, 정사모자이크와 같은 좌표 7지점 대조) ──
#   보정 후 NDCI  내 +0.482  vs  K-water +0.505     → 오차 5% 이내. 초안으로 충분하다.
#   밴드별 잔차는 전역 스케일 2.7배 + Blue 편차(대기산란 추정)로 남지만,
#   NDWI·NDCI 는 정규화 지수라 영향이 작고, 모델은 채널별 표준화를 한다.


def _box_stats(a: np.ndarray, k: int):
    """적분영상으로 k×k 박스 평균·표준편차."""
    a = a.astype(np.float64)
    c1 = np.pad(np.cumsum(np.cumsum(a, 0), 1), ((1, 0), (1, 0)))
    c2 = np.pad(np.cumsum(np.cumsum(a * a, 0), 1), ((1, 0), (1, 0)))
    H, W = a.shape
    s = slice(0, H - k), slice(0, W - k)
    y0, y1 = np.arange(H - k), np.arange(H - k) + k
    x0, x1 = np.arange(W - k), np.arange(W - k) + k
    n = float(k * k)

    def win(c):
        return (c[np.ix_(y1, x1)] - c[np.ix_(y0, x1)] - c[np.ix_(y1, x0)] + c[np.ix_(y0, x0)])

    m = win(c1) / n
    v = np.maximum(win(c2) / n - m * m, 0.0)
    return m, np.sqrt(v)


def find_panel(cap: Capture, band: str, box: int = 64) -> Optional[Tuple[int, int, int, int]]:
    """패널의 회색 타겟 사각형을 찾는다. → (top, left, h, w) 또는 None.

    타겟은 **밝고 아주 균일하다.** QR 코드·색 패치·지면은 전부 분산이 크다.
    → 변동계수(σ/μ)가 가장 낮은 밝은 영역을 고른다.

    ⚠️ **반드시 밴드마다 따로 찾아야 한다.**
       패널은 코앞(1~2m)에서 찍어서 렌즈 시차가 **수백 px** 이다 (비행 중엔 −6~−26px).
       Red 에서 찾은 ROI 를 RedEdge 에 그대로 쓰면 **패널 밖을 재게 된다.**
       (실측: 그렇게 했더니 RedEdge 교정계수가 패널 두 장에서 3.6배 어긋났다.)
    """
    L = radiance(cap.metas[band])
    m, s = _box_stats(L, box)
    cv = s / np.maximum(m, 1e-12)                       # 변동계수

    # 가장자리는 비네팅 보정이 과해져 밝고 균일한 '가짜 패널'이 생긴다. 잘라낸다.
    edge = np.zeros_like(m, bool)
    my, mx = m.shape[0] // 8, m.shape[1] // 8
    edge[my:-my, mx:-mx] = True

    bright = m > np.percentile(m[edge], 80)
    score = np.where(edge & bright & (cv < 0.04), m, -np.inf)
    if not np.isfinite(score).any():
        score = np.where(edge & bright, -cv, -np.inf)   # 완화: 가장 균일한 밝은 곳
    if not np.isfinite(score).any():
        return None

    i, j = np.unravel_index(np.argmax(score), score.shape)
    # 찾은 박스에서 균일 영역을 좌우로 넓힌다
    top, left = int(i), int(j)
    mu = m[i, j]
    H, W = L.shape
    t, b_, l, r = top, top + box, left, left + box
    while t > 0 and abs(L[t - 1, l:r].mean() - mu) < 0.06 * mu:
        t -= 1
    while b_ < H and abs(L[b_, l:r].mean() - mu) < 0.06 * mu:
        b_ += 1
    while l > 0 and abs(L[t:b_, l - 1].mean() - mu) < 0.06 * mu:
        l -= 1
    while r < W and abs(L[t:b_, r].mean() - mu) < 0.06 * mu:
        r += 1
    # 가장자리 5% 는 버린다 (그림자·경계)
    dy, dx = max(1, (b_ - t) // 20), max(1, (r - l) // 20)
    return t + dy, l + dx, (b_ - t) - 2 * dy, (r - l) - 2 * dx


def dls_gain(caps: List[Capture], reflectance: float = PANEL_REFLECTANCE
             ) -> Tuple[Optional[np.ndarray], List[dict]]:
    """패널 캡처들 → 밴드별 DLS 교정계수 k (5,).  못 찾으면 None."""
    ks, report = [], []
    for cap in caps:
        k = np.full(5, np.nan)
        rois, areas = {}, {}
        for i, b in enumerate(BAND_ORDER):
            m = cap.metas[b]
            if m.irradiance is None:
                continue
            roi = find_panel(cap, b)                  # ★ 밴드마다 따로 찾는다 (시차)
            if roi is None:
                continue
            t, l, h, w = roi
            rois[b] = [t, l, h, w]
            areas[b] = h * w
            L = radiance(m)[t:t + h, l:l + w].mean()
            e_true = np.pi * L / reflectance          # 패널이 말하는 진짜 일사
            k[i] = e_true / m.irradiance              # DLS 대비 배율

        # ★ 이상치 제거: 같은 캡처 안에서 밴드별 ROI 면적이 크게 다르면 그 밴드는 오검출이다.
        #    (실측: RedEdge 가 59×63 으로 잡혀 교정계수가 3.6배 어긋났다)
        bad = []
        med = float(np.median(list(areas.values()))) if areas else 0.0
        if med < MIN_PANEL_PX ** 2:
            report.append({"cid": cap.cid, "ok": False,
                           "why": f"패널 없음 (검출 영역 {med**0.5:.0f}px < {MIN_PANEL_PX}px)"})
            continue
        for i, b in enumerate(BAND_ORDER):
            a = areas.get(b)
            if a is None or not (0.6 * med <= a <= 1.6 * med):
                k[i] = np.nan
                bad.append(b)

        if np.isnan(k).all():
            report.append({"cid": cap.cid, "ok": False, "why": "패널 미검출"})
            continue
        ks.append(k)
        report.append({"cid": cap.cid, "ok": True, "rois": rois, "rejected": bad,
                       "k": [None if np.isnan(v) else round(float(v), 4) for v in k]})

    if not ks:
        return None, report
    K = np.stack(ks)
    with np.errstate(all="ignore"):
        med = np.nanmedian(K, 0)
    if np.isnan(med).any():
        return None, report
    return med, report


def format_report(k: Optional[np.ndarray], report: List[dict]) -> str:
    lines = []
    for r in report:
        if not r["ok"]:
            lines.append(f"  IMG_{r['cid']}  ✗ {r['why']}")
            continue
        lines.append(f"  IMG_{r['cid']}  k = " +
                     "  ".join(f"{b[:3]}=" + ("  ✗  " if v is None else f"{v:.4f}")
                               for b, v in zip(BAND_ORDER, r["k"])))
        for b, (t, l, h, w) in r["rois"].items():
            mark = "  ✗ 면적 이상 → 버림" if b in r.get("rejected", []) else ""
            lines.append(f"      {b:<8s} ROI ({t:4d},{l:4d}) {h:3d}×{w:3d}px{mark}")
    if k is None:
        lines.append("  → 패널 보정 실패. DLS 를 그대로 쓴다 (밴드 스케일이 어긋난다).")
    else:
        lines.append("  최종 k (중앙값)  " +
                     "  ".join(f"{b[:3]}={v:.4f}" for b, v in zip(BAND_ORDER, k)))
    return "\n".join(lines)
