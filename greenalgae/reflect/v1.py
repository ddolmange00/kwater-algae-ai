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

import glob
import json
import os
import re

import numpy as np

# ── v1 상수 (greenalgae/learn/make_algae_labels.py) ────────────────────
BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]
FOLDERS = {"Blue": "Blue", "Green": "Green", "Red": "Red",
           "RedEdge": "Rededge", "NIR": "Nir"}
ALIGN_REF = "Green"
ALIGN_NCALIB = 8            # 워프를 추정할 캡처 수 (질감 상위)
ALIGN_MAX_SHIFT = 60        # 물리적으로 가능한 렌즈 오프셋 상한(px)
FLIGHT_SPAN_SEC = 6 * 3600.0  # 본체(중앙값 시각)에서 이만큼 넘게 떨어진 캡처는 다른 날 잔여로 본다 (capture.py 와 같다)
GLOBAL_SCALE = 1e-5         # 상대반사율 → 0~1 근처. 모든 밴드 동일 → NDCI/NDWI 불변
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


def _ts_sec(ts):
    """"YYYY:MM:DD HH:MM:SS.sub" → 초. 못 읽으면 None (capture._sec 와 같은 규칙)."""
    m = re.match(r"(\d{4}):(\d+):(\d+) (\d+):(\d+):(\d+)\.?(\d*)", str(ts))
    if not m:
        return None
    day = int(m.group(1)) * 10000 + int(m.group(2)) * 100 + int(m.group(3))
    s = int(m.group(4)) * 3600 + int(m.group(5)) * 60 + int(m.group(6)) + float("0." + (m.group(7) or "0"))
    return day * 86400.0 + s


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
    if b["E"] in (None, 0) or b["sens"] in (None, 0):
        return None
    g = b["iso"] / 100.0
    L = (b["sens"] / g) * (b["dn"] - b["bl"]) / b["te"]
    return (L / b["E"]) * GLOBAL_SCALE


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

        # 시각이 본체(중앙값)에서 멀리 떨어진 캡처(다른 해 잔여 · 시계 오류)만 뺀다.
        #
        # 예전에는 촬영 공백 120 s 로 덩어리를 나눠 가장 긴 것만 남겼다. 정상 비행에도
        # 공백이 있어(20220812: 433 s · 250 s) 자세가 풀린 218장 중 79장이 굽기에서 조용히
        # 빠졌다 — 합성기는 read() 가 None 을 주면 그 프레임을 말없이 건너뛴다. 지상
        # 반사판은 자세(poses.npz)가 없어 굽기에 들어오지 않으므로 여기서 거를 이유가 없다
        # (capture.list_flight_frames 가 고도로 거른다). 폴더 날짜와 견주지 않는 이유는
        # capture.list_flight_frames 머리말 — 시계가 날짜째 틀린 비행이 있다. 2026-09-06.
        secs = {k: _ts_sec(k) for k in groups}
        have = [v for v in secs.values() if v is not None]
        t_med = float(np.median(have)) if have else None
        index, skew = {}, 0
        for key, bands in groups.items():
            t = secs[key]
            if t is not None and t_med is not None and abs(t - t_med) > FLIGHT_SPAN_SEC:
                skew += 1
                continue
            num = nums[key]
            name = num.get(ALIGN_REF) or sorted(num.values())[0]
            index[name] = bands
        if self.verbose and skew:
            print(f"[reflect] 시각이 동떨어진 캡처 {skew}개 제외 (다른 해 잔여 · 시계 오류)")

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
