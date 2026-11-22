# -*- coding: utf-8 -*-
"""Parrot Sequoia 4밴드 원본 → 서비스(greenalgae)가 읽는 MicaSense 형식 5밴드 원본.

왜 이렇게 하나
    서비스 코드를 고치지 않고 그대로 돌려야 "기존 서비스 검증"이 된다. 그래서 서비스가
    읽는 입력 형식(`<root>/<YYYYMMDD>/{Blue,Green,Red,Rededge,Nir}/IMG_NNNN_{1..5}.tif`
    + MicaSense XMP)을 Sequoia 쪽에서 맞춰 준다.

한 캡처마다 하는 일
    1. 반사율(상대)  ρ_b = I_b / E_b
       I = f²·(p − B) / (v·(A·t·ISO + C))         Parrot SEQ-AN-01 (A,B,C = SensorModel)
           v = Σ c_nm xⁿ yᵐ, x=col/W, y=row/H     Parrot SEQ-AN-02 (VignettingPolynomial2D)
           ⚠ v 를 B 를 뺀 신호에만 곱한 것은 판단이다(비네팅은 광학이라 흑레벨에 안 걸린다).
       E = CH0 / IrradianceSensitivities[0]      일조센서(Sunshine+) — 캡처 직전 기록들의 중앙값
           (gain index·적분시간은 비행 내내 1·100ms 로 고정임을 확인하고 쓴다 — 아니면 중단)
    2. 어안 → 핀홀  (Pix4D 어안 모형: θ=(2/π)atan(r), ρ=Σp_iθ^i, 아핀 C,D,E,F, 주점 mm×해상도)
    3. 밴드 정합   RED·REG·NIR → GRE (비행당 ECC 아핀 중앙값, 질감 상위 캡처로 추정)
    4. Blue 예측   2022 MicaSense v1 화소로 맞춘 회귀식(blue_ablation.json) — 다른 밴드가 v1
                   규모에 놓인 뒤 계산한다
    5. 쓰기        원본 TIFF 를 복사해 화소만 덮고, XMP 를 MicaSense 형식으로 바꾼다.
                   EXIF·GPS 는 원본 그대로. 밴드끼리 SubsecTime 을 GRE 값으로 맞춘다
                   (서비스가 촬영시각 완전일치로 캡처를 묶는다).

밴드별 K (상대 반사율 → v1 규모) 는 `k_bands.json` 에 둔다. 값은 BandSensitivity 에만 들어가므로
K 를 바꾸면 XMP 와 Blue 만 다시 쓰면 된다(`--rewrite-k`). 값의 근거는 그 파일에 적는다.

    python src/sequoia/convert.py <비행 폴더> --out <루트> --date 20261007 [--limit N]
"""
from __future__ import annotations

import argparse
import base64
import glob
import json
import os
import re
import shutil
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

SEQ_BANDS = ["GRE", "RED", "REG", "NIR"]
# 서비스 쪽 이름 · 폴더 · 파일 끝숫자 (greenalgae/reflect/v1.py SUFFIX_TO_BAND 와 같아야 한다)
OUT = {"Blue": ("Blue", "1", 475.0), "GRE": ("Green", "2", 560.0), "RED": ("Red", "3", 668.0),
       "NIR": ("Nir", "4", 840.0), "REG": ("Rededge", "5", 717.0)}
BAND_NAME = {"Blue": "Blue", "GRE": "Green", "RED": "Red", "REG": "Red edge", "NIR": "NIR"}
PITCH_MM = 0.00375          # 서비스가 쓰는 화소 피치 (Sequoia FocalPlaneResolution 과 같다: 266.67 px/mm)
DN_SCALE = 20000.0          # 상대반사율 1.0 → DN 20000 (uint16)
SAT_DN = 65472              # 원본 포화값 = 10비트 최대 1023 × 64 (2026100710·15 원본 최대값 실측)
GLOBAL_SCALE = 1e-5         # greenalgae/reflect/v1.py 와 같다


# ────────────────────────── 메타 ──────────────────────────
def _xmp(pg):
    v = pg.tags["XMP"].value
    return v.decode("utf-8", "ignore") if isinstance(v, bytes) else str(v)


def _attr(x, k):
    m = re.search(r'Camera:%s="([^"]*)"' % k, x)
    return m.group(1) if m else None


def _seq(x, k):
    m = re.search(r"<Camera:%s>\s*<rdf:Seq>\s*<rdf:li>([^<]*)</" % k, x, re.S)
    return m.group(1) if m else None


def _nums(s):
    return [float(v) for v in s.split(",")]


def _rat(v):
    return v[0] / v[1] if isinstance(v, tuple) else float(v)


def read_meta(path):
    import tifffile
    with tifffile.TiffFile(path) as t:
        pg = t.pages[0]
        x = _xmp(pg)
        ex = pg.tags["ExifTag"].value
        shape = pg.shape
    m = re.search(r"<Camera:IrradianceList>\s*([A-Za-z0-9+/=\s]+)</", x, re.S)
    raw = base64.b64decode(re.sub(r"\s", "", m.group(1)))
    recs = [struct.unpack("<QHHHHfff", raw[i:i + 28]) for i in range(0, len(raw) - 27, 28)]
    names = [int(v) for v in _seq(x, "VignettingPolynomial2DName").split(",")]
    return dict(
        path=path, shape=shape,
        A=_nums(_seq(x, "SensorModel")),
        vig_nm=list(zip(names[0::2], names[1::2])),
        vig_c=_nums(_seq(x, "VignettingPolynomial2D")),
        fish_poly=_nums(_attr(x, "FisheyePolynomial")),
        fish_aff=_nums(_attr(x, "FisheyeAffineMatrix")),
        pp_mm=_nums(_attr(x, "PrincipalPoint")),
        res=_rat(ex["FocalPlaneXResolution"]),           # px/mm (단위 4 = mm)
        f_mm=_rat(ex["FocalLength"]),
        te=_rat(ex["ExposureTime"]), iso=float(ex.get("ISOSpeedRatings", 100)),
        fnum=_rat(ex["FNumber"]),
        dto=ex["DateTimeOriginal"], subsec=str(ex.get("SubsecTime", "")),
        irr=recs, irr_sens=_nums(_attr(x, "IrradianceSensitivities")),
        band=_seq(x, "BandName"),
    )


# ────────────────────────── 방사 ──────────────────────────
_VIG = {}


def vignetting(meta):
    key = (tuple(meta["vig_c"]), meta["shape"])
    if key not in _VIG:
        H, W = meta["shape"]
        y, x = np.mgrid[0:H, 0:W].astype(np.float64)
        x /= W
        y /= H
        v = np.zeros((H, W))
        for (n, mm), c in zip(meta["vig_nm"], meta["vig_c"]):
            v += c * x ** n * y ** mm
        _VIG[key] = v.astype(np.float32)
    return _VIG[key]


def sun_irradiance(meta):
    """일조센서 E (상대). 촬영 직전 기록들의 CH0 중앙값 ÷ 감도. gain·적분시간 고정을 확인한다."""
    recs = meta["irr"]
    gi = {r[3] for r in recs}
    ti = {r[4] for r in recs}
    if gi != {1} or ti != {100}:
        raise ValueError("일조센서 gain/적분시간이 1·100 이 아니다: %s %s — 이득표 없이 못 푼다" % (gi, ti))
    ch0 = float(np.median([r[1] for r in recs]))
    return ch0 / meta["irr_sens"][0]


def relative_reflectance(dn, meta):
    A, B, C = meta["A"]
    v = vignetting(meta)
    I = meta["fnum"] ** 2 * (dn.astype(np.float32) - B) / (v * (A * meta["te"] * meta["iso"] + C))
    return I / sun_irradiance(meta)


# ────────────────────────── 어안 → 핀홀 ──────────────────────────
_MAPS = {}


def target_camera(meta):
    """출력 핀홀: f = 2·C/π (Pix4D 어안 모형의 초점), 주점 = 영상 중심."""
    H, W = meta["shape"]
    f = 2.0 * meta["fish_aff"][0] / np.pi
    return f, (W - 1) / 2.0, (H - 1) / 2.0


def undistort_maps(meta, origin="top"):
    key = (tuple(meta["fish_poly"]), tuple(meta["fish_aff"]), tuple(meta["pp_mm"]), origin)
    if key in _MAPS:
        return _MAPS[key]
    H, W = meta["shape"]
    f, cxt, cyt = target_camera(meta)
    cx = meta["pp_mm"][0] * meta["res"]
    cy = meta["pp_mm"][1] * meta["res"]
    if origin == "bottom":
        cy = H - cy
    u, v = np.meshgrid(np.arange(W, dtype=np.float64), np.arange(H, dtype=np.float64))
    X, Y = (u - cxt) / f, (v - cyt) / f
    r = np.hypot(X, Y)
    th = (2.0 / np.pi) * np.arctan(r)
    p = meta["fish_poly"]
    rho = sum(c * th ** i for i, c in enumerate(p))
    s = np.where(r > 1e-12, rho / np.maximum(r, 1e-12), p[1] * (2.0 / np.pi) if len(p) > 1 else 0.0)
    xh, yh = s * X, s * Y
    Cc, D, E, F = meta["fish_aff"]
    mx = (Cc * xh + D * yh + cx).astype(np.float32)
    my = (E * xh + F * yh + cy).astype(np.float32)
    _MAPS[key] = (mx, my)
    return mx, my


def undistort(img, meta, origin="top"):
    import cv2
    mx, my = undistort_maps(meta, origin)
    return cv2.remap(img.astype(np.float32), mx, my, cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=np.nan)


# ────────────────────────── 밴드 정합 ──────────────────────────
def _edge(a):
    import cv2
    a = np.nan_to_num(a, nan=float(np.nanmedian(a)))
    lo, hi = np.percentile(a, 1), np.percentile(a, 99)
    a = np.clip((a - lo) / (hi - lo + 1e-9), 0, 1).astype(np.float32)
    gx = cv2.Sobel(a, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(a, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.GaussianBlur(np.hypot(gx, gy), (0, 0), 1.5)


def ecc_affine(ref, mov):
    """mov 를 ref 에 맞추는 2×3 아핀 (cv2 규약: warpAffine(mov, M, WARP_INVERSE_MAP))."""
    import cv2
    M = np.eye(2, 3, dtype=np.float32)
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    cc, M = cv2.findTransformECC(_edge(ref), _edge(mov), M, cv2.MOTION_AFFINE, crit, None, 5)
    return M, float(cc)


def apply_affine(img, M):
    import cv2
    H, W = img.shape
    return cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=np.nan)


# ────────────────────────── Blue ──────────────────────────
def blue_from(v1, coef, how="lin"):
    """v1 규모 [G,R,RE,NIR] (4,H,W) → Blue. 회귀식은 src/analysis/blue_ablation.py 와 같다."""
    G, R, RE, N = v1
    one = np.ones_like(G)
    if how == "lin":
        A = [one, G, R, RE, N]
    elif how == "poly2":
        b = [G, R, RE, N]
        A = [one] + b + [b[i] * b[j] for i in range(4) for j in range(i, 4)]
    else:
        raise ValueError(how)
    w = np.asarray(coef[how], np.float64)
    out = sum(wi * ai for wi, ai in zip(w, A))
    lo, hi = coef["_range"]
    return np.clip(out, lo, hi).astype(np.float32)


# ────────────────────────── 쓰기 ──────────────────────────
XMP_TMPL = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:Camera="http://pix4d.com/camera/1.0/" xmlns:DLS="http://micasense.com/DLS/1.0/" xmlns:Seq="urn:kwater:sequoia-convert">
<Camera:BandName><rdf:Seq><rdf:li>{band}</rdf:li></rdf:Seq></Camera:BandName>
<Camera:CentralWavelength><rdf:Seq><rdf:li>{wl}</rdf:li></rdf:Seq></Camera:CentralWavelength>
<Camera:BandSensitivity>{sens!r}</Camera:BandSensitivity>
<DLS:SpectralIrradiance>1.0</DLS:SpectralIrradiance>
<Camera:PerspectiveFocalLength>{f_mm!r}</Camera:PerspectiveFocalLength>
<Camera:PerspectiveFocalLengthUnits>mm</Camera:PerspectiveFocalLengthUnits>
<Camera:PrincipalPoint>{pp}</Camera:PrincipalPoint>
<Camera:PerspectiveDistortion><rdf:Seq><rdf:li>0</rdf:li><rdf:li>0</rdf:li><rdf:li>0</rdf:li><rdf:li>0</rdf:li><rdf:li>0</rdf:li></rdf:Seq></Camera:PerspectiveDistortion>
<Seq:Source>{src}</Seq:Source>
<Seq:Note>{note}</Seq:Note>
</rdf:Description></rdf:RDF></x:xmpmeta>"""


def write_frame(src, dst, img, sens, band, wl, cam, subsec, note):
    """src 원본을 dst 로 복사 → 화소·XMP·BlackLevel·SubsecTime 교체. EXIF·GPS 는 원본 그대로."""
    import tifffile
    shutil.copyfile(src, dst)
    mm = tifffile.memmap(dst, mode="r+")
    mm[:] = img
    mm.flush()
    del mm
    f_px, cx, cy = cam
    xmp = XMP_TMPL.format(band=band, wl=wl, sens=float(sens), f_mm=float(f_px * PITCH_MM),
                          pp="%.6f,%.6f" % (cx * PITCH_MM, cy * PITCH_MM),
                          src=os.path.basename(src), note=note).encode("utf-8")
    with tifffile.TiffFile(dst, mode="r+b") as t:
        tags = t.pages[0].tags
        tags["XMP"].overwrite(xmp)
        if "BlackLevel" in tags:
            tags["BlackLevel"].overwrite((0,) * len(tags["BlackLevel"].value))
    if subsec:
        _patch_subsec(dst, subsec)


def _patch_subsec(path, subsec):
    """EXIF SubsecTime·SubsecTimeOriginal 문자열을 같은 길이의 다른 값으로 바꾼다 (헤더 영역만)."""
    import tifffile
    with tifffile.TiffFile(path) as t:
        ex = t.pages[0].tags["ExifTag"].value
        data_end = t.pages[0].dataoffsets[0] + t.pages[0].databytecounts[0]
    olds = {ex.get("SubsecTime"), ex.get("SubsecTimeOriginal")} - {None, subsec}
    if not olds:
        return
    with open(path, "r+b") as fp:
        fp.seek(data_end)
        head = bytearray(fp.read())
        for o in olds:
            if len(o) != len(subsec):
                raise ValueError("SubsecTime 길이가 다르다: %r → %r" % (o, subsec))
            ob, nb = o.encode() + b"\0", subsec.encode() + b"\0"
            if head.count(ob) < 1:
                raise ValueError("SubsecTime 바이트를 못 찾았다: %r" % o)
            head = head.replace(ob, nb)
        fp.seek(data_end)
        fp.write(head)
    with tifffile.TiffFile(path) as t:
        ex = t.pages[0].tags["ExifTag"].value
    assert ex.get("SubsecTime") == subsec, (path, ex.get("SubsecTime"), subsec)


# ────────────────────────── 비행 ──────────────────────────
def scan(flight_dir):
    caps = {}
    for p in glob.glob(os.path.join(flight_dir, "*.TIF")) + glob.glob(os.path.join(flight_dir, "*.tif")):
        m = re.search(r"IMG_\d{6}_\d{6}_(\d{4})_(GRE|RED|REG|NIR)\.TIF$", os.path.basename(p), re.I)
        if m:
            caps.setdefault(m.group(1), {})[m.group(2).upper()] = p
    full = {k: v for k, v in caps.items() if set(v) == set(SEQ_BANDS)}
    return dict(sorted(full.items())), len(caps) - len(full)


def load_capture(paths, origin, sat_nan=False):
    """sat_nan=True 면 포화 화소(원본 DN ≥ SAT_DN)를 NaN 으로 둔다 → 변환본에서 DN 0 → 서비스 합성기가 버린다
    (maptool/ortho.py: 한 밴드라도 값 ≤ 0 이면 그 화소를 안 쓴다). 펴기·정합의 선형보간이 NaN 을 1화소 번지게 해
    경계도 함께 빠진다. 밴드 정합 추정(estimate_warps)은 원래 영상 그대로 쓴다."""
    import tifffile
    out, metas = {}, {}
    for b in SEQ_BANDS:
        mt = read_meta(paths[b])
        dn = tifffile.imread(paths[b])
        r = relative_reflectance(dn, mt)
        if sat_nan:
            sat = dn >= SAT_DN
            mt["sat_frac"] = float(sat.mean())
            r = np.where(sat, np.nan, r)
        out[b] = undistort(r, mt, origin)
        metas[b] = mt
    return out, metas


def estimate_warps(caps, keys, origin, n=8, log=print):
    """질감 상위 캡처 n 개에서 RED·REG·NIR → GRE 아핀을 재고 원소별 중앙값을 쓴다."""
    pool = keys[len(keys) // 10: len(keys) - len(keys) // 10: max(1, len(keys) // 60)]
    scored = []
    for k in pool:
        r, _ = load_capture(caps[k], origin)
        g = np.nan_to_num(r["GRE"])
        scored.append((float(np.std(_edge(g))), k, r))
    scored.sort(key=lambda t: -t[0])
    Ms = {b: [] for b in ("RED", "REG", "NIR")}
    ccs = {b: [] for b in Ms}
    for _, k, r in scored[:n]:
        for b in Ms:
            try:
                M, cc = ecc_affine(r["GRE"], r[b])
                Ms[b].append(M)
                ccs[b].append(cc)
            except Exception as e:                         # ECC 수렴 실패는 그 캡처만 뺀다
                log("  [정합 실패] %s %s: %s" % (k, b, e))
    warps = {}
    for b in Ms:
        if not Ms[b]:
            raise SystemExit("밴드 정합 실패: %s" % b)
        A = np.stack(Ms[b])
        warps[b] = dict(M=np.median(A, 0).tolist(), n=len(Ms[b]),
                        cc_median=float(np.median(ccs[b])),
                        shift_spread_px=float(np.median(np.abs(A[:, :, 2] - np.median(A[:, :, 2], 0)))))
        log("  %s → GRE  이동 (%+.1f, %+.1f) px  ECC %.3f  n=%d"
            % (b, warps[b]["M"][0][2], warps[b]["M"][1][2], warps[b]["cc_median"], warps[b]["n"]))
    return warps


def apply_band_map(r, bmap):
    """Sequoia REG(735)·NIR(790) → MicaSense RedEdge(717)·NIR(842) 상당 (fit_band_map.py 의 식).
    입력은 상대반사율 비 log(G/R), log(REG/R), log(NIR/R). 물(NDWI(G,NIR) > 0)·육지 식을 따로 쓴다."""
    R = r["RED"]
    with np.errstate(divide="ignore", invalid="ignore"):
        X = np.stack([np.ones_like(R), np.log(r["GRE"] / R), np.log(r["REG"] / R), np.log(r["NIR"] / R)])
        water = (r["GRE"] - r["NIR"]) / (r["GRE"] + r["NIR"]) > 0
        out = {}
        for t, b in (("RE717", "REG"), ("NIR842", "NIR")):
            cw = np.asarray(bmap["coef"]["water"][t])[:, None, None]
            cl = np.asarray(bmap["coef"]["land"][t])[:, None, None]
            out[b] = R * np.exp(np.where(water, (X * cw).sum(0), (X * cl).sum(0)))
    r["REG"], r["NIR"] = out["REG"].astype(np.float32), out["NIR"].astype(np.float32)
    return r


def convert(flight_dir, out_root, date, k_path, blue_coef_path, origin="top",
            limit=0, blue_how="lin", log=print, band_map=None):
    caps, partial = scan(flight_dir)
    keys = list(caps)
    if limit:
        keys = keys[:limit]
    log("[캡처] 4밴드 완전 %d개 (불완전 %d개 제외)%s" % (len(caps), partial,
                                                  " · 앞 %d개만" % limit if limit else ""))
    K = json.load(open(k_path, encoding="utf-8"))
    kb = {b: float(K["k"][b]) for b in SEQ_BANDS}
    coef = json.load(open(blue_coef_path, encoding="utf-8"))["coef"]
    bmap = json.load(open(band_map, encoding="utf-8")) if band_map else None
    if bmap:
        log("[밴드 변환] REG 735→717 · NIR 790→842 (%s, 학습 제외 %s)" % (os.path.basename(band_map), bmap.get("excluded")))

    day = os.path.join(out_root, date)
    for name in ("Blue", "Green", "Red", "Rededge", "Nir"):
        os.makedirs(os.path.join(day, name), exist_ok=True)

    t0 = time.time()
    warps = estimate_warps(caps, list(caps), origin, log=log)
    log("  정합 추정 %.0fs" % (time.time() - t0))
    manifest = dict(source=os.path.abspath(flight_dir), date=date, origin=origin, k=K,
                    blue=dict(how=blue_how, coef=os.path.abspath(blue_coef_path)),
                    band_map=os.path.abspath(band_map) if band_map else None,
                    warps=warps, dn_scale=DN_SCALE, sat_dn=SAT_DN, frames={})
    ok = 0
    sat_log = []
    for i, k in enumerate(keys, 1):
        try:
            r, metas = load_capture(caps[k], origin, sat_nan=True)
            sat_log.append([metas[b]["sat_frac"] for b in SEQ_BANDS])
            for b in ("RED", "REG", "NIR"):
                r[b] = apply_affine(r[b], np.asarray(warps[b]["M"], np.float32))
            if bmap is not None:
                r = apply_band_map(r, bmap)
            valid = np.all([np.isfinite(r[b]) & (r[b] > 0) for b in SEQ_BANDS], 0)
            v1 = np.stack([r[b] * kb[b] for b in ("GRE", "RED", "REG", "NIR")])
            blue = blue_from(np.nan_to_num(v1), coef, blue_how)
            cam = target_camera(metas["GRE"])
            subsec = metas["GRE"]["subsec"]
            name = "IMG_%s" % k
            for b in ["Blue"] + SEQ_BANDS:
                folder, suf, wl = OUT[b]
                src = caps[k]["GRE" if b == "Blue" else b]
                te_iso = metas["GRE" if b == "Blue" else b]
                g = te_iso["iso"] / 100.0
                if b == "Blue":
                    val, kk = blue, 1.0                    # 이미 v1 규모
                else:
                    val, kk = r[b], kb[b]
                dn = np.where(valid, np.clip(np.round(val * DN_SCALE), 1, 65535), 0).astype(np.uint16)
                # v1: ρ = sens/g · DN / te / E · 1e-5  (E=1, BlackLevel=0) → ρ = kk · DN / DN_SCALE
                sens = kk * te_iso["te"] * g / (DN_SCALE * GLOBAL_SCALE)
                write_frame(src, os.path.join(day, folder, "%s_%s.tif" % (name, suf)), dn, sens,
                            BAND_NAME[b], wl, cam, subsec,
                            "sequoia-convert K=%s blue=%s" % (K.get("version", "?"), blue_how))
            manifest["frames"][name] = {b: os.path.basename(caps[k][b]) for b in SEQ_BANDS}
            ok += 1
        except Exception as e:
            log("  [건너뜀] %s: %s" % (k, e))
        if i % 50 == 0 or i == len(keys):
            log("  [%d/%d] %.0fs" % (i, len(keys), time.time() - t0))
    if sat_log:
        S = np.asarray(sat_log)
        manifest["saturation"] = {b: dict(mean=float(S[:, j].mean()), max=float(S[:, j].max()),
                                          frames_with=float((S[:, j] > 0).mean()))
                                  for j, b in enumerate(SEQ_BANDS)}
        log("  포화 화소(빼고 씀) 평균 " + " ".join("%s %.3f%%" % (b, 100 * S[:, j].mean())
                                            for j, b in enumerate(SEQ_BANDS)))
    with open(os.path.join(day, "_sequoia_convert.json"), "w", encoding="utf-8") as fp:
        json.dump(manifest, fp, ensure_ascii=False, indent=1)
    log("[완료] %d캡처 → %s" % (ok, day))
    return ok


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Sequoia 4밴드 → 서비스용 MicaSense 형식 5밴드")
    ap.add_argument("flight", help="Sequoia 비행 폴더 (_..._IMG_yymmdd_hhmmss_NNNN_{GRE,RED,REG,NIR}.TIF)")
    ap.add_argument("--out", required=True, help="출력 루트 (<out>/<date>/{Blue,...})")
    ap.add_argument("--date", required=True, help="서비스용 날짜 키 YYYYMMDD")
    ap.add_argument("--k", default=os.path.join(HERE, "k_bands.json"))
    ap.add_argument("--blue-coef", default=os.path.join(ROOT, "data", "03_derived", "blue_ablation_2022",
                                                        "blue_ablation.json"))
    ap.add_argument("--blue", default="lin", choices=["lin", "poly2"])
    ap.add_argument("--origin", default="top", choices=["top", "bottom"], help="주점 원점 규약")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--band-map", help="REG 735→717·NIR 790→842 변환식 (fit_band_map.py 출력). 없으면 Sequoia 값 그대로")
    a = ap.parse_args()
    convert(a.flight, a.out, a.date, a.k, a.blue_coef, a.origin, a.limit, a.blue, band_map=a.band_map)


if __name__ == "__main__":
    main()
