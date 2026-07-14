# -*- coding: utf-8 -*-
"""캡처별 밴드 정합 (co-registration).

RedEdge-M 은 5개 렌즈가 물리적으로 떨어져 있어 **밴드 간 시차(parallax)** 가 생긴다.
시차는 피사체까지의 거리에 반비례하므로 **캡처마다(비행고도마다) 다르다.**
원본에서 직접 측정한 Red 대비 RedEdge 오프셋: **−6 ~ −26 px** (DATA.md).

    정합 없이 NDCI 를 계산하면 30px 떨어진 두 지점을 빼는 셈이 된다.
    녹조 위치가 통째로 밀린다.

여기서는 **위상상관(phase correlation)** 으로 정수 픽셀 shift 를 찾는다.
호수면은 사실상 평면이라 전역 평행이동으로 충분하다.
scipy·cv2 없이 numpy FFT 만 쓴다.
"""
from typing import Dict, List, Tuple

import numpy as np

REF_BAND = 2        # Red 를 기준으로 (BAND_ORDER = [B, G, R, RedEdge, NIR])


def _prep(a: np.ndarray) -> np.ndarray:
    """경사도 크기 + DC 제거 + 해닝 창.

    ★ **원시 밝기가 아니라 경사도(엣지)로 상관을 잡는다.**
    밴드마다 밝기 패턴이 크게 다르다 (식생은 RedEdge 에서 솟고 Red 에서 꺼진다).
    원시 밝기로 상관을 잡으면 **RedEdge 가 특히 불안정하다** — 실측: 같은 비행에서
    dy 가 −11 ~ +42 로 튀었다. 반면 **엣지 구조는 밴드가 달라도 같은 자리에 있다.**
    """
    a = a.astype(np.float64)
    gy, gx = np.gradient(a)
    g = np.hypot(gy, gx)
    g -= g.mean()
    H, W = g.shape
    return g * (np.hanning(H)[:, None] * np.hanning(W)[None, :])


def phase_shift(ref: np.ndarray, mov: np.ndarray, max_shift: int = 48,
                center: Tuple[int, int] = (0, 0)) -> Tuple[int, int, float]:
    """mov 를 (dy, dx) 만큼 옮기면 ref 에 맞는다. → (dy, dx, 피크세기)

    center 를 주면 그 주변 ±max_shift 만 본다 (사전값 근처로 탐색을 좁힌다).
    """
    F = np.fft.rfft2(_prep(ref))
    G = np.fft.rfft2(_prep(mov))
    R = F * np.conj(G)
    R /= np.maximum(np.abs(R), 1e-12)               # 위상만 남긴다
    c = np.fft.irfft2(R, s=ref.shape)

    H, W = ref.shape
    k = int(max_shift)
    cy, cx = int(center[0]), int(center[1])
    win = np.empty((2 * k + 1, 2 * k + 1))
    for i, dy in enumerate(range(cy - k, cy + k + 1)):
        for j, dx in enumerate(range(cx - k, cx + k + 1)):
            win[i, j] = c[dy % H, dx % W]
    i, j = np.unravel_index(np.argmax(win), win.shape)
    peak = float(win[i, j])
    # 피크가 배경 대비 얼마나 뾰족한가 = 신뢰도. 텍스처 없는 프레임에선 낮다.
    conf = peak / max(float(np.abs(win).mean()), 1e-12)
    return int(cy + i - k), int(cx + j - k), conf


def shift_image(a: np.ndarray, dy: int, dx: int, fill=np.nan) -> np.ndarray:
    """a 를 (dy, dx) 만큼 평행이동. 비는 곳은 fill."""
    out = np.full_like(a, fill, dtype=np.float64)
    H, W = a.shape
    ys, yd = (slice(0, H - dy), slice(dy, H)) if dy >= 0 else (slice(-dy, H), slice(0, H + dy))
    xs, xd = (slice(0, W - dx), slice(dx, W)) if dx >= 0 else (slice(-dx, W), slice(0, W + dx))
    out[yd, xd] = a[ys, xs]
    return out


MIN_CONF = 3.0     # 피크 신뢰도 하한. 이보다 낮으면 사전값을 쓴다.


def estimate_prior(stacks, max_shift: int = 48) -> Dict[int, Tuple[int, int]]:
    """표본 캡처들에서 밴드별 shift 의 **사전값(중앙값)** 을 구한다.

    ★ 시차는 렌즈 배치와 비행고도로 정해진다 → **한 촬영일 안에서는 거의 일정하다.**
    반면 개별 프레임의 위상상관은 **텍스처가 없으면 실패한다**
    (개활 수면·저대비 프레임. 실측: RedEdge 가 −42 ~ +47 로 튀었다).
    → 여러 장의 중앙값으로 사전값을 잡고, 본 처리에서는 그 근처만 좁게 본다.
    """
    acc = {b: [] for b in range(5)}
    for st in stacks:
        ref = st[REF_BAND]
        for b in range(5):
            if b == REF_BAND:
                continue
            dy, dx, conf = phase_shift(ref, st[b], max_shift)
            if conf >= MIN_CONF:
                acc[b].append((dy, dx))
    prior = {REF_BAND: (0, 0)}
    for b in range(5):
        if b == REF_BAND:
            continue
        a = np.array(acc[b]) if acc[b] else np.zeros((1, 2), int)
        prior[b] = (int(np.median(a[:, 0])), int(np.median(a[:, 1])))
    return prior


def coregister(stack: np.ndarray, max_shift: int = 48,
               prior: Dict[int, Tuple[int, int]] = None, window: int = 10
               ) -> Tuple[np.ndarray, np.ndarray, Dict[int, Tuple[int, int]]]:
    """(5,H,W) → 정합된 (5,H,W) + valid(H,W) + 밴드별 shift.

    Red(index 2) 기준. 정합으로 비는 가장자리는 valid=False 가 된다.
    **학습에서 그 가장자리를 쓰면 안 된다** (docs/DESIGN.md §4).

    prior 를 주면 그 주변 ±window 만 탐색하고, 피크가 약하면 prior 를 그대로 쓴다.
    """
    ref = stack[REF_BAND]
    out = np.empty_like(stack, dtype=np.float32)
    valid = np.isfinite(ref) & (ref > -1e30)
    shifts: Dict[int, Tuple[int, int]] = {}

    for b in range(stack.shape[0]):
        if b == REF_BAND:
            out[b] = stack[b]
            shifts[b] = (0, 0)
            continue
        if prior is None:
            dy, dx, conf = phase_shift(ref, stack[b], max_shift)
        else:
            p = prior[b]
            dy, dx, conf = phase_shift(ref, stack[b], window, center=p)
            if conf < MIN_CONF:          # 텍스처 부족 → 날짜 사전값을 그대로
                dy, dx = p
        shifts[b] = (dy, dx)
        s = shift_image(stack[b], dy, dx, fill=np.nan)
        valid &= np.isfinite(s)
        out[b] = np.nan_to_num(s, nan=0.0).astype(np.float32)

    return out, valid, shifts


def summarize(shift_log: List[Dict[int, Tuple[int, int]]]) -> str:
    """캡처별 shift 를 사람이 읽는 요약으로. 고정값이 아님을 확인하는 용도."""
    if not shift_log:
        return "(없음)"
    names = ["Blue", "Green", "Red", "RedEdge", "NIR"]
    lines = ["  밴드      dy (min~중앙~max)     dx (min~중앙~max)"]
    for b in range(5):
        dys = np.array([s[b][0] for s in shift_log])
        dxs = np.array([s[b][1] for s in shift_log])
        lines.append("  %-8s %+4d ~ %+4d ~ %+4d      %+4d ~ %+4d ~ %+4d"
                     % (names[b], dys.min(), int(np.median(dys)), dys.max(),
                        dxs.min(), int(np.median(dxs)), dxs.max()))
    return "\n".join(lines)
