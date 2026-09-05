# -*- coding: utf-8 -*-
"""v1 방사보정 — **식은 한 글자도 바꾸지 않는다.** 바꾼 것은 테두리 처리 하나뿐이다.

    ρ = (BandSensitivity / (ISO/100)) · (DN − BlackLevel) / ExposureTime / SpectralIrradiance · 1e-5

`greenalgae/learn/make_algae_labels.py` 에서 흡수했다. 왜 그대로 쓰는가 —

    · 임계값 -0.03 이 이 눈금 위에서 정해졌다
    · 1차 학습모델(U-Net · Attention U-Net)이 이 눈금에서 학습됐다
    · 밴드계수를 프레임 XMP 의 BandSensitivity 에서 읽으므로 **카메라마다 자기 값**이다.
      그래서 2022(DA03-2002389-MS)와 2023(DA03-2002341-MS)이 같은 임계값을 쓴다.
      map-tool 은 bands.json 의 장비별 계수를 쓰는데 2022 카메라가 "미확정"이라 안 붙어,
      두 해가 서로 다른 눈금이 됐다 (임계값 격차 0.065 = NDCI 폭의 38%).

바꾼 것 하나 — 사각형 crop 을 화소별 NaN 으로
──────────────────────────────────────────────────────────────────────
v1 은 밴드정합 뒤 사방 40px 를 잘라낸다(`ALIGN_CROP`). 네 밴드가 서로 **다른 방향**으로
밀리는데 사각형은 최악을 사방에 적용하므로, 멀쩡한 화소까지 버린다.

    20230831 실측   Blue (-6.7,+40.2)  Red (-10.0,-15.4)
                    RedEdge (+8.2,-0.1)  NIR (-27.3,+2.9)
                    필요 여백 40.7px → 40px 는 과하지 않다. 다만 모양이 사각형이 아니다.

    면적   원본 100.0%  ·  사각형 crop 85.9%  ·  화소 마스크 92.3%   → +6.3%p

되찾은 6.3%p 는 전부 **프레임 가장자리**다. 정사합성에서 가장자리는 이웃 프레임과 겹치는
자리라, 겹침 수가 늘고 이음매가 줄어든다.

crop 이 위치를 어긋나게 하지는 않았다 — map-tool `mosaic()` 이 `u - frames.crop` 으로
이미 보정한다. 문제는 **버린 면적**이었다. 여기서는 자르지 않으므로 `crop = 0` 이고,
격자가 raw 원본(1280×960) 그대로라 카메라 모델과도 어긋날 여지가 없다.

테두리를 0 이 아니라 NaN 으로 두는 것은 map-tool `reflect.py` 와 같은 방식이다
("없는 값을 0 으로 채우면 판정이 오염된다"). 합성기가 `np.isfinite` 로 걸러 준다.
"""
from __future__ import annotations

import datetime
import glob
import json
import os
import re

import numpy as np

from greenalgae.reflect.radiometry import normalize_legacy_radiometry

# ── v1 상수 (greenalgae/learn/make_algae_labels.py) ────────────────────
BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]
FOLDERS = {"Blue": "Blue", "Green": "Green", "Red": "Red",
           "RedEdge": "Rededge", "NIR": "Nir"}
ALIGN_REF = "Green"
ALIGN_NCALIB = 8            # 워프를 추정할 캡처 수 (질감 상위)
ALIGN_MAX_SHIFT = 60        # 물리적으로 가능한 렌즈 오프셋 상한(px)
GLOBAL_SCALE = 1e-5         # 상대반사율 → 0~1 근처. 모든 밴드 동일 → NDCI/NDWI 불변
PANEL_GAP_SEC = 120.0       # 비행 본체와 이만큼 떨어지면 지상 반사판으로 본다
IMG_REGEX = r"(IMG_\d+)"
SUFFIX_REGEX = r"IMG_\d+_(\d+)"
SUFFIX_TO_BAND = {"1": "Blue", "2": "Green", "3": "Red", "4": "NIR", "5": "RedEdge"}


def norm_band(name):
    if not name:
        return None
    k = re.sub(r"[\s_\-]", "", str(name)).lower()
    return {"blue": "Blue", "green": "Green", "red": "Red", "rededge": "RedEdge",
            "nir": "NIR", "nearir": "NIR", "nearinfrared": "NIR"}.get(k)


def read_meta(path):
    """픽셀은 읽지 않고 메타만. v1 read_meta 와 같은 항목을 같은 방법으로 뽑는다."""
    import tifffile
    with tifffile.TiffFile(path) as t:
        p = t.pages[0]
        xmp = ""
        if "XMP" in p.tags:
            v = p.tags["XMP"].value
            xmp = v.decode("utf-8", "ignore") if isinstance(v, bytes) else str(v)

        def gx(tag, cast=float, default=None):
            m = re.search(rf"<[^>]*:{tag}>([^<]+)</", xmp)
            return cast(m.group(1)) if m else default

        ex = p.tags["ExifTag"].value
        te = ex["ExposureTime"][0] / ex["ExposureTime"][1]
        iso = ex.get("ISOSpeed", ex.get("ISOSpeedRatings", 100))
        iso = iso[0] if isinstance(iso, (tuple, list)) else iso
        bl = p.tags["BlackLevel"].value[0] if "BlackLevel" in p.tags else 0.0
        ts = "%s.%s" % (ex.get("DateTimeOriginal", ""), str(ex.get("SubsecTime", ""))[:6])
        return dict(E=gx("SpectralIrradiance"), sens=gx("BandSensitivity"),
                    name=gx("BandName", str), ts=ts if ts.strip(". ") else None,
                    te=te, iso=iso, bl=bl)


def resolve_band(path, folder_band, meta_name):
    """밴드 식별: (1) 메타 BandName → (2) 파일명 끝숫자 → (3) 폴더명."""
    b = norm_band(meta_name)
    if b:
        return b
    m = re.search(SUFFIX_REGEX, os.path.basename(path))
    if m and m.group(1) in SUFFIX_TO_BAND:
        return SUFFIX_TO_BAND[m.group(1)]
    return norm_band(folder_band) or folder_band


def to_reflectance(b):
    """DN → 상대반사율 (비네팅 생략). v1 식 그대로. 실패 요소가 있으면 None."""
    # 학습셋을 굽는 learn/make_algae_labels.to_reflectance 와 **같은 정규화**를 쓴다.
    # 여기만 빼면 화면의 눈금과 저장된 반사율이 갈린다 (reflect/radiometry.py 머리말).
    E, sens = normalize_legacy_radiometry(b["E"], b["sens"])
    if E in (None, 0) or sens in (None, 0):
        return None
    g = b["iso"] / 100.0
    L = (sens / g) * (b["dn"] - b["bl"]) / b["te"]
    return (L / E) * GLOBAL_SCALE


def _u8(a):
    """ECC 입력용 8bit 정규화 (1~99 퍼센타일). v1 _u8 그대로."""
    a = a.astype(np.float32)
    lo, hi = np.percentile(a, 1), np.percentile(a, 99)
    return (np.clip((a - lo) / (hi - lo + 1e-9), 0, 1) * 255).astype(np.uint8)


def _texture(a):
    g = np.gradient(np.asarray(a, np.float32))
    return float(np.hypot(g[0], g[1]).mean())


class Reflectance:
    """촬영일 하나의 v1 반사율 산출기. map-tool `Reflectance` 와 같은 계약이다.

        .stems()       비행 본체 캡처 이름 (지상 반사판 제외)
        .read(stem)    (5, H, W) float32 · [B,G,R,RE,N] · 정합 밖은 NaN
        .describe()    무엇으로 만들었는지
    """

    def __init__(self, date, raw_dir, cache_dir=None, verbose=False):
        self.date = date
        self.raw = os.path.join(raw_dir, date)
        self.cache = cache_dir
        self.verbose = verbose
        self.mode = "v1"
        self._index = None
        self._warps = None
        self._valid = None

    # ── 캡처 묶기 ─────────────────────────────────────────────────────
    @property
    def index(self):
        """{캡처명: {밴드: 경로}} — **촬영시각**으로 묶는다 (파일번호가 아니다).

        20220831 Blue 폴더는 IMG_0003 부터 번호가 한 칸 밀려 있어, 번호로 묶으면 Blue 만
        5 초 뒤 장면이 들어와 ~300px 어긋난다. 시각은 밴드 간 마이크로초까지 일치한다.
        """
        if self._index is not None:
            return self._index
        groups, nums = {}, {}
        for band, folder in FOLDERS.items():
            d = os.path.join(self.raw, folder)
            for f in sorted(glob.glob(os.path.join(d, "*.tif")) +
                            glob.glob(os.path.join(d, "*.TIF"))):
                m = re.search(IMG_REGEX, os.path.basename(f))
                if not m:
                    continue
                try:
                    meta = read_meta(f)
                except Exception:
                    continue
                b = resolve_band(f, band, meta["name"])
                key = meta["ts"] or m.group(1)
                groups.setdefault(key, {})[b] = f
                nums.setdefault(key, {})[b] = m.group(1)

        stamped, index = [], {}
        for key, bands in groups.items():
            num = nums[key]
            name = num.get(ALIGN_REF) or sorted(num.values())[0]
            index[name] = bands
            try:
                stamped.append((datetime.datetime.strptime(
                    key.split(".")[0], "%Y:%m:%d %H:%M:%S"), name))
            except Exception:
                pass

        # 비행 본체만 남긴다 — 지상 반사판은 시간상 수 분씩 떨어진 덩어리로 분리된다
        if len(stamped) >= 2:
            stamped.sort()
            runs, cur = [], [stamped[0]]
            for prev, item in zip(stamped, stamped[1:]):
                if (item[0] - prev[0]).total_seconds() > PANEL_GAP_SEC:
                    runs.append(cur); cur = []
                cur.append(item)
            runs.append(cur)
            main = max(runs, key=len)
            for r in runs:
                if r is main:
                    continue
                for _, n in r:
                    index.pop(n, None)
            if self.verbose and len(runs) > 1:
                print(f"[reflect] 비행 본체 {len(main)}개 · 패널 등 {len(stamped)-len(main)}개 제외")

        self._index = {k: v for k, v in index.items() if set(v) >= set(BANDS)}
        return self._index

    def stems(self):
        return sorted(self.index)

    # ── 밴드 정합 ─────────────────────────────────────────────────────
    @property
    def warps(self):
        """Green 기준 어파인. 렌즈 간 기하는 비행 중 고정이라 전 캡처 공용이다."""
        if self._warps is not None:
            return self._warps
        cp = None
        if self.cache:
            os.makedirs(self.cache, exist_ok=True)
            cp = os.path.join(self.cache, f"{self.date}_warps.json")
            if os.path.exists(cp):
                d = json.load(open(cp, encoding="utf-8"))
                self._warps = {b: np.array(v, np.float32) for b, v in d.items()}
                return self._warps
        self._warps = self._estimate()
        if cp:
            json.dump({b: w.tolist() for b, w in self._warps.items()},
                      open(cp, "w", encoding="utf-8"), indent=1)
        return self._warps

    def _estimate(self):
        """v1 estimate_warps 그대로 — 위상상관으로 평행이동 → ECC 로 어파인 미세보정."""
        import cv2
        import tifffile

        caps = self.stems()
        probe = caps[:: max(1, len(caps) // 30)][:30]
        scored = []
        for st in probe:
            try:
                paths = self.index[st]
                scored.append((_texture(tifffile.imread(paths[ALIGN_REF])), st, paths))
            except Exception:
                continue
        scored.sort(key=lambda r: -r[0])
        calib = scored[:ALIGN_NCALIB]
        if self.verbose:
            print(f"[reflect] 정합용 캡처 {len(calib)}개 (질감 상위)")

        shifts = {b: [] for b in BANDS if b != ALIGN_REF}
        imgs8 = []
        for _, st, paths in calib:
            ref = _u8(tifffile.imread(paths[ALIGN_REF]))
            han = cv2.createHanningWindow(ref.shape[::-1], cv2.CV_64F)
            rf = np.float64(ref)
            movs = {}
            for b in shifts:
                mov = _u8(tifffile.imread(paths[b]))
                movs[b] = mov
                (dx, dy), resp = cv2.phaseCorrelate(rf, np.float64(mov), han)
                if resp > 0.02 and abs(dx) <= ALIGN_MAX_SHIFT and abs(dy) <= ALIGN_MAX_SHIFT:
                    shifts[b].append((dx, dy))
            imgs8.append((ref, movs))

        med = {}
        for b, s in shifts.items():
            if s:
                a = np.array(s)
                med[b] = (float(np.median(a[:, 0])), float(np.median(a[:, 1])))
            else:
                med[b] = (0.0, 0.0)
                if self.verbose:
                    print(f"[reflect] {b}: 위상상관 실패 — 보정 없이 간다")

        crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
        out = {ALIGN_REF: np.eye(3, dtype=np.float32)}
        for b in shifts:
            dx, dy = med[b]
            refined = []
            for ref, movs in imgs8:
                w = np.array([[1, 0, dx], [0, 1, dy]], np.float32)
                try:
                    cc, w2 = cv2.findTransformECC(ref, movs[b], w.copy(),
                                                  cv2.MOTION_AFFINE, crit, None, 5)
                except cv2.error:
                    continue
                if cc > 0.3 and np.hypot(w2[0, 2] - dx, w2[1, 2] - dy) < 8:
                    refined.append(w2)
            A = (np.median(np.stack(refined), axis=0) if refined
                 else np.array([[1, 0, dx], [0, 1, dy]], np.float32))
            W = np.eye(3, dtype=np.float32); W[:2] = A
            out[b] = W
        return out

    def valid_mask(self, shape):
        """정합 뒤에도 값이 있는 화소. 워프가 전 캡처 공용이라 마스크도 하나다."""
        if self._valid is not None and self._valid.shape == shape:
            return self._valid
        import cv2
        h, w = shape
        v = np.ones(shape, bool)
        for b, W in self.warps.items():
            if np.allclose(W, np.eye(3)):
                continue
            ok = cv2.warpPerspective(np.ones(shape, np.float32), W, (w, h),
                                     flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP,
                                     borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            v &= ok > 0.5
        self._valid = v
        return v

    # ── 읽기 ─────────────────────────────────────────────────────────
    def read(self, stem):
        """(5, H, W) float32 · [B,G,R,RE,N]. 자르지 않는다 — 정합 밖은 NaN."""
        import cv2
        import tifffile

        paths = self.index.get(stem)
        if not paths:
            return None
        out = []
        for b in BANDS:
            p = paths.get(b)
            if p is None:
                return None
            meta = read_meta(p)
            meta["dn"] = tifffile.imread(p).astype(np.float32)
            r = to_reflectance(meta)
            if r is None:
                return None
            W = self.warps.get(b)
            if W is not None and not np.allclose(W, np.eye(3)):
                r = cv2.warpPerspective(r, W, (r.shape[1], r.shape[0]),
                                        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                        borderMode=cv2.BORDER_CONSTANT,
                                        borderValue=float("nan"))
            out.append(r)
        a = np.stack(out).astype(np.float32)
        a[:, ~self.valid_mask(a.shape[1:])] = np.nan     # 사각형 crop 대신 화소별 NaN
        return a

    def describe(self):
        sh = {b: (round(float(w[0, 2]), 1), round(float(w[1, 2]), 1))
              for b, w in self.warps.items()}
        return {"reflect": "v1 (BandSensitivity · 비네팅 생략 · GLOBAL_SCALE 1e-5)",
                "align": "Green 기준 위상상관+ECC", "crop": "없음 (화소별 NaN)",
                "shift_px": sh, "mode": self.mode}
