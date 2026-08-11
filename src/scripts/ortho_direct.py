# -*- coding: utf-8 -*-
"""화소 단위 직접 지오레퍼런싱 — 사진을 좌표계에 직접 붙여 정사영상을 만든다.

    # 수면 높이를 자동으로 찾고(겹침 일치도 최대) 정사영상 생성
    uv run python src/scripts/ortho_direct.py --date 20221021

    # 높이를 알고 있으면 고정
    uv run python src/scripts/ortho_direct.py --date 20221021 --wsurf 101.5

    # 수면 높이만 훑어보고 끝 (빠름)
    uv run python src/scripts/ortho_direct.py --date 20221021 --sweep-only


왜 이걸 따로 만드나 — ODM 정사영상이 이음매로 깨진다
====================================================
ODM 은 성긴 3D 메쉬를 만든 뒤 **삼각형마다 뷰 하나를 골라** 텍스처를 붙인다.
무특징 수면에서는 메쉬가 성기고, 프레임마다 자동노출·조도가 달라
**다각형 패치워크**가 생긴다(실측: |∇NDCI| 꼬리비 7.8배 vs All.tif 4.4배).
겹쳐 찍은 사진이 자산이 아니라 잡음이 되는 구조다.

여기서는 세 가지를 바꾼다.

    ① 지형 모델      메쉬 대신 **수평 평면**(수면). 호수라 이게 실제로 맞고,
                     무특징 수면에서 메쉬가 틀어지는 문제가 원천 소멸한다.
    ② 겹침 처리      뷰 선택이 아니라 **화소마다 전 뷰 가중평균**.
                     N장 겹치면 잡음이 1/√N 로 준다 — 겹침이 자산이 된다.
    ③ 방사 정규화    프레임마다 **노출·게인·비네팅·하향조도**를 나눈다.
                     이음매의 물리적 원인을 소스에서 제거한다.

자세는 어디서 오나
------------------
raw EXIF/XMP 에는 **카메라 자세(yaw/pitch/roll)가 없다** — `Camera:IrradianceYaw`
등은 조도센서(DLS) 자세지 카메라 자세가 아니다. 고도 372m 에서 자세 1° 오차는
지상 6.5m 라, GPS(정확도 1.0m)만으로는 9.2m 격자를 못 맞춘다.
그래서 **ODM 이 SfM 으로 이미 푼 자세**를 읽어 쓴다.

    <작업폴더>/opensfm/reconstruction.json
        cameras   원근 모델 (focal 은 max(w,h) 로 정규화 · k1 k2)
        shots     캡처마다 rotation(로드리게스, world→cam) · translation
        reference_lla  국소 ENU 원점

⚠ shots 는 **주밴드(Green, `_2.tif`) 193장뿐**이다. 나머지 4밴드는 XMP 의
  `Camera:RigRelatives`(도 단위, Green 기준 상대 회전)를 얹어 만든다.
  렌즈 간 기선이 ~2cm 라 372m 상공에서 시차는 화소 이하 — 회전만 맞추면 된다.
  (실측 확인: Green 의 RigRelatives 가 정확히 0,0,0 이고 ref 인덱스가 Green 이다)

수면 높이는 외부 자료 없이 정한다
--------------------------------
평면 높이가 틀리면 **겹치는 프레임끼리 어긋난다.** 그래서 높이를 훑으면서
겹침 불일치(가중표준편차)가 최소가 되는 높이를 고른다 — 수위 자료가 필요 없다.
참고로 점군 최빈 z 는 98~107m 이고, 대청호 상시만수위 EL 76.5m + 한국 지오이드고
약 25m = 101.5m 와 맞는다.

방사 보정 (MicaSense 규약)
--------------------------
    V(x,y) = 1 / poly(r)                       비네팅 (r = 비네팅 중심에서의 거리)
    R(y)   = 1 / (1 + a2·y/te − a3·y)          행 방향 기울기
    L      = V·R·(DN − BL) / 2^16 · a1/(g·te)  복사휘도
    ρ      = π·L / E_h                          반사율 (E_h = DLS 수평 조도)

    a1,a2,a3 = MicaSense:RadiometricCalibration · BL = TIFF BlackLevel
    te = EXIF ExposureTime · g = ISO/100 · E_h = DLS:HorizontalIrradiance

⚠ 이 식은 MicaSense 문서 규약을 따른 것이고 1차 출처로 재검증하지 않았다 `미확인`.
   대신 **경험적으로 검증한다** — 보정 뒤 겹침 불일치가 줄어야 한다(§자체검사).
   줄지 않으면 식이 틀린 것이므로 `--no-radcal` 과 비교해 보고한다.
"""
import argparse
import glob
import json
import os
import re
import sys
import time

import numpy as np
import rasterio
import tifffile
from rasterio.transform import Affine

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW = os.environ.get("ALGAE_FRAMES", os.path.join(PROJ, "data", "01_raw"))
WORK = os.environ.get("ALGAE_ODM_WORK", os.path.join(PROJ, "data", "03_derived", "_odm_work"))
OUT_DIR = os.path.join(PROJ, "data", "03_derived", "ortho_direct")

# 밴드 접미사 → 우리 표준 순서 (Blue, Green, Red, RedEdge, NIR)
BANDS = [("Blue", 1), ("Green", 2), ("Red", 3), ("Rededge", 5), ("Nir", 4)]
PRIMARY_SUF = 2                      # ODM 이 SfM 을 푼 밴드
UTM = "EPSG:32652"


# ══════════════════════════════════════════════════════════════════════
# 1. 메타데이터
# ══════════════════════════════════════════════════════════════════════
def xmp_tags(path):
    b = open(path, "rb").read()
    i = b.find(b"<x:xmpmeta")
    if i < 0:
        return {}
    j = b.find(b"</x:xmpmeta>", i)
    x = b[i:j + 12].decode("utf-8", "replace")
    o = {}
    for m in re.finditer(r'(?:<|\s)(\w+):(\w+)>([^<]{1,300})</\w+:\w+>', x):
        o[f"{m.group(1)}:{m.group(2)}"] = m.group(3).strip()
    for m in re.finditer(r'(\w+):(\w+)="([^"]{1,300})"', x):
        o.setdefault(f"{m.group(1)}:{m.group(2)}", m.group(3).strip())
    for m in re.finditer(r'<(\w+):(\w+)>\s*<rdf:Seq>(.*?)</rdf:Seq>', x, re.S):
        li = re.findall(r'<rdf:li>([^<]+)</rdf:li>', m.group(3))
        if li:
            o[f"{m.group(1)}:{m.group(2)}"] = ",".join(s.strip() for s in li)
    return o


def nums(s):
    return [float(v) for v in re.split(r"[,\s]+", s.strip()) if v] if s else []


def read_frame(path, radcal=True):
    """raw TIFF → (반사율 배열 float32, 메타 dict). radcal=False 면 DN 정규화만."""
    with tifffile.TiffFile(path) as tf:
        pg = tf.pages[0]
        tg = {t.name: t.value for t in pg.tags.values()}
        raw = pg.asarray().astype(np.float32)
    ex = tg.get("ExifTag") if isinstance(tg.get("ExifTag"), dict) else {}
    t = xmp_tags(path)

    bl = tg.get("BlackLevel")
    bl = float(np.mean(bl)) if isinstance(bl, (tuple, list, np.ndarray)) else float(bl or 0)
    te = ex.get("ExposureTime")
    te = (te[0] / te[1]) if isinstance(te, (tuple, list)) else float(te or 0)
    iso = ex.get("ISOSpeedRatings") or ex.get("ISOSpeed") or 100
    iso = float(iso[0] if isinstance(iso, (tuple, list)) else iso)
    g = iso / 100.0
    a = nums(t.get("MicaSense:RadiometricCalibration", ""))
    E = float(t.get("DLS:HorizontalIrradiance") or t.get("Camera:Irradiance") or 0)

    meta = {"te": te, "gain": g, "black": bl, "a": a, "E": E,
            "rig": nums(t.get("Camera:RigRelatives", "")),
            "focal_mm": float(t.get("Camera:PerspectiveFocalLength") or 0),
            "band": t.get("Camera:BandName", "")}

    if not radcal or not a or te <= 0 or E <= 0:
        return raw / 65535.0, meta

    h, w = raw.shape
    vc = nums(t.get("Camera:VignettingCenter", ""))
    vp = nums(t.get("Camera:VignettingPolynomial", ""))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    if len(vc) == 2 and vp:
        r = np.hypot(xx - vc[0], yy - vc[1])
        V = 1.0 / np.polyval(list(vp)[::-1] + [1.0], r)     # MicaSense 규약
    else:
        V = np.float32(1.0)
    a2 = a[1] if len(a) > 1 else 0.0
    a3 = a[2] if len(a) > 2 else 0.0
    R = 1.0 / (1.0 + a2 * yy / te - a3 * yy)

    L = V * R * np.maximum(raw - bl, 0.0) / 65535.0
    L *= a[0] / (g * te)
    return (np.pi * L / E).astype(np.float32), meta


# ══════════════════════════════════════════════════════════════════════
# 2. 자세 · 좌표계
# ══════════════════════════════════════════════════════════════════════
def rodrigues(rv):
    rv = np.asarray(rv, float)
    th = np.linalg.norm(rv)
    if th < 1e-12:
        return np.eye(3)
    k = rv / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * (K @ K)


def rig_rotation(deg3):
    """RigRelatives(도, x·y·z 순 회전) → 3×3. Green 기준 상대 회전."""
    if not deg3 or len(deg3) < 3:
        return np.eye(3)
    rx, ry, rz = np.deg2rad(deg3[:3])
    cx, sx = np.cos(rx), np.sin(rx)
    cy, sy = np.cos(ry), np.sin(ry)
    cz, sz = np.cos(rz), np.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def enu_to_utm_affine(lat0, lon0):
    """국소 ENU(m) → UTM52N(m) 를 아핀으로 근사한다 (2km 범위에서 잔차 mm 급).

    단순 평행이동으로 하면 자오선 수렴각(여기서 약 −0.9°) 때문에 1km 당 15m 틀어진다.
    그래서 표본점으로 아핀을 적합한다.
    """
    import pyproj
    geod = pyproj.Geod(ellps="WGS84")
    fwd = pyproj.Transformer.from_crs("EPSG:4326", UTM, always_xy=True)
    pts_e, pts_n, pts_x, pts_y = [], [], [], []
    for dx in (-1500, -500, 500, 1500):
        for dy in (-1500, -500, 500, 1500):
            az = np.degrees(np.arctan2(dx, dy))
            dist = float(np.hypot(dx, dy))
            lon, lat, _ = geod.fwd(lon0, lat0, az, dist)
            X, Y = fwd.transform(lon, lat)
            pts_e.append(dx); pts_n.append(dy); pts_x.append(X); pts_y.append(Y)
    A = np.stack([pts_e, pts_n, np.ones(len(pts_e))], 1)
    cx, *_ = np.linalg.lstsq(A, np.asarray(pts_x), rcond=None)
    cy, *_ = np.linalg.lstsq(A, np.asarray(pts_y), rcond=None)
    res = np.hypot(A @ cx - np.asarray(pts_x), A @ cy - np.asarray(pts_y)).max()
    return np.stack([cx, cy]), float(res)


def utm_to_enu(M):
    """위 아핀의 역 — UTM(X,Y) → ENU(e,n)."""
    A = np.array([[M[0, 0], M[0, 1]], [M[1, 0], M[1, 1]]])
    b = np.array([M[0, 2], M[1, 2]])
    Ai = np.linalg.inv(A)
    return Ai, -Ai @ b


# ══════════════════════════════════════════════════════════════════════
# 3. 투영 — 지상 격자 → 영상 화소 (역사상: 구멍이 안 생긴다)
# ══════════════════════════════════════════════════════════════════════
def project(Xe, Yn, z, R, C, cam):
    """ENU 지상점 → 화소 좌표 (u, v) 와 시선 천정각의 코사인."""
    P = np.stack([Xe - C[0], Yn - C[1], np.full_like(Xe, z - C[2])], -1)   # 카메라 원점 기준
    pc = P @ R.T                                                # world→cam 회전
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
    u0c = np.clip(u0, 0, w - 2); v0c = np.clip(v0, 0, h - 2)
    fu = (u - u0c).astype(np.float32); fv = (v - v0c).astype(np.float32)
    a = img[v0c, u0c]; b = img[v0c, u0c + 1]
    c = img[v0c + 1, u0c]; d = img[v0c + 1, u0c + 1]
    val = (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv
    return val, ok


def edge_feather(u, v, w, h, frac=0.12):
    """프레임 가장자리를 부드럽게 죽인다 — 이음매 대비를 더 낮춘다."""
    mx, my = w * frac, h * frac
    fx = np.clip(np.minimum(u, w - 1 - u) / max(mx, 1e-6), 0, 1)
    fy = np.clip(np.minimum(v, h - 1 - v) / max(my, 1e-6), 0, 1)
    return (fx * fy).astype(np.float32)


# ══════════════════════════════════════════════════════════════════════
# 4. 렌더
# ══════════════════════════════════════════════════════════════════════
def load_recon(date):
    p = os.path.join(WORK, date, "opensfm", "reconstruction.json")
    if not os.path.exists(p):
        raise FileNotFoundError(
            f"SfM 자세가 없다: {p}\n"
            f"  build_ortho.py 를 --keep 로 다시 돌리면 남는다:\n"
            f"    uv run python src/scripts/build_ortho.py --dates {date} --force --keep")
    r = json.load(open(p, encoding="utf-8"))[0]
    cam = list(r["cameras"].values())[0]
    shots = {}
    for name, s in r["shots"].items():
        R = rodrigues(s["rotation"])
        shots[name] = {"R": R, "C": -R.T @ np.asarray(s["translation"], float)}
    return cam, shots, r["reference_lla"]


def footprint(shot, cam, wsurf):
    """이 프레임이 평면 z=wsurf 위에서 덮는 네 모서리 (ENU)."""
    Rw = shot["R"].T
    s = cam["focal"] * max(cam["width"], cam["height"])
    out = []
    for (px, py) in ((0, 0), (cam["width"] - 1, 0), (0, cam["height"] - 1),
                     (cam["width"] - 1, cam["height"] - 1)):
        xn = (px - (cam["width"] - 1) * 0.5) / s
        yn = (py - (cam["height"] - 1) * 0.5) / s
        d = Rw @ np.array([xn, yn, 1.0])
        if abs(d[2]) < 1e-9:
            continue
        t = (wsurf - shot["C"][2]) / d[2]
        if t <= 0:
            continue
        out.append(shot["C"][:2] + t * d[:2])
    return np.asarray(out) if out else None


def render(date, wsurf, res, bands, radcal, shots, cam, M, max_frames=None, quiet=False,
           bbox=None):
    """평면 높이 wsurf 에서 정사영상을 만든다. (밴드별 sum·sumsq·weight)

    bbox=(e0, n0, e1, n1) 을 주면 그 창만 그린다 — 높이 탐색을 빠르고 **공정하게**
    만드는 데 쓴다. 창을 고정하지 않으면 높이마다 발자국 크기가 달라져
    비교 대상 화소집합 자체가 바뀐다(실측: z 80→130m 에서 겹침화소 659k→481k).
    """
    names = sorted(shots)
    if max_frames:
        names = names[::max(len(names) // max_frames, 1)][:max_frames]

    if bbox is not None:
        e0, n0, e1, n1 = bbox
    else:
        corners = [c for c in (footprint(shots[n], cam, wsurf) for n in names) if c is not None]
        if not corners:
            raise RuntimeError("평면과 만나는 프레임이 없다 — wsurf 를 확인할 것")
        corners = np.concatenate(corners)
        e0, n0 = corners.min(0) - 20
        e1, n1 = corners.max(0) + 20
    W = int(np.ceil((e1 - e0) / res)); H = int(np.ceil((n1 - n0) / res))

    nb = len(bands)
    S = np.zeros((nb, H, W), np.float32)
    S2 = np.zeros((nb, H, W), np.float32)
    Wt = np.zeros((nb, H, W), np.float32)

    ge = e0 + (np.arange(W) + 0.5) * res
    gn = n1 - (np.arange(H) + 0.5) * res

    t0 = time.time()
    for fi, name in enumerate(names):
        s = shots[name]
        stem = name.rsplit("_", 1)[0]                       # IMG_0188
        for bi_, (folder, suf) in enumerate(bands):
            fp = os.path.join(RAW, date, folder, f"{stem}_{suf}.tif")
            if not os.path.exists(fp):
                continue
            img, meta = read_frame(fp, radcal)
            Rb = rig_rotation(meta["rig"]) @ s["R"] if suf != PRIMARY_SUF else s["R"]

            # 이 프레임이 덮는 격자 창만 계산한다 (전체를 돌면 너무 느리다)
            cs = footprint({"R": Rb, "C": s["C"]}, cam, wsurf)
            if cs is None or len(cs) < 3:
                continue
            i0 = max(int((n1 - cs[:, 1].max()) / res) - 2, 0)
            i1 = min(int((n1 - cs[:, 1].min()) / res) + 2, H)
            j0 = max(int((cs[:, 0].min() - e0) / res) - 2, 0)
            j1 = min(int((cs[:, 0].max() - e0) / res) + 2, W)
            if i1 - i0 < 2 or j1 - j0 < 2:
                continue

            EE, NN = np.meshgrid(ge[j0:j1], gn[i0:i1])
            u, v, okp, cosang = project(EE, NN, wsurf, Rb, s["C"], cam)
            val, oks = bilinear(img, u, v)
            w = edge_feather(u, v, cam["width"], cam["height"]) * np.clip(cosang, 0, 1) ** 4
            w = np.where(okp & oks & np.isfinite(val) & (val > 0), w, 0.0).astype(np.float32)
            if not w.any():
                continue
            val = np.where(w > 0, val, 0.0).astype(np.float32)
            S[bi_, i0:i1, j0:j1] += w * val
            S2[bi_, i0:i1, j0:j1] += w * val * val
            Wt[bi_, i0:i1, j0:j1] += w
        if not quiet and (fi % 25 == 0 or fi == len(names) - 1):
            print(f"    프레임 {fi+1}/{len(names)}  {time.time()-t0:.0f}s", flush=True)

    mean = np.divide(S, Wt, out=np.zeros_like(S), where=Wt > 0)
    var = np.divide(S2, Wt, out=np.zeros_like(S2), where=Wt > 0) - mean * mean
    return mean, np.sqrt(np.maximum(var, 0)), Wt, (e0, n1, W, H)


def disagreement(std, wt, mean):
    """겹침 불일치 — 겹치는 프레임끼리 얼마나 어긋나나 (상대 표준편차의 중앙)."""
    m = (wt > 1.5) & (mean > 1e-4)
    if m.sum() < 1000:
        return float("nan"), int(m.sum())
    return float(np.median(std[m] / mean[m])), int(m.sum())


def sharpness(mean, wt):
    """선명도 = 정규화된 국소 기울기의 중앙.

    ★ 평면 높이를 정하는 지표다. 높이가 틀리면 겹치는 프레임이 서로 어긋난 채
      평균되어 **뭉개진다** — 즉 선명도가 떨어진다. 높이가 맞으면 최대가 된다.
      (불일치 지표는 창 크기가 높이마다 달라져 공정하지 않았다 — 그래서 고정 창 + 선명도)
    """
    m = (wt > 1.5) & (mean > 1e-4)
    if m.sum() < 1000:
        return float("nan"), int(m.sum())
    gy, gx = np.gradient(np.where(m, mean, 0.0))
    g = np.hypot(gx, gy)
    mm = m[1:-1, 1:-1] & m[:-2, 1:-1] & m[2:, 1:-1] & m[1:-1, :-2] & m[1:-1, 2:]
    if mm.sum() < 1000:
        return float("nan"), int(mm.sum())
    return float(np.mean(g[1:-1, 1:-1][mm]) / np.mean(mean[1:-1, 1:-1][mm])), int(mm.sum())


def center_bbox(shots, cam, z_mid, half=250.0):
    """장면 중앙의 고정 평가 창 (진단용)."""
    C = np.array([s["C"][:2] for s in shots.values()])
    c = np.median(C, axis=0)
    return (c[0] - half, c[1] - half, c[0] + half, c[1] + half)


# ══════════════════════════════════════════════════════════════════════
# 5. 수면 높이 — 평면 스윕 스테레오 (프레임 두 장씩 NCC)
# ══════════════════════════════════════════════════════════════════════
#
# 왜 이 방식이어야 하나 (실측으로 두 번 틀렸다)
#   ① "겹침 불일치 최소" → z 가 커질수록 발자국이 작아져 **기여 프레임 수**가 줄고,
#      프레임이 적으면 불일치는 자동으로 작아진다. 단조 감소만 나왔다.
#   ② "선명도 최대"      → z 가 커지면 카메라-평면 거리가 줄어 화소당 지상거리가
#      작아지므로 기울기가 자동으로 커진다. 역시 단조 증가만 나왔다.
#   → 두 지표 다 **정렬이 아니라 배율·개수**를 재고 있었다.
#
# 해법 = 프레임을 **정확히 두 장**씩 짝지어 겹침 영역의 정규화 상호상관을 본다.
#   개수가 고정이고 NCC 는 밝기 배율에 불변이라 두 혼동이 모두 사라진다.
#   평면 높이가 맞으면 두 투영이 겹쳐 NCC 가 최대가 된다 (plane-sweep stereo).
def project_patch(img, shot, cam, z, e0, n1, res, W, H):
    ge = e0 + (np.arange(W) + 0.5) * res
    gn = n1 - (np.arange(H) + 0.5) * res
    EE, NN = np.meshgrid(ge, gn)
    u, v, okp, cosang = project(EE, NN, z, shot["R"], shot["C"], cam)
    val, oks = bilinear(img, u, v)
    ok = okp & oks & np.isfinite(val) & (val > 0)
    marg = 40                                  # 가장자리 왜곡·비네팅 잔차 제외
    ok &= (u > marg) & (u < cam["width"] - 1 - marg) & \
          (v > marg) & (v < cam["height"] - 1 - marg)
    return np.where(ok, val, np.nan), ok


def ncc(a, b, m):
    if m.sum() < 500:
        return np.nan
    x, y = a[m], b[m]
    x = x - x.mean(); y = y - y.mean()
    d = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * y).sum() / d) if d > 1e-12 else np.nan


def sweep_planes(date, shots, cam, zs, radcal, res=0.5, npairs=14, gap=2):
    """짝지은 프레임의 NCC 로 수면 높이를 고른다. (z별 평균 NCC 를 돌려준다)"""
    names = sorted(shots)
    zmid = float(np.median(zs))
    # 겹침이 큰 짝 고르기 — 촬영 순서로 gap 만큼 떨어진 이웃
    pairs = []
    for i in range(0, len(names) - gap, max(len(names) // (npairs * 2), 1)):
        a, b = names[i], names[i + gap]
        fa = footprint(shots[a], cam, zmid); fb = footprint(shots[b], cam, zmid)
        if fa is None or fb is None:
            continue
        e0 = max(fa[:, 0].min(), fb[:, 0].min()); e1 = min(fa[:, 0].max(), fb[:, 0].max())
        n0 = max(fa[:, 1].min(), fb[:, 1].min()); n1 = min(fa[:, 1].max(), fb[:, 1].max())
        if (e1 - e0) < 60 or (n1 - n0) < 60:
            continue
        pairs.append((a, b, (e0, n0, e1, n1)))
        if len(pairs) >= npairs:
            break
    if not pairs:
        return None, []

    cache = {}

    def img_of(nm):
        if nm not in cache:
            stem = nm.rsplit("_", 1)[0]
            p = os.path.join(RAW, date, "Green", f"{stem}_{PRIMARY_SUF}.tif")
            cache[nm] = read_frame(p, radcal)[0] if os.path.exists(p) else None
        return cache[nm]

    print(f"  짝 {len(pairs)}개 (촬영 순서 {gap}칸 떨어진 이웃) · 해상도 {res}m")
    # ⚠ 짝 집합을 z 마다 다르게 두면 안 된다 — 짝 수가 바뀌면 평균 NCC 가 그것 때문에
    #   움직여서 또 엉뚱한 z 를 고른다(실측: z≥140 에서 13→12 로 줄며 값이 튀었다).
    #   그래서 **전 z 에서 성립한 짝만** 남겨 평균한다.
    tab = np.full((len(pairs), len(zs)), np.nan)
    for pi, (a, b, (e0, n0, e1, n1)) in enumerate(pairs):
        ia, ib = img_of(a), img_of(b)
        if ia is None or ib is None:
            continue
        W = int((e1 - e0) / res); H = int((n1 - n0) / res)
        if W < 40 or H < 40:
            continue
        for zi, z in enumerate(zs):
            va, ma = project_patch(ia, shots[a], cam, float(z), e0, n1, res, W, H)
            vb, mb = project_patch(ib, shots[b], cam, float(z), e0, n1, res, W, H)
            tab[pi, zi] = ncc(va, vb, ma & mb)
    keep = np.isfinite(tab).all(axis=1)
    if keep.sum() < 3:
        keep = np.isfinite(tab).sum(axis=1) >= len(zs) * 0.8
    print(f"  전 높이에서 성립한 짝 {int(keep.sum())}/{len(pairs)} — 이것만 평균한다")
    out = []
    for zi, z in enumerate(zs):
        v = tab[keep, zi]
        v = v[np.isfinite(v)]
        m = float(np.mean(v)) if v.size else np.nan
        out.append((float(z), m, int(v.size)))
        print(f"  z={z:7.1f} m   NCC {m:.4f}   짝 {v.size}")
    ok = [o for o in out if np.isfinite(o[1])]
    return (max(ok, key=lambda o: o[1])[0] if ok else None), out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--wsurf", default="auto", help="수면 표고(m, 국소 ENU z). auto = 자동 탐색")
    ap.add_argument("--res", type=float, default=0.25, help="출력 해상도 m/px")
    ap.add_argument("--sweep-res", type=float, default=1.0, help="높이 탐색 때 해상도")
    ap.add_argument("--sweep-pairs", type=int, default=14, help="높이 탐색에 쓸 프레임 짝 수")
    ap.add_argument("--sweep-gap", type=int, default=2, help="짝의 촬영 순서 간격 (클수록 기선이 길다)")
    ap.add_argument("--sweep-half", type=float, default=250.0, help="높이 탐색 고정 창 반폭(m)")
    ap.add_argument("--sweep-range", default="80,130,5", help="시작,끝,간격 (m)")
    ap.add_argument("--sweep-only", action="store_true")
    ap.add_argument("--bands", default="all", help="all 또는 쉼표목록 (Blue,Green,Red,Rededge,Nir)")
    ap.add_argument("--no-radcal", action="store_true", help="방사보정 없이 (대조군)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    cam, shots, ref = load_recon(a.date)
    M, res_fit = enu_to_utm_affine(ref["latitude"], ref["longitude"])
    print(f"■ {a.date} · shots {len(shots)} · 카메라 {cam['width']}×{cam['height']} "
          f"focal {cam['focal']:.4f} k1 {cam['k1']:.4f} k2 {cam['k2']:.4f}")
    print(f"  ENU→UTM 아핀 잔차 {res_fit*1000:.1f} mm · 원점 {ref['latitude']:.6f},{ref['longitude']:.6f}")
    Cz = np.array([s["C"][2] for s in shots.values()])
    print(f"  카메라 z 중앙 {np.median(Cz):.1f} m")

    if a.wsurf == "auto":
        lo, hi, step = [float(v) for v in a.sweep_range.split(",")]
        zs = np.arange(lo, hi + 1e-9, step)
        print(f"\n수면 높이 탐색 (평면 스윕 스테레오) {lo}~{hi} m 간격 {step}")
        wsurf, curve = sweep_planes(a.date, shots, cam, zs, not a.no_radcal,
                                    a.sweep_res, a.sweep_pairs, a.sweep_gap)
        if wsurf is None:
            print("탐색 실패 — 겹치는 짝을 못 찾았다"); return
        best = max((c for c in curve if np.isfinite(c[1])), key=lambda c: c[1])
        edge = wsurf <= lo + 1e-6 or wsurf >= hi - 1e-6
        print(f"  → 채택 z = {wsurf:.1f} m (NCC {best[1]:.4f})"
              + ("   ⚠ 탐색 범위 경계다 — 범위를 넓혀 다시 볼 것" if edge else ""))
        if a.sweep_only:
            return
    else:
        wsurf = float(a.wsurf)

    print(f"\n렌더 · 평면 z={wsurf:.1f} m · 해상도 {a.res} m/px · "
          f"방사보정 {'끔' if a.no_radcal else '켬'}")
    use = BANDS if a.bands == "all" else [b for b in BANDS if b[0] in a.bands.split(",")]
    mean, std, wt, (e0, n1, W, H) = render(a.date, wsurf, a.res, use, not a.no_radcal,
                                           shots, cam, M)
    gi = next((i for i, (f, s) in enumerate(use) if s == PRIMARY_SUF), 0)   # 진단은 주밴드로
    d, n = disagreement(std[gi], wt[gi], mean[gi])
    cov = float((wt[gi] > 0).mean())
    print(f"  산출 {W}×{H} · 피복 {cov*100:.1f}% · 겹침 불일치 {d:.4f} (n={n:,})")
    ov = wt[gi][wt[gi] > 0]
    print(f"  화소당 겹침 가중합: 중앙 {np.median(ov):.2f} · p90 {np.percentile(ov,90):.2f}")

    os.makedirs(OUT_DIR, exist_ok=True)
    out = a.out or os.path.join(OUT_DIR, f"{a.date}_direct.tif")
    # ENU 격자 → UTM 아핀 (M 은 ENU→UTM 선형부)
    A = Affine(M[0, 0] * a.res, -M[0, 1] * a.res,
               M[0, 0] * e0 + M[0, 1] * n1 + M[0, 2],
               M[1, 0] * a.res, -M[1, 1] * a.res,
               M[1, 0] * e0 + M[1, 1] * n1 + M[1, 2])
    prof = dict(driver="GTiff", width=W, height=H, count=len(use) + 1,
                dtype="float32", crs=UTM, transform=A, compress="deflate",
                tiled=True, blockxsize=512, blockysize=512, BIGTIFF="IF_SAFER")
    with rasterio.open(out, "w", **prof) as dst:
        for i, (folder, suf) in enumerate(use):
            dst.write(mean[i], i + 1)
            dst.set_band_description(i + 1, folder)
        dst.write((wt[gi] > 0).astype(np.float32), len(use) + 1)
        dst.set_band_description(len(use) + 1, "alpha")
    print(f"  → {out}  ({os.path.getsize(out)/1e6:.0f} MB)")

    js = out.replace(".tif", ".json")
    json.dump({"date": a.date, "wsurf": wsurf, "res": a.res, "radcal": not a.no_radcal,
               "shots": len(shots), "width": W, "height": H, "coverage": round(cov, 4),
               "disagreement": round(d, 5), "affine_residual_mm": round(res_fit * 1000, 2),
               "bands": [b[0] for b in use] + ["alpha"]},
              open(js, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"  → {js}")


if __name__ == "__main__":
    main()
