# -*- coding: utf-8 -*-
"""반사율 — raw DN → 복사휘도 → 반사율. **패널이 오면 계수만 갈아끼운다.**

    from algae_ortho.reflect import Reflectance
    R = Reflectance("20230914")
    rho = R.read("IMG_0100")            # (5, h, w) · [Blue, Green, Red, RedEdge, NIR]
    print(R.mode, R.device)             # 'dls+bands' · 'DA03-2002341-MS'

설계 원칙 — 구조는 물리식대로, 계수는 파일에서
==============================================
계수를 **코드에 박지 않는다.** 지금은 패널이 없어 `calib/bands.json`(All.tif 대조로 얻은
장비별 밴드 배율)을 읽고, 촬영일별 반사판이 확보되면 `calib/panels.json` 을 읽는다.
**코드는 바뀌지 않는다.**

    ┌ panels.json 있음  → 절대 반사율   ρ = k_b · π·L/E     (k_b = ρ_panel·E_panel/(π·L_panel))
    ├ bands.json 있음   → 상대+보정     ρ = c_b · π·L/E
    ├ DLS 만 정상       → 상대          ρ = π·L/E
    └ 방사계수 결손      → 산출 불가      (20230814·20230816 — RadCal a1 = 0)

물리식 (MicaSense 규약 · 계수는 전부 XMP·EXIF 에서 온다)
------------------------------------------------------
    V(x,y) = 1 / poly(r)                     비네팅
    R(y)   = 1 / (1 + a2·y/te − a3·y)        행 방향 기울기
    L      = V·R·(DN − BL)/2^16 · a1/(g·te)  복사휘도
    ρ      = π·L / E_h                        반사율

⚠ `preprocess.py` 의 상대반사도와 무엇이 다른가
    기존:  ρ = BandSensitivity/(g·te) · (DN−BL)/2^16 / E · **1e-5**
           ← `BandSensitivity` 로 밴드를 묶고 **근거 없는 상수 1e-5** 를 곱한다.
             그 조합이 밴드 비율을 결정하는데 물리적 근거가 없다 — RGB 색이 이상한 원인.
    여기:  `MicaSense:RadiometricCalibration`(a1) 로 밴드를 묶는다. 이것이 제조사가
           밴드별로 교정한 **복사휘도 변환계수**다. 임의 상수는 쓰지 않는다.

근거 = 문서/설계/반사율_보정계수_산출법_20260811.md
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(os.path.dirname(_HERE))
RAW = os.environ.get("ALGAE_FRAMES", os.path.join(PROJ, "data", "01_raw"))
CALIB_DIR = os.path.join(_HERE, "calib")

BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]
SUFFIX = {"Blue": 1, "Green": 2, "Red": 3, "RedEdge": 5, "NIR": 4}


# ══════════════════════════════════════════════════════════════════════
# XMP / EXIF
# ══════════════════════════════════════════════════════════════════════
def xmp_text(path):
    b = open(path, "rb").read()
    i = b.find(b"<x:xmpmeta")
    if i < 0:
        return ""
    j = b.find(b"</x:xmpmeta>", i)
    return b[i:j + 12].decode("utf-8", "replace") if j > i else ""


def xmp_num(x, key, default=None):
    """스칼라 · 쉼표목록 · rdf:Seq 배열을 모두 읽는다.

    ⚠ MicaSense 는 값에 따라 형식이 다르다 — 배열(`rdf:Seq`)을 안 읽으면
      왜곡·방사보정 계수가 통째로 비어 0 이 된다(실측으로 겪음).
    """
    m = re.search(rf"<{key}>\s*<rdf:Seq>(.*?)</rdf:Seq>", x, re.S)
    if m:
        li = re.findall(r"<rdf:li>\s*([0-9.eE+\-]+)\s*</rdf:li>", m.group(1))
        if li:
            return [float(v) for v in li]
    m = re.search(rf"{key}[>=\"]+\s*([0-9.eE+\-,\s]+?)\s*[<\"]", x)
    if not m:
        return default
    v = [float(t) for t in re.split(r"[,\s]+", m.group(1).strip()) if t]
    if not v:
        return default
    return v[0] if len(v) == 1 else v


def xmp_str(x, key, default=None):
    m = re.search(rf"{key}[>=\"]+\s*([^<\"]{{1,64}})", x)
    return m.group(1).strip() if m else default


_PARAMS = {}


def frame_params(path, cache=True):
    """한 프레임의 방사보정 재료를 전부 뽑는다. 같은 파일은 한 번만 판다."""
    if cache and path in _PARAMS:
        return _PARAMS[path]
    import tifffile
    with tifffile.TiffFile(path) as tf:
        pg = tf.pages[0]
        tg = {t.name: t.value for t in pg.tags.values()}
        shape = pg.shape[:2]
    ex = tg.get("ExifTag") if isinstance(tg.get("ExifTag"), dict) else {}
    x = xmp_text(path)

    bl = tg.get("BlackLevel")
    bl = float(np.mean(bl)) if isinstance(bl, (tuple, list, np.ndarray)) else float(bl or 0)
    te = ex.get("ExposureTime")
    te = (te[0] / te[1]) if isinstance(te, (tuple, list)) else float(te or 0)
    iso = ex.get("ISOSpeedRatings") or ex.get("ISOSpeed") or 100
    gain = float(iso[0] if isinstance(iso, (tuple, list)) else iso) / 100.0

    a = xmp_num(x, "MicaSense:RadiometricCalibration")
    a = a if isinstance(a, list) else ([a] if a else [])
    vc = xmp_num(x, "Camera:VignettingCenter")
    vp = xmp_num(x, "Camera:VignettingPolynomial")
    E = xmp_num(x, "DLS:HorizontalIrradiance") or xmp_num(x, "Camera:Irradiance")
    out = dict(shape=shape, black=bl, te=te, gain=gain, a=a,
               vig_center=vc if isinstance(vc, list) else None,
               vig_poly=vp if isinstance(vp, list) else None,
               irradiance=(float(E) if isinstance(E, float) else None),
               band=xmp_str(x, "Camera:BandName"),
               dls=xmp_str(x, "DLS:Serial"),
               band_sensitivity=xmp_num(x, "Camera:BandSensitivity"))
    if cache:
        _PARAMS[path] = out
    return out


# ══════════════════════════════════════════════════════════════════════
# 밴드 정합 — 렌즈가 5개라 밴드마다 다른 곳을 본다
# ══════════════════════════════════════════════════════════════════════
# ⚠ 이걸 빼면 **판정이 통째로 틀린다** (2026-08-11 실측, 20230914 IMG_0100)
#     정합 전  Blue 40.9px · NIR 26.7px · Red 16.1px · RedEdge 7.2px 어긋남
#     정합 후  전 밴드 1.5px 이내
#   GSD 0.24 m 라 40px = 지상 10 m. NDCI = (RE−R)/(RE+R) 인데 RE 와 R 이 서로 다른
#   곳을 보고 있으면 지수 자체가 의미를 잃고, 물가에서 무지개색 테두리로 드러난다.
#
# ★ 렌즈 간 기하는 **비행 중 고정**이라 촬영일마다 한 번만 풀면 된다.
#   수면처럼 질감 없는 프레임에서는 정합이 수렴하지 않으므로 질감 있는 프레임만 골라 쓴다.
ALIGN_N = 8              # 정합에 쓸 프레임 수
ALIGN_MAX_SHIFT = 80.0   # 물리적으로 가능한 렌즈 오프셋 상한(px). 넘으면 오검출로 버린다
ALIGN_CACHE = os.path.join(PROJ, "data", "03_derived", "pose")


def _u8(a):
    lo, hi = np.percentile(a, [1, 99])
    return (np.clip((a - lo) / max(hi - lo, 1e-9), 0, 1) * 255).astype(np.uint8)


def _texture(a):
    g = np.gradient(a.astype(np.float32))
    return float(np.hypot(g[0], g[1]).mean())


def _resid(a, b):
    """두 영상의 남은 어긋남 (px). 정합이 나아졌는지 재는 잣대."""
    import cv2
    a = np.nan_to_num(np.asarray(a, np.float32))
    b = np.nan_to_num(np.asarray(b, np.float32))
    a = (a - a.mean()) / (a.std() + 1e-9)
    b = (b - b.mean()) / (b.std() + 1e-9)
    (dx, dy), _ = cv2.phaseCorrelate(np.ascontiguousarray(a), np.ascontiguousarray(b))
    return float(np.hypot(dx, dy))


def estimate_warps(R, n=ALIGN_N, verbose=False):
    """밴드별 **어파인** 정합 행렬(2×3)을 구한다 — Green 기준.

    두 단계 — ① 위상상관으로 평행이동을 잡고 ② ECC 로 배율·회전까지 다듬는다.
    평행이동만으로는 렌즈 간 **배율·회전** 차가 남는다(실측 잔여 2.6~3.9 px).

    ⚠ 방향 규약은 논증하지 않고 **측정으로 고른다**
      `warpAffine` 과 `findTransformECC` 의 행렬 방향이 헷갈리기 쉬워, 잘못 잡으면
      정합이 오히려 나빠진다. 그래서 두 방향을 다 적용해 보고 잔여 어긋남이 작은 쪽을
      쓴다. ECC 가 수렴하지 않거나 평행이동보다 나쁘면 **평행이동으로 되돌린다.**
    """
    import cv2
    import tifffile

    ident = np.array([[1, 0, 0], [0, 1, 0]], np.float32)
    stems = R.stems()
    if not stems:
        return {b: ident.copy() for b in BANDS}
    probe = stems[::max(1, len(stems) // 24)][:24]
    scored = []
    for st in probe:
        p = R._find(st, "Green")
        if p is None:
            continue
        try:
            g = tifffile.imread(p).astype(np.float32)
        except Exception:
            continue
        scored.append((_texture(g), st, g))
    scored.sort(key=lambda t: -t[0])
    picks = scored[:n]
    if not picks:
        return {b: ident.copy() for b in BANDS}

    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-6)
    mats = {b: [] for b in BANDS if b != "Green"}
    for _, st, g in picks:
        gu, gf = _u8(g), np.ascontiguousarray(g, np.float32)
        for b in mats:
            p = R._find(st, b)
            if p is None:
                continue
            try:
                a = tifffile.imread(p).astype(np.float32)
            except Exception:
                continue
            au = _u8(a)
            dx, dy = cv2.phaseCorrelate(np.ascontiguousarray(gu, np.float32),
                                        np.ascontiguousarray(au, np.float32))[0]
            if np.hypot(dx, dy) > ALIGN_MAX_SHIFT:
                continue
            T = np.array([[1, 0, -dx], [0, 1, -dy]], np.float32)   # ① 평행이동
            best, best_r = T, _resid(gf, _apply(a, T))
            for tmpl, inp in ((gu, au), (au, gu)):                 # ② ECC 두 방향
                try:
                    _, W = cv2.findTransformECC(tmpl, inp, T.copy(),
                                                cv2.MOTION_AFFINE, crit, None, 5)
                except cv2.error:
                    continue
                for M in (W, cv2.invertAffineTransform(W)):
                    r = _resid(gf, _apply(a, M))
                    if r < best_r:
                        best, best_r = np.asarray(M, np.float32), r
            mats[b].append(best)

    out = {"Green": ident.copy()}
    for b, v in mats.items():
        # 원소별 중앙값 — 한두 프레임이 엉뚱하게 풀려도 흔들리지 않는다
        out[b] = np.median(np.stack(v), 0).astype(np.float32) if v else ident.copy()
        if verbose:
            M = out[b]
            sc = float(np.sqrt(abs(np.linalg.det(M[:, :2]))))
            rot = float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))
            print(f"    {b:<8} 이동 ({M[0, 2]:+7.2f},{M[1, 2]:+7.2f})px  "
                  f"배율 {sc:.4f}  회전 {rot:+.3f}°  ({len(v)}/{len(picks)}장)")
    return out


def _apply(img, M):
    """정합 행렬을 적용한다. 테두리는 NaN — 없는 값을 0 으로 채우면 판정이 오염된다."""
    import cv2
    return cv2.warpAffine(np.asarray(img, np.float32), np.asarray(M, np.float32),
                          (img.shape[1], img.shape[0]), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=float("nan"))


def nd_safe(a, b):
    """정규화 차 (a−b)/(a+b) — 분모 0 을 0 으로 둔다."""
    d = a + b
    return np.where(np.abs(d) > 1e-12, (a - b) / np.where(d == 0, 1, d), 0.0)


_VIG = {}          # (밴드, h, w, 계수) → 비네팅 맵. 프레임마다 다시 만들 이유가 없다


def vignette(shape, center, poly, band=""):
    """비네팅 보정 맵 V. **밴드별 상수**라 한 번만 만들고 재사용한다.

    ⚠ 이걸 매 프레임 다시 만들면 여기서 시간이 다 간다 (2026-08-11 실측)
        프레임당 반사율 산출 337 ms 중 **256 ms(76%)** 가 이 계산이었다.
        파일 읽기는 1.4 ms 뿐이다 — 병목은 I/O 가 아니라 이 맵이다.
      2 차원 격자(960×1280 × 2개 = 9.8 MB)를 만들고 그 위에서 다항식을 푸는데,
      비네팅 중심·다항식은 **카메라 밴드 고유값**이라 촬영일 내내 바뀌지 않는다.
    """
    h, w = shape
    key = (band, h, w, tuple(center or ()), tuple(poly or ()))
    V = _VIG.get(key)
    if V is None:
        yy = np.arange(h, dtype=np.float32)[:, None]
        xx = np.arange(w, dtype=np.float32)[None, :]
        r = np.hypot(xx - float(center[0]), yy - float(center[1]))
        V = (1.0 / np.polyval(list(poly)[::-1] + [1.0], r)).astype(np.float32)
        _VIG[key] = V
    return V


def radiance(dn, p):
    """DN → 복사휘도 L. 계수가 없으면 None."""
    if not p["a"] or p["a"][0] == 0 or p["te"] <= 0:
        return None
    h, w = dn.shape
    V = 1.0
    if p["vig_center"] and len(p["vig_center"]) == 2 and p["vig_poly"]:
        V = vignette((h, w), p["vig_center"], p["vig_poly"], p.get("band") or "")
    # 행 방향 기울기는 **행마다 하나**다 — 2차원 격자를 만들 필요가 없다 (브로드캐스트)
    a2 = p["a"][1] if len(p["a"]) > 1 else 0.0
    a3 = p["a"][2] if len(p["a"]) > 2 else 0.0
    y = np.arange(h, dtype=np.float32)[:, None]
    Rg = np.float32(1.0) / (1.0 + a2 * y / p["te"] - a3 * y)
    L = np.maximum(dn - p["black"], 0.0)
    L *= (p["a"][0] / (65535.0 * p["gain"] * p["te"]))
    return np.asarray(V * Rg * L, np.float32)


# ══════════════════════════════════════════════════════════════════════
# 보정계수
# ══════════════════════════════════════════════════════════════════════
def load_calib(name):
    p = os.path.join(CALIB_DIR, name)
    if not os.path.exists(p):
        return {}
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}


class Reflectance:
    """촬영일 하나의 반사율 산출기. 장비를 자동으로 판정해 계수를 고른다."""

    def __init__(self, date, raw_dir=None, verbose=False):
        self.date = date
        self.raw = raw_dir or RAW
        self.verbose = verbose
        self._index = {}
        self._ref = None
        self._warps = None
        self.device = None
        self.mode = "unknown"
        self.abs_scale = 1.0
        self.coef = {b: 1.0 for b in BANDS}
        self.note = ""
        self._probe()

    # ── 장비·모드 판정 ────────────────────────────────────────────────
    def _probe(self):
        p = self._find(self._first_stem(), "Green")
        if p is None:
            self.mode = "no_frames"
            self.note = "주밴드 프레임을 찾지 못했다"
            return
        par = frame_params(p)
        self.device = par["dls"]
        self._ref = par

        if not par["a"] or par["a"][0] == 0 or not par["irradiance"]:
            self.mode = "unusable"
            self.note = (f"방사보정 계수 a1={par['a'][0] if par['a'] else None} · "
                         f"조도={par['irradiance']} — 반사율 산출 불가")
            return

        panels = load_calib("panels.json")
        if self.device in panels and panels[self.device].get("k"):
            self.coef = {b: float(panels[self.device]["k"].get(b, 1.0)) for b in BANDS}
            self.mode = "panel"
            self.note = f"반사판 교정 ({panels[self.device].get('source', '?')})"
            return

        bands = load_calib("bands.json")
        d = bands.get(self.device)
        # `잠정` 도 쓴다 — 계수를 버리면 밴드비가 122% 어긋나고, 쓰면 12~28% 다
        # (반사율_정리_20260811.md §3). 기준 미달이 계수를 버릴 이유는 되지 못한다.
        if d and d.get("status") in ("확정", "잠정"):
            self.abs_scale = float(d.get("scale", 1.0))
            self.coef = {b: float(d.get(b, 1.0)) * self.abs_scale for b in BANDS}
            self.mode = "dls+bands"
            self.note = (f"DLS + 장비별 밴드보정[{d['status']}] · "
                         + (f"절대스케일 {self.abs_scale:.1f}" if self.abs_scale != 1.0
                            else "상대값 (절대스케일 미정)")
                         + f" ({bands.get('_source', '?')})")
            return

        self.mode = "dls"
        self.note = ("DLS 만 — 밴드 보정계수 없음. 밴드 간 비율이 물리적으로 보장되지 않는다 "
                     f"(장비 {self.device})")

    # ── 파일 찾기 ─────────────────────────────────────────────────────
    def _first_stem(self):
        fs = sorted(glob.glob(os.path.join(self.raw, self.date, "*", "IMG_*_2.tif")))
        fs = [f for f in fs if not re.search(r"IMG_000[0-2]_", os.path.basename(f))]
        return os.path.basename(fs[len(fs) // 3])[:8] if fs else None

    def _find(self, stem, band):
        if stem is None:
            return None
        suf = SUFFIX[band]
        if suf not in self._index:
            self._index[suf] = {
                os.path.basename(p)[:8]: p
                for p in glob.glob(os.path.join(self.raw, self.date, "*", f"IMG_*_{suf}.tif"))}
        return self._index[suf].get(stem)

    def stems(self, skip_panel=True):
        fs = sorted(glob.glob(os.path.join(self.raw, self.date, "*", "IMG_*_2.tif")))
        out = [os.path.basename(f)[:8] for f in fs]
        if skip_panel:
            out = [s for s in out if s not in ("IMG_0000", "IMG_0001", "IMG_0002")]
        return out

    # ── 산출 ──────────────────────────────────────────────────────────
    # ── 밴드 정합 ─────────────────────────────────────────────────────
    @property
    def warps(self):
        """밴드별 정합 행렬(2×3). 촬영일당 한 번 구해 파일로 남긴다.

        파일명에 `_affine` 을 붙였다 — 옛 캐시는 (dx, dy) 두 값이라 형식이 다르다.
        이름을 그대로 뒀다면 옛 파일을 읽어 조용히 평행이동으로 되돌아갔을 것이다.
        """
        if self._warps is None:
            cp = os.path.join(ALIGN_CACHE, f"{self.date}_bandalign_affine.json")
            if os.path.exists(cp):
                try:
                    self._warps = {k: np.asarray(v, np.float32) for k, v in
                                   json.load(open(cp, encoding="utf-8")).items()}
                except Exception:
                    self._warps = None
            if self._warps is None:
                if self.verbose:
                    print(f"  밴드 정합(어파인) · {self.date} (촬영일당 1회) …", flush=True)
                self._warps = estimate_warps(self, verbose=self.verbose)
                os.makedirs(ALIGN_CACHE, exist_ok=True)
                json.dump({k: np.asarray(v).tolist() for k, v in self._warps.items()},
                          open(cp, "w", encoding="utf-8"))
        return self._warps

    def read(self, stem):
        """(5, h, w) float32 반사율 · [Blue, Green, Red, RedEdge, NIR]. 불가하면 None.

        ★ 밴드를 Green 기준으로 정합한 뒤 돌려준다 — 안 하면 판정이 통째로 틀린다.
        """
        if self.mode in ("unusable", "no_frames"):
            return None
        import cv2
        import tifffile
        W = self.warps
        out = []
        for b in BANDS:
            p = self._find(stem, b)
            if p is None:
                return None
            dn = tifffile.imread(p).astype(np.float32)
            par = frame_params(p)
            L = radiance(dn, par)
            if L is None or not par["irradiance"]:
                return None
            rho = (np.pi * L / par["irradiance"] * self.coef[b]).astype(np.float32)
            M = W.get(b)
            if M is not None and not np.allclose(M, [[1, 0, 0], [0, 1, 0]], atol=1e-4):
                rho = _apply(rho, M)
            out.append(rho)
        return np.stack(out)

    def describe(self):
        return {"date": self.date, "device": self.device, "mode": self.mode,
                "abs_scale": self.abs_scale,
                "coef": self.coef, "note": self.note}

    def __repr__(self):
        return (f"<Reflectance {self.date} · {self.device} · {self.mode} · "
                f"{' '.join(f'{b}={self.coef[b]:.3f}' for b in BANDS)}>")


def scan_devices(raw_dir=None, verbose=True):
    """전 촬영일의 장비 구성 — 보정계수를 장비별로 잡기 위한 사전 조사."""
    raw_dir = raw_dir or RAW
    dates = sorted(d for d in os.listdir(raw_dir) if re.fullmatch(r"20\d{6}", d))
    out = {}
    for d in dates:
        R = Reflectance(d, raw_dir)
        out[d] = {"device": R.device, "mode": R.mode, "note": R.note}
        if verbose:
            print(f"  {d}  {str(R.device):<18} {R.mode:<12} {R.note[:52]}")
    return out


if __name__ == "__main__":
    print("촬영일별 장비·산출 모드")
    print("=" * 100)
    scan_devices()
