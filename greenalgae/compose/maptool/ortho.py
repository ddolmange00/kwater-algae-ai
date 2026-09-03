# -*- coding: utf-8 -*-
"""투영·수면평면·합성 — ODM 의 메쉬/텍스처/직교보정을 대체한다.

    dataset → opensfm → [openmvs → filterpoints → meshing → texturing
                         → georeferencing → dem → orthophoto]
                        └────────── 이 구간을 이 파일이 대신한다 ──────────┘

핵심 셋 (전부 실측으로 정해졌다)
================================
① **수면 = 수평 평면.** 메쉬를 안 만든다.
   호소라 실제로 맞고, 무특징 수면에서 메쉬가 틀어지는 ODM 의 실패 모드가 소멸한다.
   실측: ODM 이 종횡비 1.67 로 버린 20221021 을 우리는 정상 산출(피복 55.5% vs 30.0%).

② **평면 높이는 물 화소 NCC 로 자동.** 외부 수위 자료가 필요 없다.
   프레임을 **두 장씩 짝지어** 겹침의 정규화 상호상관이 최대인 높이를 고른다.
   ⚠ "겹침 불일치 최소"·"선명도 최대" 로는 안 된다 — 높이가 바뀌면 발자국 크기가 달라져
     **기여 프레임 수·배율**이 같이 변해 단조 증감만 나온다(실측으로 두 번 실패).
   ⚠ 물 화소로만 맞춰야 한다 — 육지가 섞이면 육지 표고로 끌린다
     (20221021: 130m → 물만 쓰니 99.5m, 물리 추정 101.5m 와 일치).

③ **물은 평균, 육지는 최선 뷰.**
   물: 겹침이 자산이다 — 7장 평균이면 잡음 1/√7.
   육지: 평면 가정이 깨져 평균하면 **이중상**이 생긴다(실측: 반도·나무가 두 겹).
"""
from __future__ import annotations

import sys as _sys      # cp949 콘솔에서 유니코드 출력에 죽지 않게 (실측: ✅ 하나로 12일치 처리가 실패)
if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import time

import os

import numpy as np

UTM = "EPSG:32652"


# ══════════════════════════════════════════════════════════════════════
# 연산 장치 — 워프 커널만 GPU 로 (2026-08-27)
# ══════════════════════════════════════════════════════════════════════
# 합성 한 촬영일 552초의 거의 전부가 아래 커널 셋을 지난다.
#     수면평면 NCC 130s · 판정 합성 93s · 정제 64s · 보기용 RGB 256s
# 셋 다 화소별 사칙연산과 gather 라 GPU 가 잘 하는 모양이고, 실측 2.6~21.8배다
# (타일이 클수록 이득이 크다 — 0.5 m 격자에서 21.8배).
#
# 규약은 그대로 둔다 — **넘파이를 받아 넘파이를 돌려준다.** 부르는 쪽
# (mosaic · rgbview · find_water_plane)은 한 줄도 안 고쳤다. 호출마다 올리고
# 내리는 비용을 포함해서 잰 값이 위 배수다.
#
#     ALGAE_GPU=0  으로 끄면 예전 넘파이 경로 그대로 돈다.
_DEV = None


def device():
    """쓸 수 있으면 cuda 를, 아니면 None (넘파이 경로)."""
    global _DEV
    if _DEV is None:
        if os.environ.get("ALGAE_GPU", "1") == "0":
            _DEV = False
        else:
            try:
                import torch
                _DEV = torch.device("cuda") if torch.cuda.is_available() else False
            except Exception:
                _DEV = False
    return _DEV or None


# ══════════════════════════════════════════════════════════════════════
# 좌표
# ══════════════════════════════════════════════════════════════════════
def enu_to_utm_affine(lat0, lon0):
    """국소 ENU(m) → UTM52N(m) 아핀.

    단순 평행이동은 안 된다 — 자오선 수렴각(여기서 약 −0.9°) 때문에 1km 당 15m 틀어진다.
    표본점으로 아핀을 적합하면 2km 범위에서 잔차가 mm 급이다(실측 7.1mm).
    """
    import pyproj
    geod = pyproj.Geod(ellps="WGS84")
    fwd = pyproj.Transformer.from_crs("EPSG:4326", UTM, always_xy=True)
    e, n, X, Y = [], [], [], []
    for dx in (-1500, -500, 500, 1500):
        for dy in (-1500, -500, 500, 1500):
            lon, lat, _ = geod.fwd(lon0, lat0, float(np.degrees(np.arctan2(dx, dy))),
                                   float(np.hypot(dx, dy)))
            x, y = fwd.transform(lon, lat)
            e.append(dx); n.append(dy); X.append(x); Y.append(y)
    A = np.stack([e, n, np.ones(len(e))], 1)
    cx, *_ = np.linalg.lstsq(A, np.asarray(X), rcond=None)
    cy, *_ = np.linalg.lstsq(A, np.asarray(Y), rcond=None)
    res = float(np.hypot(A @ cx - np.asarray(X), A @ cy - np.asarray(Y)).max())
    return np.stack([cx, cy]), res


def affine_of(M, e0, n1, res):
    """ENU 격자 원점 → rasterio Affine (UTM)."""
    from rasterio.transform import Affine
    return Affine(M[0, 0] * res, -M[0, 1] * res, M[0, 0] * e0 + M[0, 1] * n1 + M[0, 2],
                  M[1, 0] * res, -M[1, 1] * res, M[1, 0] * e0 + M[1, 1] * n1 + M[1, 2])


# ══════════════════════════════════════════════════════════════════════
# 투영
# ══════════════════════════════════════════════════════════════════════
def project(Xe, Yn, z, R, C, cam):
    """ENU 지상점 → 화소 (u, v) · 유효 · 시선 천정각 코사인."""
    dev = device()
    if dev is not None:
        return _project_gpu(Xe, Yn, z, R, C, cam, dev)
    P = np.stack([Xe - C[0], Yn - C[1], np.full_like(Xe, z - C[2])], -1)
    pc = P @ R.T
    zc = pc[..., 2]
    ok = zc > 1e-6
    zs = np.where(ok, zc, 1.0)
    xn, yn = pc[..., 0] / zs, pc[..., 1] / zs
    r2 = xn * xn + yn * yn
    d = 1.0 + cam["k1"] * r2 + cam["k2"] * r2 * r2
    s = cam["focal"] * max(cam["width"], cam["height"])
    u = xn * d * s + (cam["width"] - 1) * 0.5
    v = yn * d * s + (cam["height"] - 1) * 0.5
    cosang = np.where(ok, zc / np.maximum(np.linalg.norm(pc, axis=-1), 1e-9), 0.0)
    return u, v, ok, cosang


def bilinear(img, u, v):
    dev = device()
    if dev is not None:
        return _bilinear_gpu(img, u, v, dev)
    h, w = img.shape
    u0 = np.floor(u).astype(np.int32); v0 = np.floor(v).astype(np.int32)
    ok = (u0 >= 0) & (v0 >= 0) & (u0 < w - 1) & (v0 < h - 1)
    uc = np.clip(u0, 0, w - 2); vc = np.clip(v0, 0, h - 2)
    fu = (u - uc).astype(np.float32); fv = (v - vc).astype(np.float32)
    a = img[vc, uc]; b = img[vc, uc + 1]; c = img[vc + 1, uc]; d = img[vc + 1, uc + 1]
    return (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv, ok


def weight(u, v, w, h, cosang, frac=0.12, npow=4):
    """가장자리 페더 × cos^n(시선각). 가장자리와 비스듬한 뷰를 죽인다."""
    dev = device()
    if dev is not None:
        return _weight_gpu(u, v, w, h, cosang, frac, npow, dev)
    fx = np.clip(np.minimum(u, w - 1 - u) / max(w * frac, 1e-6), 0, 1)
    fy = np.clip(np.minimum(v, h - 1 - v) / max(h * frac, 1e-6), 0, 1)
    return (fx * fy * np.clip(cosang, 0, 1) ** npow).astype(np.float32)


# ── GPU 구현 — 위 셋과 **같은 식**이다. 식을 고칠 일이 있으면 양쪽을 같이 고칠 것.
def _t(x, dev, dtype=None):
    import torch
    return torch.as_tensor(np.ascontiguousarray(x), dtype=dtype, device=dev)


def _project_gpu(Xe, Yn, z, R, C, cam, dev):
    # 좌표는 **float64** 로 간다. float32 로 하면 u·v 가 5e-4 화소쯤 밀리고,
    # 그 작은 밀림이 겹침 평균을 지나면 물 화소 절반이 1e-3 NDCI 만큼 흔들린다
    # (2026-08-27 실측). FP64 가 이 GPU 에서 느리긴 해도 여기는 화소당 30여 번의
    # 사칙연산뿐이라 전체 시간에 안 잡힌다.
    import torch
    f32 = torch.float64
    xe, yn = _t(Xe, dev, f32), _t(Yn, dev, f32)
    P = torch.stack([xe - float(C[0]), yn - float(C[1]),
                     torch.full_like(xe, float(z - C[2]))], -1)
    pc = P @ _t(np.asarray(R).T, dev, f32)
    zc = pc[..., 2]
    ok = zc > 1e-6
    zs = torch.where(ok, zc, torch.ones_like(zc))
    xn, yn2 = pc[..., 0] / zs, pc[..., 1] / zs
    r2 = xn * xn + yn2 * yn2
    d = 1.0 + float(cam["k1"]) * r2 + float(cam["k2"]) * r2 * r2
    sc = float(cam["focal"]) * max(cam["width"], cam["height"])
    u = xn * d * sc + (cam["width"] - 1) * 0.5
    v = yn2 * d * sc + (cam["height"] - 1) * 0.5
    cosang = torch.where(ok, zc / pc.norm(dim=-1).clamp_min(1e-9),
                         torch.zeros_like(zc))
    return (u.cpu().numpy(), v.cpu().numpy(), ok.cpu().numpy(),
            cosang.cpu().numpy())


def _bilinear_gpu(img, u, v, dev):
    import torch
    h, w = img.shape
    im = _t(img, dev, torch.float32).reshape(-1)
    # 좌표는 넘파이 경로와 같은 float64 (윗 주석 참고)
    tu, tv = _t(u, dev, torch.float64), _t(v, dev, torch.float64)
    u0, v0 = tu.floor(), tv.floor()
    ok = (u0 >= 0) & (v0 >= 0) & (u0 < w - 1) & (v0 < h - 1)
    uc = u0.clamp(0, w - 2).to(torch.long)
    vc = v0.clamp(0, h - 2).to(torch.long)
    fu = (tu - uc).to(torch.float32)      # 넘파이 쪽도 여기서 float32 로 떨어뜨린다
    fv = (tv - vc).to(torch.float32)
    base = vc * w + uc
    a, b = im[base], im[base + 1]
    c, d = im[base + w], im[base + w + 1]
    out = (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv
    return out.cpu().numpy(), ok.cpu().numpy()


def _weight_gpu(u, v, w, h, cosang, frac, npow, dev):
    import torch
    tu, tv = _t(u, dev, torch.float64), _t(v, dev, torch.float64)
    tc = _t(cosang, dev, torch.float64)
    fx = (torch.minimum(tu, (w - 1) - tu) / max(w * frac, 1e-6)).clamp(0, 1)
    fy = (torch.minimum(tv, (h - 1) - tv) / max(h * frac, 1e-6)).clamp(0, 1)
    return (fx * fy * tc.clamp(0, 1) ** npow).cpu().numpy().astype(np.float32)


def footprint(shot, cam, z):
    """프레임이 평면 z 위에서 덮는 네 모서리 (ENU)."""
    Rw = shot["R"].T
    s = cam["focal"] * max(cam["width"], cam["height"])
    out = []
    for px, py in ((0, 0), (cam["width"] - 1, 0), (0, cam["height"] - 1),
                   (cam["width"] - 1, cam["height"] - 1)):
        d = Rw @ np.array([(px - (cam["width"] - 1) * .5) / s,
                           (py - (cam["height"] - 1) * .5) / s, 1.0])
        if abs(d[2]) < 1e-9:
            continue
        t = (z - shot["C"][2]) / d[2]
        if t > 0:
            out.append(shot["C"][:2] + t * d[:2])
    return np.asarray(out) if len(out) >= 3 else None


def bounds_of(shots, cam, z, names=None, pad=20.0):
    cs = [c for c in (footprint(shots[n], cam, z) for n in (names or shots)) if c is not None]
    if not cs:
        raise RuntimeError("평면과 만나는 프레임이 없다 — 수면 높이를 확인할 것")
    c = np.concatenate(cs)
    return c[:, 0].min() - pad, c[:, 1].min() - pad, c[:, 0].max() + pad, c[:, 1].max() + pad


# ══════════════════════════════════════════════════════════════════════
# 수면 평면 — 평면 스윕 스테레오
# ══════════════════════════════════════════════════════════════════════
def auto_plane_range(meta, shots):
    """촬영일마다 다른 수위에 맞춰 탐색 범위를 자동으로 잡는다.

    수면은 그 장면에서 **가장 낮고 넓은 면**이고, 점군 하위 분위수가 그 근처다.
    실측(20221021): 점군 p1 82.7 · p25 105.6 → 물 화소 NCC 가 고른 수면 99.5m.
    """
    zh = (meta or {}).get("z_hint") or {}
    p1, p25 = zh.get("p1"), zh.get("p25")
    if p1 is not None and p25 is not None and p25 > p1:
        return max(p1 - 15.0, 0.0), p25 + 20.0
    cz = float(np.median([s["C"][2] for s in shots.values()]))
    return cz - 450.0, cz - 300.0                 # 비행 AGL 300~450m 폴백


def _ncc(a, b, m):
    if m.sum() < 500:
        return np.nan
    x, y = a[m] - a[m].mean(), b[m] - b[m].mean()
    d = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * y).sum() / d) if d > 1e-12 else np.nan


def find_water_plane(reader, shots, cam, zs, res=0.4, npairs=18, gap=2, quiet=True):
    """짝지은 프레임의 NCC 가 최대인 높이. reader(name) → (주밴드, 물마스크)."""
    names = sorted(shots)
    zmid = float(np.median(zs))
    pairs, step = [], max(len(names) // (npairs * 2), 1)
    for i in range(0, len(names) - gap, step):
        a, b = names[i], names[i + gap]
        fa, fb = footprint(shots[a], cam, zmid), footprint(shots[b], cam, zmid)
        if fa is None or fb is None:
            continue
        e0 = max(fa[:, 0].min(), fb[:, 0].min()); e1 = min(fa[:, 0].max(), fb[:, 0].max())
        n0 = max(fa[:, 1].min(), fb[:, 1].min()); n1 = min(fa[:, 1].max(), fb[:, 1].max())
        if e1 - e0 > 60 and n1 - n0 > 60:
            pairs.append((a, b, (e0, n0, e1, n1)))
        if len(pairs) >= npairs:
            break
    if not pairs:
        return None, []

    cache = {}
    def img(nm):
        if nm not in cache:
            cache[nm] = reader(nm)
        return cache[nm]

    # ⚠ 짝 집합을 z 마다 다르게 두면 안 된다 — 짝 수가 바뀌면 평균 NCC 가 그것 때문에
    #   움직여 엉뚱한 z 를 고른다. **전 z 에서 성립한 짝만** 평균한다.
    tab = np.full((len(pairs), len(zs)), np.nan)
    marg = 40
    for pi, (a, b, (e0, n0, e1, n1)) in enumerate(pairs):
        ia, wa = img(a); ib, wb = img(b)
        if ia is None or ib is None:
            continue
        W = int((e1 - e0) / res); H = int((n1 - n0) / res)
        if W < 40 or H < 40:
            continue
        EE, NN = np.meshgrid(e0 + (np.arange(W) + .5) * res, n1 - (np.arange(H) + .5) * res)
        for zi, z in enumerate(zs):
            vs, ms = [], []
            for im, wm, nm in ((ia, wa, a), (ib, wb, b)):
                u, v, okp, _ = project(EE, NN, float(z), shots[nm]["R"], shots[nm]["C"], cam)
                val, oks = bilinear(im, u, v)
                ok = okp & oks & np.isfinite(val) & (val > 0)
                ok &= (u > marg) & (u < cam["width"] - 1 - marg)
                ok &= (v > marg) & (v < cam["height"] - 1 - marg)
                if wm is not None:                       # ★ 물 화소로만
                    wv, _ = bilinear(wm.astype(np.float32), u, v)
                    ok &= wv > 0.5
                vs.append(val); ms.append(ok)
            tab[pi, zi] = _ncc(vs[0], vs[1], ms[0] & ms[1])

    keep = np.isfinite(tab).all(axis=1)
    if keep.sum() < 3:
        keep = np.isfinite(tab).sum(axis=1) >= len(zs) * 0.8
    curve = []
    for zi, z in enumerate(zs):
        v = tab[keep, zi]; v = v[np.isfinite(v)]
        m = float(np.mean(v)) if v.size else np.nan
        curve.append((float(z), m))
        if not quiet:
            print(f"      z={z:7.1f}  NCC {m:.4f}", flush=True)
    ok = [c for c in curve if np.isfinite(c[1])]
    return (max(ok, key=lambda c: c[1])[0] if ok else None), curve


def solve_plane(reader, shots, cam, meta, rng=None, verbose=True):
    """2단계 탐색 — 성기게 훑어 봉우리를 찾고 그 주변을 0.5m 로 좁힌다.

    잔차가 곧 번짐이 된다: 평면이 Δz 틀리면 시선각 tan θ 만큼 어긋난 채 평균되고,
    그게 그대로 흐려짐으로 나타난다(실측: 29m 오차 → 6~13m 어긋남 → 심한 번짐).
    """
    lo, hi = rng if rng else auto_plane_range(meta, shots)
    st = max(round((hi - lo) / 15.0, 1), 1.0)
    if verbose:
        print(f"  평면 ① 성긴 스윕 {lo:.0f}~{hi:.0f} m (간격 {st:.1f})", flush=True)
    z1, _ = find_water_plane(reader, shots, cam, np.arange(lo, hi + 1e-9, st))
    if z1 is None:
        return None
    edge = z1 <= lo + 1e-6 or z1 >= hi - 1e-6
    z2, _ = find_water_plane(reader, shots, cam, np.arange(z1 - st, z1 + st + 1e-9, 0.5))
    z = z2 if z2 is not None else z1
    if verbose:
        print(f"  평면 ② 정밀 → z = {z:.1f} m" + ("   ⚠ 봉우리가 탐색 경계다" if edge else ""),
              flush=True)
    return z


# ══════════════════════════════════════════════════════════════════════
# 합성
# ══════════════════════════════════════════════════════════════════════
def mosaic(frames, shots, cam, z, res, names=None, layers=("score",), engine=None,
           bbox=None, verbose=True):
    """프레임을 지상 평면에 투영해 합친다.

    layers
        "score"  판정값(연속) — engine(arr) → (값, 물마스크) 를 주면 그걸 쓴다
        "rgb"    표시용 R,G,B
        "bands"  5밴드 전량

    ★ 판정은 **여러 개를 한 번에** 낸다
      engine 이 (k, h, w) 를 돌려주면 k 장을 같이 쌓는다. NDCI·Chl-a 두 식·U-Net 을
      비교하려고 mosaic 을 네 번 돌리면 프레임을 네 번 읽어 시간이 네 배가 된다 —
      읽기가 비용의 대부분이라 한 번 읽고 네 판정을 같이 계산하는 게 맞다.

    반환 dict — score (k,H,W) · score_std · count · water · cov · bounds
    """
    names = sorted(names or shots)
    e0, n0, e1, n1 = bbox if bbox else bounds_of(shots, cam, z, names)
    W = int(np.ceil((e1 - e0) / res)); H = int(np.ceil((n1 - n0) / res))
    ge = e0 + (np.arange(W) + .5) * res
    gn = n1 - (np.arange(H) + .5) * res

    want_rgb = "rgb" in layers or "bands" in layers
    nb = 5 if "bands" in layers else (3 if "rgb" in layers else 0)
    nk = int(getattr(engine, "n_out", 1)) if engine else 1     # 판정 장수
    S = np.zeros((nk, H, W), np.float32); S2 = np.zeros((nk, H, W), np.float32)
    WT = np.zeros((H, W), np.float32); WS = np.zeros((H, W), np.float32)
    CNT = np.zeros((H, W), np.float32)
    CS = np.zeros((nb, H, W), np.float32) if nb else None      # 물: 평균용
    CB = np.zeros((nb, H, W), np.float32) if nb else None      # 육지: 최선 뷰
    BW = np.zeros((H, W), np.float32) if nb else None

    t0 = time.time(); used = 0
    for fi, name in enumerate(names):
        arr = frames.read(name)
        if arr is None:
            continue
        s = shots.get(name)
        if s is None:
            continue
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

        wat = frames.water(arr).astype(np.float32)
        wv, okw = bilinear(wat, uc, vc)
        ok = okp & okw
        sl = (slice(i0, i1), slice(j0, j1))

        if "score" in layers:
            # 엔진에 프레임 이름을 같이 준다 — 판정에 따라 **다른 소스**를 봐야 할 때가 있다
            # (1차 학습 모델은 보정 이전 스케일에서 학습돼 raw 반사율을 못 받는다)
            val, mask = engine(arr, name) if engine else (frames.ndci(arr), None)
            val = np.asarray(val, np.float32)
            if val.ndim == 2:
                val = val[None]
            # 유효 화소는 **판정끼리 공유**한다 — 한 판정이 NaN 인 곳을 다른 판정만
            # 채우면 같은 격자에서 서로 다른 표본을 비교하게 된다(비교의 전제가 깨진다).
            svs = np.empty((nk,) + EE.shape, np.float32)
            okS = ok.copy()
            for ki in range(nk):
                sv, oks = bilinear(val[ki], uc, vc)
                svs[ki] = sv
                okS &= oks & np.isfinite(sv)
            ws = np.where(okS, w, 0.0).astype(np.float32)
            svs = np.where(ws[None] > 0, svs, 0.0)
            S[(slice(None),) + sl] += ws[None] * svs
            S2[(slice(None),) + sl] += ws[None] * svs * svs
            WT[sl] += ws
            WS[sl] += ws * np.where(ws > 0, wv, 0.0)
            CNT[sl] += (ws > 0)
        if nb:
            src = frames.rgb(arr) if nb == 3 else arr
            vals = np.empty((nb,) + EE.shape, np.float32)
            okb = ok.copy()
            for bi in range(nb):
                bv, okv = bilinear(np.asarray(src[bi], np.float32), uc, vc)
                vals[bi] = bv; okb &= okv & np.isfinite(bv)
            wb = np.where(okb & (vals > 0).all(0), w, 0.0).astype(np.float32)
            vals = np.where(wb[None] > 0, vals, 0.0)
            CS[(slice(None),) + sl] += wb[None] * vals
            if "score" not in layers:
                WT[sl] += wb
                WS[sl] += wb * np.where(wb > 0, wv, 0.0)
                CNT[sl] += (wb > 0)
            better = wb > BW[sl]
            BW[sl] = np.where(better, wb, BW[sl])
            for bi in range(nb):
                CB[bi][sl] = np.where(better, vals[bi], CB[bi][sl])
        used += 1
        if verbose and (fi % 50 == 0 or fi == len(names) - 1):
            print(f"      {fi+1}/{len(names)}  {time.time()-t0:.0f}s", flush=True)

    cov = WT > 0
    wfrac = np.divide(WS, WT, out=np.zeros_like(WS), where=WT > 0)
    is_water = wfrac > 0.5
    out = {"cov": cov, "water": is_water, "count": CNT, "weight": WT,
           "bounds": (e0, n1, W, H), "res": res, "z": z, "used": used}
    if "score" in layers:
        Wk = np.broadcast_to(WT, S.shape)
        m = np.divide(S, Wk, out=np.zeros_like(S), where=Wk > 0)
        var = np.divide(S2, Wk, out=np.zeros_like(S2), where=Wk > 0) - m * m
        out["score"] = m[0] if nk == 1 else m
        out["score_std"] = (np.sqrt(np.maximum(var, 0))[0] if nk == 1
                            else np.sqrt(np.maximum(var, 0)))   # 관측 산포 = 신뢰도
        out["score_names"] = list(getattr(engine, "out_names", ["score"])) if engine \
            else ["ndci"]
    if nb:
        avg = np.divide(CS, WT[None], out=np.zeros_like(CS), where=WT[None] > 0)
        # ★ 물은 평균(겹침이 자산) · 육지는 최선 뷰(평면 가정이 깨져 평균하면 이중상)
        out["rgb" if nb == 3 else "bands"] = np.where(is_water[None], avg, CB)
        # 물까지 **최선 뷰 한 장**으로 둔 판도 같이 돌려준다. 판정에는 쓰지 않는다 —
        # 육안 확인용 그림 전용이다. 물을 평균하면 그 사이(한 화소를 덮는 12~18장이
        # 2.7~5.3분에 걸쳐 찍힌다)에 물결·스컴이 움직여 무늬가 지워진다. 지워지는 것이
        # 태양반사만이 아니라 "무엇이 떠 있나" 도 같이라, 오탐을 눈으로 가리려면
        # 안 지운 그림이 따로 있어야 한다. 여기서는 이미 계산돼 있으니 버리지만 않으면 된다.
        out["rgb_best" if nb == 3 else "bands_best"] = CB
    return out


def crop_rgb(frames, shots, cam, z, bbox, res=0.25):
    """클릭한 구역만 고해상도 RGB. 전체 정사영상을 미리 만들지 않기 위한 것.

    전체를 미리 만들면 613MB·204초인데, 실제로 보는 것은 클릭한 구역뿐이다.
    발자국이 bbox 와 겹치는 프레임만 골라 쓰므로 보통 1~2초에 끝난다.
    """
    e0, n0, e1, n1 = bbox
    names = []
    for nm, s in shots.items():
        f = footprint(s, cam, z)
        if f is None:
            continue
        if f[:, 0].max() >= e0 and f[:, 0].min() <= e1 and \
           f[:, 1].max() >= n0 and f[:, 1].min() <= n1:
            names.append(nm)
    if not names:
        return None
    return mosaic(frames, shots, cam, z, res, names, layers=("rgb",),
                  bbox=bbox, verbose=False)
