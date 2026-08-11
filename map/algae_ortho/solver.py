# -*- coding: utf-8 -*-
"""자체 자세 solver — **Docker·ODM 없이** raw 사진에서 카메라 자세를 푼다.

    from algae_ortho.solver import solve_pose
    meta = solve_pose("20230914")          # → pose/<날짜>.json (규격 A, ODM 산출과 동일 형식)

    # ODM 자세와 대조 (검증)
    python -m algae_ortho.solver 20221021 --compare


왜 자체 solver 인가
==================
공공기관 제출물이 **Docker Desktop 설치를 요구하면 안 된다.** ODM 에서 우리가 쓰는 것은
자세 하나뿐이고, **우리 문제는 일반 SfM 보다 훨씬 쉽다.**

| | 일반 SfM | 우리 |
|---|---|---|
| 카메라 위치 | 미지 (3 DOF/프레임) | **GPS 로 안다** (XMP `GPSXYAccuracy` 1.0m) |
| 내부표정 | 미지 | **XMP 에 있다** (초점·주점·왜곡) |
| 장면 형상 | 미지 — 3D 점 수십만 개 | **평면 하나** (수면, 1 DOF) |
| **미지수** | 수십만 | **자세 3개/프레임 + 평면 1개** (265프레임 → 796개) |

★ 평면 가정이 **3D 점 파라미터를 통째로 없앤다.**
  매칭점 쌍을 각자 평면에 투영해 **지상에서 얼마나 어긋나는지**를 잔차로 쓰면 된다.
  3D 점을 추정할 필요가 없다.

★ GPS 가 **누적 오차를 원천 차단한다.**
  앞선 실험에서 프레임 연쇄 정합이 9장 만에 157m 발산했는데, 그것은 GPS 없이 상대 변환만
  누적했기 때문이다. 프레임마다 위치가 GPS 로 고정되면 누적 자체가 불가능하다.


검증
----
ODM 이 푼 자세가 20221021·20230914 에 있다. `--compare` 로 직접 대조한다.
목표 격자가 9.2m 이므로 **지상 오차 2m 안쪽이면 충분**하다.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import glob
import json
import os
import re
import sys
import time

import numpy as np

if hasattr(sys.stdout, "reconfigure"):        # 로그 리다이렉트 시 cp949 로 죽는 것 방지
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

_HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.dirname(_HERE) not in sys.path:
    sys.path.insert(0, os.path.dirname(_HERE))

PROJ = os.path.dirname(os.path.dirname(_HERE))
RAW = os.environ.get("ALGAE_FRAMES", os.path.join(PROJ, "data", "01_raw"))
POSE_DIR = os.path.join(PROJ, "data", "03_derived", "pose")
PRIMARY_SUFFIX = 2                     # Green
RECIPE = "solver_planar_gps_v1"


# ══════════════════════════════════════════════════════════════════════
# 1. 메타 읽기 — GPS · 내부표정
# ══════════════════════════════════════════════════════════════════════
def _xmp(path, nbytes=None):
    b = open(path, "rb").read(nbytes) if nbytes else open(path, "rb").read()
    i = b.find(b"<x:xmpmeta")
    if i < 0:
        return ""
    j = b.find(b"</x:xmpmeta>", i)
    return b[i:j + 12].decode("utf-8", "replace")


def _tag(x, key, default=None):
    """XMP 스칼라·쉼표목록·rdf:Seq 배열을 모두 읽는다.

    ⚠ MicaSense 는 값에 따라 형식이 다르다 (실측):
        <Camera:PerspectiveFocalLength>5.46</...>                  스칼라
        <Camera:PrincipalPoint>2.38,1.82</...>                     쉼표목록
        <Camera:PerspectiveDistortion><rdf:Seq><rdf:li>…</rdf:li>  **배열**
      배열을 안 읽으면 왜곡계수가 통째로 비어 0 이 된다.
    """
    m = re.search(rf"<{key}>\s*<rdf:Seq>(.*?)</rdf:Seq>", x, re.S)
    if m:
        li = re.findall(r"<rdf:li>\s*([0-9.eE+\-]+)\s*</rdf:li>", m.group(1))
        if li:
            return [float(v) for v in li]
    m = re.search(rf"{key}[>=\"]+\s*([0-9.eE+\-,\s]+?)\s*[<\"]", x)
    if not m:
        return default
    vals = [float(v) for v in re.split(r"[,\s]+", m.group(1).strip()) if v]
    if not vals:
        return default
    return vals[0] if len(vals) == 1 else vals


def _dms(v, ref):
    if isinstance(v, (list, tuple)) and len(v) >= 6:
        d = v[0] / v[1]; m = v[2] / v[3]; s = v[4] / v[5]
    else:
        return None
    x = d + m / 60.0 + s / 3600.0
    return -x if str(ref).upper() in ("S", "W") else x


def read_meta(path):
    """프레임 하나에서 (위도, 경도, 고도, 촬영시각KST, 내부표정) 을 뽑는다."""
    import tifffile
    with tifffile.TiffFile(path) as tf:
        pg = tf.pages[0]
        tg = {t.name: t.value for t in pg.tags.values()}
        h, w = pg.shape[:2]
    ex = tg.get("ExifTag") if isinstance(tg.get("ExifTag"), dict) else {}
    gp = tg.get("GPSTag") if isinstance(tg.get("GPSTag"), dict) else {}
    lat = _dms(gp.get("GPSLatitude"), gp.get("GPSLatitudeRef"))
    lon = _dms(gp.get("GPSLongitude"), gp.get("GPSLongitudeRef"))
    alt = gp.get("GPSAltitude")
    alt = (alt[0] / alt[1]) if isinstance(alt, (tuple, list)) else (float(alt) if alt else None)
    dt = ex.get("DateTimeOriginal") or tg.get("DateTime")
    kst = None
    if dt:
        try:
            kst = _dt.datetime.strptime(dt, "%Y:%m:%d %H:%M:%S") + _dt.timedelta(hours=9)
        except ValueError:
            pass

    x = _xmp(path)
    f_mm = _tag(x, "Camera:PerspectiveFocalLength")
    pp = _tag(x, "Camera:PrincipalPoint")
    dist = _tag(x, "Camera:PerspectiveDistortion")
    # 화소밀도 = FocalPlaneXResolution / 단위
    #   EXIF FocalPlaneResolutionUnit : 2=inch · 3=cm · 4=mm · 5=µm
    #   ⚠ MicaSense 는 **4(mm)** 다 — cm 로 보면 10배 틀린다(실측으로 겪음).
    fx = ex.get("FocalPlaneXResolution")
    unit = ex.get("FocalPlaneResolutionUnit", 4)
    per = {2: 25.4, 3: 10.0, 4: 1.0, 5: 0.001}.get(int(unit or 4), 1.0)
    px_per_mm = ((fx[0] / fx[1]) / per) if isinstance(fx, (tuple, list)) else 266.667
    dist = dist if isinstance(dist, (list, tuple)) else []
    return dict(lat=lat, lon=lon, alt=alt, kst=kst, w=w, h=h,
                focal_px=(f_mm if isinstance(f_mm, float) else 5.44) * px_per_mm,
                cx=(pp[0] * px_per_mm if isinstance(pp, list) else w / 2),
                cy=(pp[1] * px_per_mm if isinstance(pp, list) else h / 2),
                k1=(float(dist[0]) if len(dist) > 0 else 0.0),
                k2=(float(dist[1]) if len(dist) > 1 else 0.0))


def collect(date):
    """촬영일의 주밴드 프레임 + 메타. EXIF 는 UTC 라 +9h 후 폴더 날짜와 비교한다."""
    ddir = os.path.join(RAW, date)
    pat = re.compile(rf"IMG_(\d+)_{PRIMARY_SUFFIX}\.tif$", re.I)
    files = []
    for sub in sorted(os.listdir(ddir)):
        d2 = os.path.join(ddir, sub)
        if os.path.isdir(d2):
            files += [os.path.join(d2, f) for f in sorted(os.listdir(d2)) if pat.search(f)]
    keep = []
    for p in files:
        m = read_meta(p)
        if m["lat"] is None or m["kst"] is None:
            continue
        if m["kst"].strftime("%Y%m%d") != date:
            continue
        m["path"] = p
        m["name"] = os.path.basename(p)
        keep.append(m)
    # ⚠ 반사판 지상 촬영분을 뺀다 — 촬영일마다 3장씩 있고 고도가 20m 안팎이다.
    #   비행 프레임에 섞이면 자세·평면이 통째로 흔들린다.
    if keep:
        alt = np.array([r["alt"] or 0.0 for r in keep])
        med = float(np.median(alt))
        keep = [r for r, a in zip(keep, alt) if abs(a - med) < 100.0]
    keep.sort(key=lambda r: r["kst"])
    return keep


def to_enu(rows):
    """WGS84 → 국소 ENU (원점 = 중앙). ODM 의 reference_lla 규약과 같다."""
    import pyproj
    lat0 = float(np.median([r["lat"] for r in rows]))
    lon0 = float(np.median([r["lon"] for r in rows]))
    geod = pyproj.Geod(ellps="WGS84")
    C = np.zeros((len(rows), 3))
    for i, r in enumerate(rows):
        az, _, dist = geod.inv(lon0, lat0, r["lon"], r["lat"])
        a = np.deg2rad(az)
        C[i] = [dist * np.sin(a), dist * np.cos(a), r["alt"] or 0.0]
    return C, {"latitude": lat0, "longitude": lon0, "altitude": 0.0}


# ══════════════════════════════════════════════════════════════════════
# 2. 기하
# ══════════════════════════════════════════════════════════════════════
def rodrigues(rv):
    rv = np.asarray(rv, float)
    th = float(np.linalg.norm(rv))
    if th < 1e-12:
        return np.eye(3)
    k = rv / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * (K @ K)


def inv_rodrigues(R):
    import cv2
    v, _ = cv2.Rodrigues(np.asarray(R, np.float64))
    return v.ravel()


def nadir_R(yaw_rad):
    """연직 하방을 보는 카메라 (world→cam). 짐벌 없는 고정 마운트의 초기값."""
    c, s = np.cos(yaw_rad), np.sin(yaw_rad)
    xc = np.array([c, s, 0.0])          # 카메라 x축(영상 오른쪽)의 월드 방향
    zc = np.array([0.0, 0.0, -1.0])     # 광축 — 아래
    yc = np.cross(zc, xc)
    Rt = np.stack([xc, yc, zc], axis=1)  # cam→world
    return Rt.T                          # world→cam


def mount_R(pitch, roll):
    """카메라 안에서의 고정 장착 기울기 (world→cam 앞에 곱한다).

    ★ 짐벌이 없으므로 기체에 대한 카메라 기울기는 **비행 내내 상수**다.
      ODM 자세(20230914)의 광축 기울기가 중앙 11.4° 인데, 고도 400 m 에서
      11.4° 는 지상 **80 m** 다 — 연직 하방으로 초기화하면 그 80 m 를 안고 시작한다.
      그래서 yaw 뿐 아니라 pitch·roll 까지 **상수 3개**로 함께 찾는다.
    """
    cp, sp = np.cos(pitch), np.sin(pitch)
    cr, sr = np.cos(roll), np.sin(roll)
    Rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    Ry = np.array([[cr, 0, sr], [0, 1, 0], [-sr, 0, cr]])
    return Rx @ Ry


def mount_poses(head, off, pitch, roll):
    """장착 상수(off, pitch, roll) + 프레임별 비행방위 → world→cam 회전 목록."""
    Rm = mount_R(pitch, roll)
    return [Rm @ nadir_R(y + off) for y in head]


def undistort_norm(u, v, cam):
    """화소 → 왜곡 보정된 정규화 좌표 (반복 역변환)."""
    x = (u - cam["cx"]) / cam["focal_px"]
    y = (v - cam["cy"]) / cam["focal_px"]
    xu, yu = x.copy(), y.copy()
    for _ in range(3):
        r2 = xu * xu + yu * yu
        d = 1.0 + cam["k1"] * r2 + cam["k2"] * r2 * r2
        xu = x / d
        yu = y / d
    return xu, yu


def ground(xu, yu, R, C, z):
    """정규화 좌표 → 평면 z 위의 지상점 (ENU x, y)."""
    dirs = np.stack([xu, yu, np.ones_like(xu)], -1) @ R      # (cam→world) = R^T 적용
    dz = dirs[..., 2]
    t = np.where(np.abs(dz) > 1e-9, (z - C[2]) / np.where(dz == 0, 1, dz), 0.0)
    ok = t > 0
    return C[0] + t * dirs[..., 0], C[1] + t * dirs[..., 1], ok


# ══════════════════════════════════════════════════════════════════════
# 3. 특징점 · 매칭
# ══════════════════════════════════════════════════════════════════════
def load_gray(path, maxdim=1280):
    import cv2
    import tifffile
    a = tifffile.imread(path).astype(np.float32)
    lo, hi = np.percentile(a, [2, 98])
    g = np.clip((a - lo) / max(hi - lo, 1e-9), 0, 1)
    g = (g * 255).astype(np.uint8)
    if max(g.shape) > maxdim:
        f = maxdim / max(g.shape)
        g = cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        return g, f
    return g, 1.0


def detect(rows, nfeat=3000, verbose=True):
    import cv2
    det = cv2.SIFT_create(nfeatures=nfeat)
    out = []
    t0 = time.time()
    for i, r in enumerate(rows):
        g, sc = load_gray(r["path"])
        kp, de = det.detectAndCompute(g, None)
        pts = (np.array([k.pt for k in kp], np.float32) / sc) if kp else np.zeros((0, 2), np.float32)
        out.append((pts, de))
        if verbose and (i % 50 == 0 or i == len(rows) - 1):
            print(f"      특징점 {i+1}/{len(rows)}  {time.time()-t0:.0f}s", flush=True)
    return out


def pair_list(C, k=6, max_dist=400.0):
    """GPS 로 가까운 프레임 쌍만 후보로 본다 — 모든 조합을 볼 이유가 없다."""
    n = len(C)
    pairs = set()
    for i in range(n):
        d = np.linalg.norm(C[:, :2] - C[i, :2], axis=1)
        d[i] = 1e18
        for j in np.argsort(d)[:k]:
            if d[j] <= max_dist:
                pairs.add((min(i, int(j)), max(i, int(j))))
    return sorted(pairs)


def match_pairs(feats, pairs, cam, ratio=0.75, min_inl=25, verbose=True):
    """FLANN 매칭 + 호모그래피 RANSAC(평면이므로 호모그래피가 맞는 모형)."""
    import cv2
    flann = cv2.FlannBasedMatcher(dict(algorithm=1, trees=4), dict(checks=48))
    out = []
    t0 = time.time()
    for pi, (i, j) in enumerate(pairs):
        pi_, di = feats[i]
        pj_, dj = feats[j]
        if di is None or dj is None or len(pi_) < 20 or len(pj_) < 20:
            continue
        try:
            mm = flann.knnMatch(di, dj, k=2)
        except cv2.error:
            continue
        src, dst = [], []
        for m in mm:
            if len(m) == 2 and m[0].distance < ratio * m[1].distance:
                src.append(pi_[m[0].queryIdx]); dst.append(pj_[m[0].trainIdx])
        if len(src) < min_inl:
            continue
        src = np.array(src, np.float32); dst = np.array(dst, np.float32)
        Hm, mask = cv2.findHomography(src, dst, cv2.RANSAC, 3.0, maxIters=3000)
        if Hm is None or mask is None:
            continue
        k_ = mask.ravel().astype(bool)
        if k_.sum() < min_inl:
            continue
        # 잔차 계산 비용을 줄이려고 인라이어를 솎는다 (쌍당 최대 60점)
        idx = np.where(k_)[0]
        if idx.size > 60:
            idx = idx[np.linspace(0, idx.size - 1, 60).astype(int)]
        # 호모그래피의 영상면 회전각 → 두 프레임의 yaw 차 (회전 평균 입력)
        #   근직하 촬영이면 두 영상은 회전+평행이동+약간의 배율로 대응한다.
        #   ★ 부호가 뒤집힌다 — world→cam 의 좌상단 2×2 가 반사행렬(영상 v 축이 아래)이라
        #     영상면 회전은 세계 yaw 차의 **음수**다. 실측으로 확정했다 (2026-08-11,
        #     20230914 · 694쌍): 그대로 쓰면 ODM Δyaw 와 10° 이내 일치가 66.9% 인데
        #     부호를 뒤집으면 **98.7%** 다.
        A = Hm[:2, :2]
        dyaw = -float(np.arctan2(A[1, 0] - A[0, 1], A[0, 0] + A[1, 1]))
        out.append((i, j, src[idx], dst[idx], dyaw, int(k_.sum())))
        if verbose and (pi % 200 == 0 or pi == len(pairs) - 1):
            print(f"      매칭 {pi+1}/{len(pairs)} · 성립 {len(out)}  "
                  f"{time.time()-t0:.0f}s", flush=True)
    return out


# ══════════════════════════════════════════════════════════════════════
# 4. 번들조정 — 미지수 = 자세(3N) + 평면(1)
# ══════════════════════════════════════════════════════════════════════
def prepare(matches, cam):
    """매칭 화소를 중심 기준·왜곡 보정된 정규화 좌표로 미리 바꿔 둔다.

    초점을 **고정**하므로 이 변환이 최적화 도중 바뀌지 않는다 → 반복마다 다시 풀 필요가 없다.
    """
    pre = []
    for m in matches:
        i, j, a, b = m[0], m[1], m[2], m[3]
        xa, ya = undistort_norm(a[:, 0], a[:, 1], cam)
        xb, yb = undistort_norm(b[:, 0], b[:, 1], cam)
        pre.append((i, j, xa, ya, xb, yb))
    return pre


def average_yaw(matches, n, head, verbose=True):
    """짝별 Δyaw 를 **회전 평균**해 프레임별 yaw 를 세운다 (전역 상수 하나만 남긴다).

    ⚠ 왜 필요한가 (2026-08-11 실측)
        "yaw = 비행방위 + 상수" 로 두면 ODM 기준 잔차가 표준편차 12.8° 다.
        고도 400 m 에서 12.8° 는 영상 가장자리에서 지상 **80 m** 어긋남이다 —
        번들조정이 회복하기엔 너무 큰 초기 오차라 20 m 대에서 멈췄다.
        호모그래피는 **프레임마다 실제로 얼마나 돌았는지**를 직접 알려준다.

    푸는 법
        ψ_i 를 복소수 e^{iψ} 로 두면 Δ 제약이 선형이 된다. 그래프가 이어져 있으므로
        가중 라플라시안의 지배 고유벡터가 곧 해다 (거듭제곱 반복 15회면 충분).
        해는 **전역 회전 하나만큼 불정**이고, 그 하나는 `scan_yaw` 가 잡는다.
    """
    import scipy.sparse as sp

    rows, cols, vals = [], [], []
    for m in matches:
        if len(m) < 6:
            continue
        i, j, dyaw, w = m[0], m[1], m[4], float(m[5])
        e = np.exp(1j * dyaw)               # ψ_j = ψ_i + Δ  →  z_j = e^{iΔ} z_i
        rows += [j, i]
        cols += [i, j]
        vals += [w * e, w * np.conj(e)]
    if not rows:
        return None
    A = sp.coo_matrix((vals, (rows, cols)), shape=(n, n)).tocsr()
    deg = np.asarray(np.abs(A).sum(1)).ravel()
    deg[deg == 0] = 1.0
    z = np.exp(1j * head)                   # 비행방위에서 출발 — 연결 안 된 프레임의 답이 된다
    for _ in range(15):
        z = A @ z / deg
        m_ = np.abs(z)
        z = np.where(m_ > 1e-9, z / np.maximum(m_, 1e-9), np.exp(1j * head))
    psi = np.angle(z)
    if verbose:
        d = np.degrees((psi - head + np.pi) % (2 * np.pi) - np.pi)
        d = (d - np.median(d) + 180) % 360 - 180
        print(f"      회전 평균 · 비행방위 대비 산포 표준편차 {d.std():.1f}° "
              f"(상수만 쓰면 이만큼이 그대로 오차다)", flush=True)
    return psi


def estimate_mount(pre, C, head, z_cam, head_tol=np.deg2rad(25.0), verbose=True):
    """장착 yaw 오프셋과 평면 높이를 **닫힌 해로** 구한다 — 격자 탐색이 필요 없다.

    원리
        같은 지상점이 프레임 i·j 에서 찍힌 위치 차 `d`(정규화 좌표)는
        카메라가 움직인 GPS 기선 `t`(E,N) 에 **선형**으로 대응한다.
        연직 하방·yaw ψ·지상고 h 인 카메라라면

            d = −(1/h) · Rot(ψ) · D · t          D = diag(1, −1)   (영상 v 축이 아래)

        여기서 ψ = (비행방위) + (장착 오프셋). 프레임별 비행방위를 **양변에서 빼면**

            u = Rot(−비행방위_i) · d  =  −(1/h) · Rot(오프셋) · (D·t)  =  s·Rot(θ)·v

        가 되어, 남은 미지수는 **회전 하나와 배율 하나**뿐이다. 그러면 닫힌 해다:

            θ = atan2(Σ v×u, Σ v·u)      s = √(Σ|u|² / Σ|v|²)
            오프셋 = θ − π               h = 1/s      (음부호를 π 로 흡수)

    ⚠ 왜 격자 탐색을 버렸나 (2026-08-11 실측)
        10° 격자로 오프셋을 찾았더니 +131° 가 나왔는데 ODM 기준 정답은 +91° 였고,
        번들조정이 그 잘못된 골짜기에 갇혀 지상잔차 p90 이 120 m 에서 꿈쩍하지 않았다
        (ODM 대조 중앙 130 m). 평면 높이와 yaw 가 서로를 상쇄해 **격자로는 진짜
        최소점을 못 짚는다.** 닫힌 해는 초기값이 없으므로 그 함정 자체가 없다.

    ⚠ **같은 방향으로 나는 쌍만 쓴다** (2026-08-11 실측으로 확인)
        `d = 평균(점_j − 점_i)` 는 두 영상의 좌표계가 같을 때만 뜻이 있다.
        잔디깎기 비행은 인접 항로에서 기수가 180° 뒤집히므로, 그런 쌍을 섞으면
        두 좌표계가 다른 채로 빼는 셈이 된다 — 실측으로 오프셋이 84° 틀리게 나왔다.
        기수 차가 `head_tol` 안쪽인 쌍(같은 항로의 앞뒤 프레임)만 남긴다.

    ★ 각도가 틀려도 **지상고 h 는 맞는다**
        배율 s 는 회전과 무관하게 길이 비로만 정해진다. 그래서 h 를 먼저 확정하고,
        각도는 뒤에서 실제 지상잔차로 한 번 더 확인한다(`scan_yaw`).
    """
    U, V, W = [], [], []
    for (i, j, xa, ya, xb, yb) in pre:
        t = C[j, :2] - C[i, :2]
        nt = float(np.hypot(t[0], t[1]))
        if nt < 3.0:                      # 기선이 너무 짧으면 정보가 없다
            continue
        if abs((head[j] - head[i] + np.pi) % (2 * np.pi) - np.pi) > head_tol:
            continue                      # 기수가 다르면 두 영상 좌표계가 다르다
        d = np.array([float(np.mean(xb - xa)), float(np.mean(yb - ya))])
        a = -head[i]                      # 비행방위 되돌리기
        c, s = np.cos(a), np.sin(a)
        U.append([c * d[0] - s * d[1], s * d[0] + c * d[1]])
        V.append([t[0], -t[1]])           # D·t
        W.append(nt)
    if len(U) < 20:
        raise RuntimeError(f"장착 추정에 쓸 쌍이 {len(U)}개뿐 — 중단 "
                           f"(기수 차 {np.degrees(head_tol):.0f}° 이내)")
    U, V, W = np.array(U), np.array(V), np.array(W)

    keep = np.ones(len(U), bool)
    th = sc = 0.0
    for _ in range(3):                    # 잘못 매칭된 쌍을 두 번 솎는다
        w = W[keep]
        u, v = U[keep], V[keep]
        num = float(np.sum(w * (v[:, 0] * u[:, 1] - v[:, 1] * u[:, 0])))
        den = float(np.sum(w * (v[:, 0] * u[:, 0] + v[:, 1] * u[:, 1])))
        th = float(np.arctan2(num, den))
        sc = float(np.sqrt(max(np.sum(w * (u ** 2).sum(1)), 1e-30)
                           / max(np.sum(w * (v ** 2).sum(1)), 1e-30)))
        c, s = np.cos(th), np.sin(th)
        pred = sc * np.stack([c * V[:, 0] - s * V[:, 1], s * V[:, 0] + c * V[:, 1]], 1)
        r = np.linalg.norm(U - pred, axis=1) / np.maximum(W, 1.0)
        mad = float(np.median(np.abs(r - np.median(r)))) or 1e-12
        keep = r < np.median(r) + 3.0 * 1.4826 * mad
        if keep.sum() < 20:
            break

    off = float((th - np.pi + np.pi) % (2 * np.pi) - np.pi)
    h = 1.0 / max(sc, 1e-12)
    z = float(z_cam - h)
    if verbose:
        print(f"      닫힌 해 · 쌍 {int(keep.sum())}/{len(U)} · 장착 yaw 오프셋 "
              f"{np.degrees(off):+.1f}° · 지상고 {h:.0f} m → 평면 z {z:.1f} m", flush=True)
    return off, z


def scan_yaw(pre, C, head, z0, verbose=True):
    """장착 yaw 를 **실제 지상잔차**로 훑어 확인한다 (2° 격자, 전 프레임 회전 포함).

    닫힌 해가 주는 지상고 `z0` 는 회전과 무관해 믿을 수 있으므로, 여기서는 각도 하나만
    본다 — 1차원이라 격자가 안전하다. 앞서 각도·높이를 **함께** 격자로 찾다가
    가짜 최소점(+131°)에 빠진 적이 있다.
    """
    sub = pre[:min(len(pre), 120)]
    best = (0.0, 1e18)
    for off in np.deg2rad(np.arange(-180.0, 180.0, 2.0)):
        e = ground_resid(sub, mount_poses(head, off, 0.0, 0.0), C, z0)
        v = float(np.median(e)) if e.size else 1e18
        if v < best[1]:
            best = (float(off), v)
    if verbose:
        print(f"      yaw 확인 · {np.degrees(best[0]):+.0f}° "
              f"(지상잔차 중앙 {best[1]:.1f} m)", flush=True)
    return best[0]


def refine_mount(pre, C, head, yaw0, z0, verbose=True):
    """장착 pitch·roll 까지 포함해 상수 3개 + 평면 1개를 다듬는다 (Nelder-Mead)."""
    from scipy.optimize import minimize
    sub = pre[:min(len(pre), 120)]

    def cost(p):
        Rs = mount_poses(head, p[0], p[1], p[2])
        e = ground_resid(sub, Rs, C, float(p[3]))
        return float(np.median(e)) if e.size else 1e18

    # ⚠ 초기 심플렉스를 직접 준다 (2026-08-11 실측)
    #   Nelder-Mead 기본값은 각 좌표를 5% 씩 흔드는데, **0 에서 시작하는 좌표는 0.00025**
    #   만 흔든다 = 0.014°. pitch·roll 을 0 에서 출발시키면 사실상 얼어붙는다.
    #   실제로 그 상태로 돌리니 pitch +0.05° roll −0.05° 로 나와 장착 기울기를 못 찾았고,
    #   지상잔차가 50 m 에서 멈췄다 (ODM 자세를 넣었을 때의 하한은 4.5 m).
    #   ★ 기울기는 프레임 yaw 에 따라 지상에서 **반대 방향**으로 밀리므로
    #     (기수가 뒤집힌 인접 항로끼리 2배로 벌어진다) 절대 생략할 수 없다.
    p0 = np.array([yaw0, 0.0, 0.0, z0])
    step = np.array([np.deg2rad(4.0), np.deg2rad(4.0), np.deg2rad(4.0), 12.0])
    simplex = np.vstack([p0] + [p0 + np.eye(4)[k] * step[k] for k in range(4)])
    r = minimize(cost, p0, method="Nelder-Mead",
                 options=dict(xatol=1e-4, fatol=1e-3, maxiter=2000,
                              initial_simplex=simplex))
    # 한 번 더 — 첫 수렴점에서 같은 폭으로 다시 흔들어 국소 최소를 벗어난다
    p1 = r.x
    simplex = np.vstack([p1] + [p1 + np.eye(4)[k] * step[k] * 0.5 for k in range(4)])
    r = minimize(cost, p1, method="Nelder-Mead",
                 options=dict(xatol=1e-5, fatol=1e-4, maxiter=2000,
                              initial_simplex=simplex))
    off, pitch, roll, z = (float(v) for v in r.x)
    if verbose:
        print(f"      장착 상수 · yaw {np.degrees(off):+.1f}° pitch {np.degrees(pitch):+.2f}° "
              f"roll {np.degrees(roll):+.2f}° · 평면 z {z:.1f} m "
              f"· 지상잔차 중앙 {r.fun:.2f} m", flush=True)
    return off, pitch, roll, z


def ground_resid(pre, R_list, C, z):
    """매칭점 쌍을 각자 평면에 투영했을 때의 지상 거리차 (m)."""
    out = []
    for (i, j, xa, ya, xb, yb) in pre:
        gx1, gy1, _ = ground(xa, ya, R_list[i], C[i], z)
        gx2, gy2, _ = ground(xb, yb, R_list[j], C[j], z)
        out.append(np.hypot(gx1 - gx2, gy1 - gy2))
    return np.concatenate(out) if out else np.zeros(0)


def solve_bundle(pre, C0, cam, r0, z0, dC0=None, fix_plane=False, free_C=True,
                 gps_sigma=8.0, f_scale=2.0, max_nfev=60, verbose=True):
    """미지수 = 자세 3N (+ 위치 3N) (+ 평면 1). **초점은 고정한다.**

    ★ 3D 점 파라미터가 없다. 평면 가정 덕에 매칭점 쌍을 각자 평면에 투영해
      **지상에서 얼마나 어긋나는지**만 보면 되기 때문이다.

    ⚠ 초점을 자유로 두면 안 된다 (2026-08-11 실측으로 확인)
        초점과 평면 높이는 **둘 다 발자국 크기를 곱으로 정한다** — 한쪽을 키우고
        다른 쪽을 줄이면 잔차가 거의 그대로다(게이지 자유도). 둘을 동시에 풀었더니
        초점이 6.3배로 폭주하고 지상잔차가 38.7 m 로 끝났다.
        XMP 초점이 ODM 값과 3.5% 차이인데, 그 3.5% 는 평면 높이가 흡수한다.

    ⚠ 위치는 고정이 아니라 **GPS 사전분포**다
        ODM 자세(20230914)를 기준원점 차이(−42.3, −49.7 m)를 뺀 뒤 GPS 와 비교하면
        중앙 8.8 m 어긋난다. GPS 를 딱딱하게 고정하면 그 8.8 m 를 그대로 안고 간다
        (목표 격자 9.2 m 와 같은 크기다). 그래서 위치를 풀되 GPS 로 당긴다 —
        전역 기준(datum)은 GPS 가 잡으므로 누적 드리프트는 여전히 불가능하다.
    """
    from scipy.optimize import least_squares
    from scipy.sparse import lil_matrix

    n = len(C0)
    counts = [len(p[2]) for p in pre]
    tot = int(sum(counts))
    if tot == 0:
        raise RuntimeError("유효 매칭이 없다")

    nc = 3 * n if free_C else 0
    nz = 0 if fix_plane else 1
    w_gps = f_scale / max(gps_sigma, 1e-6)      # gps_sigma 만큼 밀리면 잔차 f_scale 하나

    def unpack(p):
        rv = p[:3 * n].reshape(n, 3)
        dC = p[3 * n:3 * n + nc].reshape(n, 3) if free_C else np.zeros((n, 3))
        z = z0 if fix_plane else p[3 * n + nc]
        return rv, dC, z

    def resid(p):
        rv, dC, z = unpack(p)
        Rs = [rodrigues(rv[i]) for i in range(n)]
        C = C0 + dC
        out = np.empty(2 * tot + (nc if free_C else 0))
        o = 0
        for (i, j, xa, ya, xb, yb), c in zip(pre, counts):
            gx1, gy1, _ = ground(xa, ya, Rs[i], C[i], z)
            gx2, gy2, _ = ground(xb, yb, Rs[j], C[j], z)
            out[o:o + c] = gx1 - gx2
            out[o + c:o + 2 * c] = gy1 - gy2
            o += 2 * c
        if free_C:
            out[o:] = (dC * w_gps).ravel()
        return out

    # 희소 야코비안 — 각 잔차는 프레임 두 개(+위치·평면)만 건드린다
    m = 2 * tot + (nc if free_C else 0)
    ncol = 3 * n + nc + nz
    J = lil_matrix((m, ncol), dtype=int)
    o = 0
    for (i, j, xa, ya, xb, yb), c in zip(pre, counts):
        for blk in (slice(o, o + c), slice(o + c, o + 2 * c)):
            J[blk, 3 * i:3 * i + 3] = 1
            J[blk, 3 * j:3 * j + 3] = 1
            if free_C:
                J[blk, 3 * n + 3 * i:3 * n + 3 * i + 3] = 1
                J[blk, 3 * n + 3 * j:3 * n + 3 * j + 3] = 1
            if nz:
                J[blk, ncol - 1] = 1
        o += 2 * c
    if free_C:
        for i in range(nc):
            J[2 * tot + i, 3 * n + i] = 1

    # ★ C0 는 **항상 GPS 원본**이다. 단계마다 직전 해를 기준으로 삼으면 사전분포가
    #   같이 끌려가 누적 드리프트를 허용하게 된다 — 그래서 시작점만 dC0 로 잇는다.
    p0 = np.concatenate(
        [r0.ravel()]
        + ([(np.zeros((n, 3)) if dC0 is None else np.asarray(dC0, float)).ravel()]
           if free_C else [])
        + ([] if fix_plane else [[z0]]))
    if verbose:
        print(f"      번들조정 · 미지수 {ncol} · 잔차 {m:,} · 매칭쌍 {len(pre)} "
              f"· f_scale {f_scale}", flush=True)
    t0 = time.time()
    # tr_solver="lsmr" + x_scale="jac" — 미지수가 1,600개 규모라 기본 설정으로는
    # 반복 상한에 먼저 걸린다(실측: max_nfev 60 에서 status 0 로 끝나 GPS 가 0.00 m 만 움직였다)
    sol = least_squares(resid, p0, jac_sparsity=J, method="trf", loss="huber",
                        f_scale=f_scale, max_nfev=max_nfev, x_scale="jac",
                        tr_solver="lsmr", tr_options={"maxiter": 60}, verbose=0)
    rv, dC, z = unpack(sol.x)
    e = ground_resid(pre, [rodrigues(rv[i]) for i in range(n)], C0 + dC, z)
    if verbose:
        gd = np.linalg.norm(dC[:, :2], axis=1)
        print(f"      수렴 {sol.status} · {time.time()-t0:.0f}s · 지상잔차 중앙 "
              f"{np.median(e):.2f} m · p90 {np.percentile(e, 90):.2f} m"
              + (f" · GPS 이동 중앙 {np.median(gd):.2f} m" if free_C else ""), flush=True)
    return rv, dC, float(z), e


# ══════════════════════════════════════════════════════════════════════
def solve_pose(date, out=None, nfeat=3000, k_neighbors=6, verbose=True):
    t_all = time.time()
    if verbose:
        print(f"■ 자체 solver · {date}", flush=True)
    rows = collect(date)
    if len(rows) < 20:
        raise RuntimeError(f"유효 프레임이 {len(rows)}장뿐 — 중단")
    C, ref = to_enu(rows)
    cam = {k: rows[0][k] for k in ("w", "h", "focal_px", "cx", "cy", "k1", "k2")}
    if verbose:
        print(f"  프레임 {len(rows)}장 · GPS 고도 중앙 {np.median(C[:,2]):.1f} m", flush=True)
        print(f"  내부표정 focal {cam['focal_px']:.1f}px · 주점 ({cam['cx']:.1f},{cam['cy']:.1f})"
              f" · k1 {cam['k1']:.4f} k2 {cam['k2']:.4f}", flush=True)

    # 비행 방향 (프레임별 진행 방위각)
    d = np.diff(C[:, :2], axis=0, prepend=C[:1, :2])
    if len(d) > 1:
        d[0] = d[1]
    head = np.arctan2(d[:, 0], d[:, 1])

    if verbose:
        print("  ① 특징점 …", flush=True)
    feats = detect(rows, nfeat, verbose)
    pairs = pair_list(C, k_neighbors)
    if verbose:
        print(f"  ② 매칭 · GPS 이웃 {k_neighbors}개 → 후보쌍 {len(pairs)}", flush=True)
    matches = match_pairs(feats, pairs, cam, verbose=verbose)
    if len(matches) < 10:
        raise RuntimeError(f"성립한 매칭쌍이 {len(matches)}개뿐 — 중단")
    pre = prepare(matches, cam)

    # ③ 장착 상수(yaw·pitch·roll) + 평면 높이 — 닫힌 해 → Nelder-Mead 다듬기
    #
    #   ★ 짐벌이 없으므로 기체 대비 카메라 자세는 비행 내내 **상수**다.
    #     그래서 프레임 269장의 초기 자세를 상수 3개로 한꺼번에 세운다.
    #   ⚠ 이 단계를 대충 하면 나머지가 전부 무너진다 — 상수 yaw 가 40° 틀렸을 때
    #     번들조정이 그 골짜기에 갇혀 지상잔차 p90 이 120 m 에서 안 내려갔다(실측).
    if verbose:
        print("  ③ 회전 평균 · 장착 상수 · 평면 높이 …", flush=True)
    z_hi = float(np.median(C[:, 2]))
    psi = average_yaw(matches, len(rows), head, verbose)
    if psi is None:
        psi = head
    _, z0 = estimate_mount(pre, C, psi, z_hi, verbose=verbose)
    yaw0 = scan_yaw(pre, C, psi, z0, verbose)
    off0, pitch0, roll0, z0 = refine_mount(pre, C, psi, yaw0, z0, verbose)
    r0 = np.array([inv_rodrigues(R) for R in mount_poses(psi, off0, pitch0, roll0)])

    # ④ 번들조정 — 거친 → 고운 (huber 폭을 좁혀 가며 basin 을 좁힌다)
    if verbose:
        print("  ④ 번들조정 …", flush=True)
    C_gps, dC = C, None
    for fs, nfev in ((8.0, 80), (2.5, 80), (1.0, 120)):
        rv, dC, z0, e = solve_bundle(pre, C_gps, cam, r0, z0, dC0=dC,
                                     f_scale=fs, max_nfev=nfev, verbose=verbose)
        r0 = rv
    C, z = C_gps + dC, z0
    gps_move = np.linalg.norm(dC[:, :2], axis=1)

    shots = {}
    for i, r in enumerate(rows):
        R = rodrigues(rv[i])
        shots[r["name"]] = {"R": [[float(v) for v in row] for row in R],
                            "C": [float(v) for v in C[i]]}
    tilt = np.degrees([np.arccos(np.clip(-(rodrigues(rv[i]).T @ [0, 0, 1.0])[2], -1, 1))
                       for i in range(len(rows))])
    meta = {
        "date": date, "recipe": RECIPE,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "camera": {"projection_type": "perspective", "width": cam["w"], "height": cam["h"],
                   "focal": cam["focal_px"] / max(cam["w"], cam["h"]),
                   "k1": cam["k1"], "k2": cam["k2"]},
        "reference_lla": ref, "shots": shots, "n_shots": len(shots),
        "sfm": {"shots_reconstructed": len(shots), "shots_initial": len(rows),
                "reconstructed_ratio": 1.0,
                "match_pairs": len(matches),
                "ground_residual_m": {"median": round(float(np.median(e)), 3),
                                      "p90": round(float(np.percentile(e, 90)), 3)}},
        "camera_z": {"p5": round(float(np.percentile(C[:, 2], 5)), 2),
                     "median": round(float(np.median(C[:, 2])), 2),
                     "p95": round(float(np.percentile(C[:, 2], 95)), 2)},
        "z_hint": {"p1": round(z - 8, 2), "p5": round(z - 4, 2),
                   "p25": round(z + 4, 2), "p50": round(z + 12, 2), "n_points": 0},
        # GPS 사전분포에서 얼마나 밀려났나 (고정이 아니라 당김이다 — solve_bundle 참조)
        "gps_residual_m": {"median": round(float(np.median(gps_move)), 2),
                           "p90": round(float(np.percentile(gps_move, 90)), 2),
                           "max": round(float(gps_move.max()), 2)},
        "plane_z": round(float(z), 2),
        "mount_yaw_deg": round(float(np.degrees(off0)), 1),
        "tilt_deg": {"median": round(float(np.median(tilt)), 2),
                     "p90": round(float(np.percentile(tilt, 90)), 2)},
        "elapsed_sec": {"solver": round(time.time() - t_all, 1)},
    }
    out = out or os.path.join(POSE_DIR, f"{date}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    if verbose:
        print(f"  ✅ {out}")
        print(f"     자세 {len(shots)}장 · 평면 z {z:.1f} m · 광축 기울기 중앙 "
              f"{meta['tilt_deg']['median']}° · 지상잔차 중앙 "
              f"{meta['sfm']['ground_residual_m']['median']} m · {meta['elapsed_sec']['solver']:.0f}초")
    return meta


# ══════════════════════════════════════════════════════════════════════
def _enu_shift(ref_from, ref_to):
    """ENU 원점이 다른 두 자세 파일을 같은 좌표계로 옮기는 평행이동 (E, N).

    ⚠ 이걸 빼먹으면 대조가 통째로 틀린다 (2026-08-11 실측)
      우리 원점은 프레임 GPS 의 중앙값, ODM 원점은 ODM 이 정한 값이라 20230914 에서
      (−42.3, −49.7) m 차이가 났다. 보정 없이 재면 65 m 가 오차로 둔갑한다.
    """
    import pyproj
    g = pyproj.Geod(ellps="WGS84")
    az, _, d = g.inv(ref_to["longitude"], ref_to["latitude"],
                     ref_from["longitude"], ref_from["latitude"])
    a = np.deg2rad(az)
    return np.array([d * np.sin(a), d * np.cos(a)])


def compare(date, ours=None):
    """ODM 자세와 대조 — 같은 지상점을 얼마나 다르게 찍나 (지상 m)."""
    a = json.load(open(ours or os.path.join(POSE_DIR, f"{date}.json"), encoding="utf-8"))
    b_path = os.path.join(POSE_DIR, f"{date}_odm.json")
    if not os.path.exists(b_path):
        b_path = os.path.join(POSE_DIR, f"{date}_primary.json")
    if not os.path.exists(b_path):
        print(f"대조할 ODM 자세가 없다: {b_path}")
        return
    b = json.load(open(b_path, encoding="utf-8"))
    ca, cb = a["camera"], b["camera"]
    common = sorted(set(a["shots"]) & set(b["shots"]))
    print(f"공통 프레임 {len(common)} / 우리 {a['n_shots']} · ODM {b['n_shots']}")
    if not common:
        return
    z = a.get("plane_z") or 100.0
    # ★ ENU 원점이 다르면 그 차이가 통째로 오차로 잡힌다 — 먼저 같은 좌표계로 옮긴다
    shift = _enu_shift(b["reference_lla"], a["reference_lla"])
    print(f"ENU 원점 차이 보정 : ({shift[0]:+.1f}, {shift[1]:+.1f}) m")
    # 영상 중심·네 귀퉁이를 각자 평면에 투영해 지상 거리 차이를 본다
    W, H = ca["width"], ca["height"]
    pts = [(W / 2, H / 2), (W * .2, H * .2), (W * .8, H * .2), (W * .2, H * .8), (W * .8, H * .8)]
    dif = []
    for nm in common:
        for (u, v) in pts:
            g = []
            for src, cm in ((a, ca), (b, cb)):
                s = src["shots"][nm]
                R = np.asarray(s["R"], float); Cc = np.asarray(s["C"], float).copy()
                if src is b:
                    Cc[:2] += shift
                f = cm["focal"] * max(cm["width"], cm["height"])
                x = (u - (cm["width"] - 1) / 2) / f
                y = (v - (cm["height"] - 1) / 2) / f
                r2 = x * x + y * y
                d = 1 + cm.get("k1", 0) * r2 + cm.get("k2", 0) * r2 * r2
                gx, gy, ok = ground(np.array([x / d]), np.array([y / d]), R, Cc, z)
                g.append((gx[0], gy[0]))
            dif.append(np.hypot(g[0][0] - g[1][0], g[0][1] - g[1][1]))
    dif = np.array(dif)
    print(f"\n지상 투영 차이 (평면 z={z:.0f}m · 프레임당 5점)")
    print(f"  중앙 {np.median(dif):8.2f} m")
    print(f"  p90  {np.percentile(dif, 90):8.2f} m")
    print(f"  p99  {np.percentile(dif, 99):8.2f} m")
    print(f"\n[판정] 목표 격자가 9.2m 이므로 **중앙 2m 안쪽이면 충분**하다.")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="algae_ortho.solver")
    ap.add_argument("date")
    ap.add_argument("--compare", action="store_true", help="ODM 자세와 대조만")
    ap.add_argument("--out", default=None)
    ap.add_argument("--nfeat", type=int, default=3000)
    ap.add_argument("--neighbors", type=int, default=6)
    a = ap.parse_args(argv)
    if a.compare:
        return compare(a.date, a.out) or 0
    solve_pose(a.date, a.out, a.nfeat, a.neighbors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
