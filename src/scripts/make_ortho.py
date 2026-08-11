# -*- coding: utf-8 -*-
"""SfM 자세 + 프레임 → **2D 정사영상**. ODM 의 메쉬·텍스처·직교보정을 대체한다.

    # 자세가 있는 촬영일을 정사영상으로 (수면 높이 자동)
    uv run python src/scripts/make_ortho.py --date 20221021

    # 높이를 알면 고정 · 해상도 지정
    uv run python src/scripts/make_ortho.py --date 20221021 --wsurf 115 --res 0.25

    # 수면 높이만 찾고 끝
    uv run python src/scripts/make_ortho.py --date 20221021 --sweep-only


무엇을 대체하나 — ODM 파이프라인 중 우리에게 필요 없는 부분
==========================================================
    dataset → opensfm → [openmvs → odm_filterpoints → odm_meshing → mvs_texturing
                         → odm_georeferencing → odm_dem → odm_orthophoto]
                        └──────────── 이 구간을 이 파일이 대신한다 ────────────┘

ODM 은 성긴 3D 메쉬를 만들고 **삼각형마다 뷰 하나를 골라** 텍스처를 붙인다.
무특징 수면에서는 메쉬가 성기고 프레임마다 노출·조도가 달라 다각형 패치워크가 생긴다
(실측: |∇NDCI| 꼬리비 ODM 7.8배 vs K-water All.tif 4.4배).

여기서는 **수면을 수평 평면으로 보고** 화소마다 직접 투영한다. 호소라 이 가정이 실제로 맞고,
무특징 수면에서 메쉬가 틀어지는 문제가 원천 소멸한다.

★ 물과 육지를 다르게 합성한다 (실측으로 정해진 규칙)
    물   **모든 뷰의 가중평균**   겹침이 자산이 된다 — 지점당 5.8장 관측 → 잡음 1/√5.8
    육지 **최선 뷰 하나만**       평면 가정이 육지에서 깨져 평균하면 이중상이 생긴다
                                (실측: 반도·나무가 두 겹으로 번졌다)

수면 높이는 외부 자료 없이 정한다 — 평면 스윕 스테레오
------------------------------------------------------
프레임을 **두 장씩** 짝지어 겹침 영역의 정규화 상호상관(NCC)이 최대가 되는 높이를 고른다.
    ⚠ "겹침 불일치 최소" 나 "선명도 최대" 로는 안 된다 — 둘 다 높이가 바뀌면 발자국 크기가
      달라져 **기여 프레임 수·배율**이 같이 변해서 단조 증감만 나온다(실측으로 두 번 실패).
      짝을 고정하면 그 혼동이 사라지고 깨끗한 단봉이 나온다.
    실측(20221021): z=80 → NCC 0.323 · z=115 → **0.429(최대)** · z=150 → 0.332

입력
----
    자세  data/03_derived/pose/<날짜>.json                      (규격 A · 없으면 아래로 폴백)
          data/03_derived/_odm_work/<날짜>/opensfm/reconstruction.json
    영상  --source frames : data/02_interim/<날짜>/IMG_xxxx_x.npy  (상대반사율, 밴드정합·40px crop)
          --source raw    : data/01_raw/<날짜>/<밴드>/IMG_xxxx_N.tif (원본 DN → 방사보정)

출력
----
    data/03_derived/ortho/<날짜>_ortho.tif   float32 · 5밴드 + count + alpha · EPSG:32652
    data/03_derived/ortho/<날짜>_ortho.json  수면높이 · 피복 · 겹침 · 소요
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import rasterio
from rasterio.transform import Affine

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJ, "src"))
INTERIM = os.path.join(PROJ, "data", "02_interim")
WORK = os.environ.get("ALGAE_ODM_WORK", os.path.join(PROJ, "data", "03_derived", "_odm_work"))
POSE_DIR = os.path.join(PROJ, "data", "03_derived", "pose")
OUT_DIR = os.path.join(PROJ, "data", "03_derived", "ortho")

UTM = "EPSG:32652"
BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]      # 우리 표준 순서 (규격 §2)
PRIMARY = "Green"                                   # ODM 이 SfM 을 푼 밴드
FRAME_CROP = 40                                         # 전처리가 잘라낸 가장자리


# ══════════════════════════════════════════════════════════════════════
# 1. 자세
# ══════════════════════════════════════════════════════════════════════
def rodrigues(rv):
    rv = np.asarray(rv, float)
    th = np.linalg.norm(rv)
    if th < 1e-12:
        return np.eye(3)
    k = rv / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * (K @ K)


def load_pose(date):
    """규격 A(pose/<날짜>.json) 우선, 없으면 ODM 작업폴더의 reconstruction.json.

    반환 = (카메라, 캡처별 자세, reference_lla, meta)
    meta 의 z_hint(점군 z 분위수)로 **수면 탐색 범위를 촬영일마다 자동으로** 잡는다 —
    수위는 날짜마다 다르므로 범위를 고정하면 다른 촬영일에서 빗나간다.
    """
    p = os.path.join(POSE_DIR, f"{date}.json")
    if os.path.exists(p):
        d = json.load(open(p, encoding="utf-8"))
        shots = {k: {"R": np.asarray(v["R"], float), "C": np.asarray(v["C"], float)}
                 for k, v in d["shots"].items()}
        return d["camera"], shots, d["reference_lla"], d

    r = os.path.join(WORK, date, "opensfm", "reconstruction.json")
    if not os.path.exists(r):
        raise FileNotFoundError(
            f"자세가 없다.\n  기대 위치 ① {p}\n              ② {r}\n"
            f"  만들기 = uv run python src/scripts/build_ortho.py --dates {date} --pose-only")
    rec = json.load(open(r, encoding="utf-8"))[0]
    cam = list(rec["cameras"].values())[0]
    shots = {}
    for name, s in rec["shots"].items():
        R = rodrigues(s["rotation"])
        shots[name] = {"R": R, "C": -R.T @ np.asarray(s["translation"], float)}
    pts = rec.get("points") or {}
    pz = np.array([v["coordinates"][2] for v in pts.values()], float) if pts else np.array([])
    meta = {"z_hint": {f"p{q}": (float(np.percentile(pz, q)) if pz.size else None)
                       for q in (1, 5, 25, 50)},
            "camera_z": {"median": float(np.median([s["C"][2] for s in shots.values()]))}}
    return cam, shots, rec["reference_lla"], meta


def auto_sweep_range(meta, shots):
    """촬영일마다 다른 수위에 맞춰 탐색 범위를 자동으로 잡는다.

    수면은 그 장면에서 **가장 낮고 넓은 면**이다. 점군 하위 분위수(p1~p25)가 그 근처이고,
    육지는 그보다 위에 분포한다. 실측(20221021): 점군 p1 82.7 · p5 88.7 · p25 105.6 ·
    p50 127.5 인데 물 화소로만 잡은 수면이 **100.0m** 였다 — p5~p25 구간에 든다.
    그래서 **[p1 − 15, p25 + 20]** 을 훑는다. 점군이 없으면 카메라 고도에서 역산한다.
    """
    zh = (meta or {}).get("z_hint") or {}
    p1, p25 = zh.get("p1"), zh.get("p25")
    if p1 is not None and p25 is not None and p25 > p1:
        return max(p1 - 15.0, 0.0), p25 + 20.0
    cz = float(np.median([s["C"][2] for s in shots.values()]))
    return cz - 450.0, cz - 300.0                       # 비행 AGL 300~450m 가정


def enu_to_utm_affine(lat0, lon0):
    """국소 ENU(m) → UTM52N(m) 아핀. 자오선 수렴각(약 −0.9°) 때문에 평행이동으론 안 된다."""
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


# ══════════════════════════════════════════════════════════════════════
# 2. 투영
# ══════════════════════════════════════════════════════════════════════
def project(Xe, Yn, z, R, C, cam):
    """ENU 지상점 → 화소 좌표 (u, v) · 유효 · 시선 천정각 코사인."""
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
    h, w = img.shape
    u0 = np.floor(u).astype(np.int32); v0 = np.floor(v).astype(np.int32)
    ok = (u0 >= 0) & (v0 >= 0) & (u0 < w - 1) & (v0 < h - 1)
    uc = np.clip(u0, 0, w - 2); vc = np.clip(v0, 0, h - 2)
    fu = (u - uc).astype(np.float32); fv = (v - vc).astype(np.float32)
    a = img[vc, uc]; b = img[vc, uc + 1]; c = img[vc + 1, uc]; d = img[vc + 1, uc + 1]
    return (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv, ok


def edge_feather(u, v, w, h, frac=0.12):
    """프레임 가장자리를 부드럽게 죽인다 — 이음매 대비를 낮춘다."""
    fx = np.clip(np.minimum(u, w - 1 - u) / max(w * frac, 1e-6), 0, 1)
    fy = np.clip(np.minimum(v, h - 1 - v) / max(h * frac, 1e-6), 0, 1)
    return (fx * fy).astype(np.float32)


def footprint(shot, cam, z):
    """이 프레임이 평면 z 위에서 덮는 네 모서리 (ENU)."""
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


# ══════════════════════════════════════════════════════════════════════
# 3. 수면 높이 — 평면 스윕 스테레오
# ══════════════════════════════════════════════════════════════════════
def _ncc(a, b, m):
    if m.sum() < 500:
        return np.nan
    x, y = a[m] - a[m].mean(), b[m] - b[m].mean()
    d = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * y).sum() / d) if d > 1e-12 else np.nan


def find_water_plane(reader, shots, cam, zs, res=0.4, npairs=18, gap=2, quiet=False):
    """짝지은 프레임의 NCC 가 최대인 높이. reader(name) → 주밴드 2차원 배열."""
    names = sorted(shots)
    zmid = float(np.median(zs))
    pairs = []
    step = max(len(names) // (npairs * 2), 1)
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

    tab = np.full((len(pairs), len(zs)), np.nan)
    marg = 40
    for pi, (a, b, (e0, n0, e1, n1)) in enumerate(pairs):
        ia, wa = img(a)
        ib, wb = img(b)
        if ia is None or ib is None:
            continue
        W = int((e1 - e0) / res); H = int((n1 - n0) / res)
        if W < 40 or H < 40:
            continue
        ge = e0 + (np.arange(W) + .5) * res
        gn = n1 - (np.arange(H) + .5) * res
        EE, NN = np.meshgrid(ge, gn)
        for zi, z in enumerate(zs):
            vs, ms = [], []
            for im, wm, nm in ((ia, wa, a), (ib, wb, b)):
                u, v, okp, _ = project(EE, NN, float(z), shots[nm]["R"], shots[nm]["C"], cam)
                val, oks = bilinear(im, u, v)
                ok = okp & oks & np.isfinite(val) & (val > 0)
                ok &= (u > marg) & (u < cam["width"] - 1 - marg)
                ok &= (v > marg) & (v < cam["height"] - 1 - marg)
                if wm is not None:                      # ★ 물 화소로만 맞춘다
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
            print(f"    z={z:7.1f} m   NCC {m:.4f}")
    ok = [c for c in curve if np.isfinite(c[1])]
    if not quiet:
        print(f"    (전 높이에서 성립한 짝 {int(keep.sum())}/{len(pairs)})")
    return (max(ok, key=lambda c: c[1])[0] if ok else None), curve


# ══════════════════════════════════════════════════════════════════════
# 4. 프레임 읽기
# ══════════════════════════════════════════════════════════════════════
class Frames:
    """--source frames : 전처리 산출(_x.npy, 상대반사율, 40px crop)
       --source raw    : 원본 DN 을 그 자리에서 정규화 (노출·게인·조도)"""

    def __init__(self, date, source):
        self.date, self.source = date, source
        self.crop = FRAME_CROP if source == "frames" else 0
        self._refl = None

    @property
    def reflect(self):
        """raw 반사율 산출기 — 구현은 `algae_ortho/reflect.py` 하나뿐이다."""
        if self._refl is None:
            from algae_ortho.reflect import Reflectance
            self._refl = Reflectance(self.date)
        return self._refl

    def stem(self, shot_name):
        return shot_name.rsplit("_", 1)[0]

    def primary(self, shot_name):
        """평면 탐색용 (주밴드, 물마스크).

        ★ 물마스크가 핵심이다. 평면 높이를 육지까지 포함해 맞추면 **육지 표고**로 끌린다
          — 실측(20221021): NCC 가 z=130m 를 골랐는데 점군 z 중앙이 127.5m(육지)였고
          물리 추정 수면은 101.5m(EL 76.5 + 지오이드 25)였다. 29m 오차 × 시선각 0.2~0.45
          = 뷰마다 6~13m 어긋남 → 물을 평균할 때 그대로 **번짐**이 된다.
        """
        a = self.read(shot_name)
        if a is None:
            return None, None
        g, n = a[BANDS.index("Green")], a[BANDS.index("NIR")]
        return a[BANDS.index(PRIMARY)], nd(g, n) > 0

    def read(self, shot_name):
        """(5, h, w) float32 · 표준 밴드순서. 없으면 None."""
        st = self.stem(shot_name)
        if self.source == "frames":
            p = os.path.join(INTERIM, self.date, f"{st}_x.npy")
            return np.asarray(np.load(p), np.float32) if os.path.exists(p) else None
        return self.reflect.read(st)


# ══════════════════════════════════════════════════════════════════════
# 5. 합성 — 물은 평균, 육지는 최선 뷰
# ══════════════════════════════════════════════════════════════════════
def nd(a, b):
    d = a + b
    return np.where(np.abs(d) > 1e-12, (a - b) / np.where(d == 0, 1, d), 0.0)


def mosaic(frames, shots, cam, wsurf, res, names, quiet=False):
    corners = [c for c in (footprint(shots[n], cam, wsurf) for n in names) if c is not None]
    corners = np.concatenate(corners)
    e0, n0 = corners.min(0) - 20
    e1, n1 = corners.max(0) + 20
    W = int(np.ceil((e1 - e0) / res)); H = int(np.ceil((n1 - n0) / res))

    nb = len(BANDS)
    SUM = np.zeros((nb, H, W), np.float32)     # 물: Σ w·v
    WT = np.zeros((H, W), np.float32)          # 물: Σ w
    BEST = np.zeros((nb, H, W), np.float32)    # 육지: 최선 뷰 값
    BESTW = np.zeros((H, W), np.float32)       # 육지: 그 뷰의 가중치
    WSUM = np.zeros((H, W), np.float32)        # Σ w·물여부
    CNT = np.zeros((H, W), np.float32)         # 관측 수

    ge = e0 + (np.arange(W) + .5) * res
    gn = n1 - (np.arange(H) + .5) * res
    t0 = time.time()
    used = 0
    for fi, name in enumerate(names):
        arr = frames.read(name)
        if arr is None:
            continue
        s = shots[name]
        cs = footprint(s, cam, wsurf)
        if cs is None:
            continue
        i0 = max(int((n1 - cs[:, 1].max()) / res) - 2, 0)
        i1 = min(int((n1 - cs[:, 1].min()) / res) + 2, H)
        j0 = max(int((cs[:, 0].min() - e0) / res) - 2, 0)
        j1 = min(int((cs[:, 0].max() - e0) / res) + 2, W)
        if i1 - i0 < 2 or j1 - j0 < 2:
            continue
        EE, NN = np.meshgrid(ge[j0:j1], gn[i0:i1])
        u, v, okp, cosang = project(EE, NN, wsurf, s["R"], s["C"], cam)
        uc, vc = u - frames.crop, v - frames.crop
        w = edge_feather(uc, vc, arr.shape[2], arr.shape[1]) * np.clip(cosang, 0, 1) ** 4

        vals = np.empty((nb,) + EE.shape, np.float32)
        ok = okp.copy()
        for bi in range(nb):
            val, oks = bilinear(arr[bi], uc, vc)
            vals[bi] = val
            ok &= oks & np.isfinite(val)
        ok &= (vals > 0).all(0)
        w = np.where(ok, w, 0.0).astype(np.float32)
        if not w.any():
            continue
        vals = np.where(w[None] > 0, vals, 0.0)

        water = nd(vals[1], vals[4]) > 0                      # NDWI(Green, NIR) > 0
        sl = (slice(i0, i1), slice(j0, j1))
        SUM[(slice(None),) + sl] += w[None] * vals
        WT[sl] += w
        WSUM[sl] += w * water
        CNT[sl] += (w > 0)
        # 육지용 — 가중치가 더 큰 뷰가 이긴다 (평균하면 이중상이 생긴다)
        better = w > BESTW[sl]
        BESTW[sl] = np.where(better, w, BESTW[sl])
        for bi in range(nb):
            BEST[bi][sl] = np.where(better, vals[bi], BEST[bi][sl])
        used += 1
        if not quiet and (fi % 25 == 0 or fi == len(names) - 1):
            print(f"    {fi+1}/{len(names)}  {time.time()-t0:.0f}s", flush=True)

    cov = WT > 0
    avg = np.divide(SUM, WT[None], out=np.zeros_like(SUM), where=WT[None] > 0)
    wfrac = np.divide(WSUM, WT, out=np.zeros_like(WSUM), where=WT > 0)
    is_water = wfrac > 0.5
    out = np.where(is_water[None], avg, BEST)                 # ★ 물=평균 · 육지=최선뷰
    return out, cov, CNT, is_water, (e0, n1, W, H), used


# ══════════════════════════════════════════════════════════════════════
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--source", choices=["frames", "raw"], default="frames")
    ap.add_argument("--res", type=float, default=None, help="출력 해상도 m/px (기본 = 원 GSD 자동)")
    ap.add_argument("--wsurf", default="auto")
    ap.add_argument("--sweep-range", default=None, help="시작,끝,간격 (기본 = 점군 z 로 자동)")
    ap.add_argument("--sweep-only", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    t_all = time.time()
    cam, shots, ref, meta = load_pose(a.date)
    M, res_fit = enu_to_utm_affine(ref["latitude"], ref["longitude"])
    frames = Frames(a.date, a.source)
    if a.res is None:
        # 원 GSD 로 출력한다 — 더 잘게 내면 부드러워지기만 하고 정보가 늘지 않는다.
        #   OpenSfM 의 focal 은 max(w,h) 로 정규화된 값이라 focal_px = focal × max(w,h)
        #   GSD = 지상고도(AGL) / focal_px
        cz = float(np.median([s["C"][2] for s in shots.values()]))
        zh = (meta or {}).get("z_hint") or {}
        agl = cz - (zh.get("p5") if zh.get("p5") is not None else cz - 380.0)
        a.res = round(agl / (cam["focal"] * max(cam["width"], cam["height"])), 4)
    print(f"■ {a.date} · 자세 {len(shots)}장 · 카메라 {cam['width']}×{cam['height']} "
          f"· 소스 {a.source} · 출력 {a.res} m/px")
    print(f"  ENU→UTM 아핀 잔차 {res_fit*1000:.1f} mm")

    if a.wsurf == "auto":
        if a.sweep_range:
            lo, hi, st = [float(v) for v in a.sweep_range.split(",")]
        else:                               # ★ 촬영일마다 자동 (수위가 날짜마다 다르다)
            lo, hi = auto_sweep_range(meta, shots)
            st = max(round((hi - lo) / 15.0, 1), 1.0)
            zh = (meta or {}).get("z_hint") or {}
            print(f"\n  탐색범위 자동 — 점군 z p1 {zh.get('p1')} · p25 {zh.get('p25')}"
                  f" → [{lo:.0f}, {hi:.0f}]")
        # 1단계: 성기게 훑어 봉우리를 찾는다
        print(f"\n수면 평면 탐색 ① 성긴 스윕 {lo:.0f}~{hi:.0f} m (간격 {st:.1f})")
        z1, curve = find_water_plane(frames.primary, shots, cam,
                                     np.arange(lo, hi + 1e-9, st))
        if z1 is None:
            print("탐색 실패 — 겹치는 짝을 못 찾았다"); return
        if z1 <= lo + 1e-6 or z1 >= hi - 1e-6:
            print(f"  ⚠ 봉우리가 탐색 경계({z1:.1f}m)다 — 범위를 넓혀 다시 볼 것")
        # 2단계: 봉우리 주변을 촘촘히 (±간격, 0.5m) — 잔차가 곧 번짐이 된다
        lo2, hi2 = z1 - st, z1 + st
        print(f"수면 평면 탐색 ② 정밀 스윕 {lo2:.1f}~{hi2:.1f} m (간격 0.5)")
        z2, _ = find_water_plane(frames.primary, shots, cam,
                                 np.arange(lo2, hi2 + 1e-9, 0.5), quiet=True)
        wsurf = z2 if z2 is not None else z1
        print(f"  → z = {wsurf:.1f} m   (성긴 {z1:.1f} → 정밀 {wsurf:.1f})")
        if a.sweep_only:
            return
    else:
        wsurf = float(a.wsurf)

    names = sorted(shots)
    if a.limit:
        names = names[::max(len(names) // a.limit, 1)][:a.limit]
    print(f"\n합성 · 캡처 {len(names)} · 평면 z={wsurf:.1f} m · {a.res} m/px "
          f"· 물=가중평균 / 육지=최선뷰")
    out, cov, cnt, is_water, (e0, n1, W, H), used = mosaic(frames, shots, cam, wsurf,
                                                           a.res, names)
    if used == 0:
        print("사용된 프레임 0 — 소스를 확인할 것"); return
    print(f"\n  {W}×{H} · 프레임 {used}장 · 피복 {cov.mean()*100:.1f}% "
          f"· 물 {is_water[cov].mean()*100:.1f}% · 겹침 중앙 {np.median(cnt[cov]):.1f}장")

    os.makedirs(OUT_DIR, exist_ok=True)
    tif = a.out or os.path.join(OUT_DIR, f"{a.date}_ortho.tif")
    A = Affine(M[0, 0] * a.res, -M[0, 1] * a.res, M[0, 0] * e0 + M[0, 1] * n1 + M[0, 2],
               M[1, 0] * a.res, -M[1, 1] * a.res, M[1, 0] * e0 + M[1, 1] * n1 + M[1, 2])
    prof = dict(driver="GTiff", width=W, height=H, count=len(BANDS) + 2, dtype="float32",
                crs=UTM, transform=A, compress="deflate", tiled=True, BIGTIFF="IF_SAFER")
    with rasterio.open(tif, "w", **prof) as dst:
        for i, b in enumerate(BANDS):
            dst.write(out[i], i + 1); dst.set_band_description(i + 1, b)
        dst.write(cnt, len(BANDS) + 1); dst.set_band_description(len(BANDS) + 1, "count")
        dst.write(cov.astype(np.float32), len(BANDS) + 2)
        dst.set_band_description(len(BANDS) + 2, "alpha")
    js = {"date": a.date, "source": a.source, "wsurf": round(wsurf, 2), "res": a.res,
          "frames_used": used, "width": W, "height": H,
          "coverage": round(float(cov.mean()), 4),
          "water_frac": round(float(is_water[cov].mean()), 4),
          "overlap_median": round(float(np.median(cnt[cov])), 2),
          "affine_residual_mm": round(res_fit * 1000, 2),
          "sec": round(time.time() - t_all, 1), "bands": BANDS + ["count", "alpha"]}
    json.dump(js, open(tif.replace(".tif", ".json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"  → {tif}  ({os.path.getsize(tif)/1e6:.0f} MB · {js['sec']:.0f}초)")


if __name__ == "__main__":
    main()
