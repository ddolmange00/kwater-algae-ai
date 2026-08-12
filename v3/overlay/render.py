# -*- coding: utf-8 -*-
"""레이어 하나 → PNG + 경계. 색을 정하는 곳은 여기뿐이다 (rasterio 를 모른다).

색 눈금과 스트레치는 map-tool `map/run.py` 와 같은 값을 쓴다.
**낮은 값이 투명**해야 여러 판정을 쌓아도 서로를 가리지 않는다.
"""
from __future__ import annotations

import io
import math
import os
import threading

import numpy as np

from .. import raster
from . import layers

RAMPS = {
    # 심각도 — 청록에서 빨강으로
    "algae": [(0.00, (34, 197, 94)), (0.45, (250, 204, 21)),
              (0.75, (249, 115, 22)), (1.00, (220, 38, 38))],
    # 농도·개수 — 파랑에서 빨강으로
    "chla": [(0.00, (37, 99, 235)), (0.30, (13, 148, 136)), (0.55, (163, 230, 53)),
             (0.80, (245, 158, 11)), (1.00, (190, 18, 60))],
}

# 기본을 2000 → 3000 으로 올렸다. `warp` 는 위경도 격자로 다시 표본화하므로 출력이 작을수록
# 깎인다 (실측: lanczos 기준 2000px 83.7% · 3000px 88.6% · 4000px 91.7%). 4000 은 PNG 가
# 커져 첫 표시가 느려지므로 절충으로 3000 을 둔다. 근거는 raster.read 머리말.
MAXDIM_MIN, MAXDIM_MAX, MAXDIM_DEFAULT = 256, 4000, 3000


# ══════════════════════════════════════════════════════════════════════
# 색
# ══════════════════════════════════════════════════════════════════════
def stretch(a, m):
    """유효 화소 2~98% 분위수로 0~1 정규화."""
    v = a[m]
    if v.size < 50:
        return np.zeros_like(a)
    lo, hi = np.percentile(v, [2, 98])
    return np.clip((a - lo) / max(hi - lo, 1e-9), 0, 1)


def ramp_rgb(t, name):
    """0~1 → RGB(0~1). 구간 선형 보간."""
    stops = RAMPS.get(name, RAMPS["algae"])
    xs = np.array([s[0] for s in stops], np.float32)
    cs = np.array([s[1] for s in stops], np.float32) / 255.0
    t = np.clip(t, 0, 1)
    return np.dstack([np.interp(t, xs, cs[:, i]) for i in range(3)])


def png_bytes(rgb, alpha=None):
    from PIL import Image
    img = (np.clip(rgb, 0, 1) * 255).astype(np.uint8)
    if alpha is not None:
        img = np.dstack([img, (np.clip(alpha, 0, 1) * 255).astype(np.uint8)])
        im = Image.fromarray(img, "RGBA")
    else:
        im = Image.fromarray(img, "RGB")
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()


def _fade(m, t):
    """낮은 값일수록 옅게 — 겹쳐 봐도 아래 레이어가 보인다."""
    return m.astype(np.float32) * (0.25 + 0.75 * t)


def _norm(v, m):
    lo, hi = np.percentile(v[m], [2, 98])
    return np.clip((np.nan_to_num(v, nan=lo) - lo) / max(hi - lo, 1e-9), 0, 1)


# ══════════════════════════════════════════════════════════════════════
# 종류별 그리기 — a 는 (밴드, h, w)
# ══════════════════════════════════════════════════════════════════════
def _rgba(a, ly):
    """map_rgb.tif — R,G,B + alpha(피복)."""
    m = a[3] > 0
    return png_bytes(np.dstack([stretch(np.nan_to_num(c, nan=0.0), m) for c in a[:3]]),
                     m.astype(np.float32))


def _erode(mask, px):
    """물마스크를 물가에서 px 화소만큼 깎는다 (map-tool `read_layer` 와 같은 연산)."""
    if px < 1:
        return mask
    from scipy import ndimage
    return ndimage.binary_erosion(mask, iterations=int(px))


def shore_bias(v, m, water, px_m, pct=10.0, ring_m=10.0):
    """상위 pct% 판정이 물가 띠에 얼마나 몰렸나 — 1.0 이면 편중 없음.

    map-tool `run.py shore_bias` 와 같은 정의.
    """
    k = max(int(round(ring_m / max(px_m, 1e-6))), 1)
    ring = water & ~_erode(water, k)
    if m.sum() < 500 or ring[m].mean() <= 0:
        return None
    top = m & (v >= np.percentile(v[m], 100.0 - pct))
    if not top.any():
        return None
    return round(float(ring[top].mean()) / float(ring[m].mean()), 2)


def _score(a, ly, shore_m=0.0, px_m=1.0):
    """score.tif — 1=판정값 2=std 3=count 4=water 5=alpha.

    `shore_m > 0` 이면 물가를 그만큼 깎고 본다. **기본은 0(안 깎음)** 이다 —
    물가 화소는 물·육지가 섞여 육지 식생의 RedEdge 가 들어와 NDCI 가 치솟지만,
    녹조는 실제로도 연안·정체수역에 몰리므로 침식은 진짜 신호도 함께 깎는다.
    그래서 깎지 않는 대신 **편중 배수를 수치로 보여 준다** (map-tool 과 같은 태도).
    """
    v, water, al = a[0], a[3] > 0.5, a[4] > 0
    shown = water if shore_m <= 0 else _erode(water, round(shore_m / max(px_m, 1e-6)))
    m = np.isfinite(v) & al & shown
    if m.sum() < 50:
        return None
    t = _norm(v, m)
    png = png_bytes(ramp_rgb(t, ly.get("ramp", "algae")), _fade(m, t))
    lo, hi = np.percentile(v[m], [2, 98])
    stats = {"n": int(m.sum()), "shore_m": float(shore_m),
             "lo": round(float(lo), 4), "hi": round(float(hi), 4),
             "median": round(float(np.median(v[m])), 4),
             "px_m": round(float(px_m), 3)}
    r = shore_bias(v, np.isfinite(v) & al & water, water, px_m)
    if r is not None:
        stats["shore_ratio"] = r
    return png, stats


def _count(a, ly):
    """겹침 장수 — 몇 장이 그 화소에 기여했나."""
    c, al = a[2], a[4] > 0
    m = np.isfinite(c) & al & (c > 0)
    if not m.any():
        return None
    t = np.clip(np.nan_to_num(c, nan=0.0) / max(np.percentile(c[m], 98), 1.0), 0, 1)
    return png_bytes(ramp_rgb(t, "chla"), m.astype(np.float32))


def _rgb(a, ly):
    """3밴드 float — NaN 이 결측. 세 밴드가 모두 유효한 곳만 그린다."""
    m = np.all(np.isfinite(a[:3]), axis=0)
    ch = np.nan_to_num(a[:3], nan=0.0)
    return png_bytes(np.dstack([stretch(c, m) for c in ch]), m.astype(np.float32))


def _scalar(a, ly):
    """1밴드 float — NaN 이 결측."""
    v = a[0]
    m = np.isfinite(v)
    if not m.any():
        return None
    t = _norm(v, m)
    return png_bytes(ramp_rgb(t, ly.get("ramp", "algae")), _fade(m, t))


def _keyed(a, ly):
    """이미 색이 입혀진 8비트 렌더. 회색조(r==g==b)는 배경이므로 뺀다."""
    c = np.rint(a[:3]).astype(np.int16)
    m = ~((c[0] == c[1]) & (c[1] == c[2]))
    return png_bytes(np.dstack([c[i] / 255.0 for i in range(3)]), m.astype(np.float32))


KINDS = {"rgba": _rgba, "score": _score, "count": _count,
         "rgb": _rgb, "scalar": _scalar, "keyed": _keyed}
NEAREST = {"keyed"}      # 색인 색은 보간하면 없는 색이 생긴다


# ══════════════════════════════════════════════════════════════════════
# 공개
# ══════════════════════════════════════════════════════════════════════
def _px_metres(bnds, shape):
    """얹을 경계(4326)와 배열 크기로부터 화소의 지상 크기(m)."""
    w, s, e, n = bnds
    lat = math.radians((s + n) / 2.0)
    return (e - w) * 111320.0 * math.cos(lat) / max(shape[-1], 1)


def render(date, lid, maxdim=MAXDIM_DEFAULT, mode=raster.DEFAULT_MODE, shore_m=0.0):
    """(png bytes, [w, s, e, n], stats|None) 또는 None."""
    ly = layers.get(lid)
    if ly is None:
        return None
    path = layers.path_of(date, ly)
    if not os.path.exists(path):
        return None
    draw = KINDS.get(ly["kind"])
    if draw is None:
        return None
    a, bnds = raster.read(path, maxdim, mode, nearest=ly["kind"] in NEAREST)

    if ly["kind"] == "score":       # 물가 조작이 의미 있는 것은 판정층뿐이다
        out = draw(a, ly, shore_m=shore_m, px_m=_px_metres(bnds, a.shape))
    else:
        out = draw(a, ly)
    if out is None:
        return None
    png, stats = out if isinstance(out, tuple) else (out, None)
    return png, list(bnds), stats


_cache: dict = {}
_lock = threading.Lock()


def cached(date, lid, maxdim, mode, shore_m=0.0):
    """같은 요청은 다시 그리지 않는다 — 촬영일당 몇 장뿐이라 메모리로 충분하다."""
    k = (date, lid, maxdim, mode, round(float(shore_m), 2))
    with _lock:
        if k in _cache:
            return _cache[k]
    out = render(date, lid, maxdim, mode, shore_m)
    if out is not None:
        with _lock:
            _cache[k] = out
    return out


def clamp_maxdim(v):
    return max(MAXDIM_MIN, min(int(v), MAXDIM_MAX))
