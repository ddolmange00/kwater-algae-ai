# -*- coding: utf-8 -*-
r"""6자유도 SfM 기반 정사보정 — 모자이크의 정확한 판.

    python greenalgae/pose/sfm.py 20221021 --out ./sfm
    python greenalgae/pose/sfm.py 20221013 --source ndci --cell 1.0 --wgs84

왜 평면 호모그래피(mosaic.py)로는 부족한가 — docs/MOSAIC.md §10 요약:
    · 프레임당 평면 하나로는 기복 100~250 m 지형을 못 덮는다. 매칭 데이터가 균일 축척 해를
      거부해서 모자이크가 사영 왜곡으로 휜다 (20221021: 지상축척 306 m, 정답 377).
    · GPS 로 잡으려 해도, 호모그래피가 주는 건 '광축이 지면에 닿는 점'이라 짐벌 없는 기울기
      때문에 GPS 와 70~180 m 어긋난다. 세게 걸 수가 없다.

6dof 로 풀면 두 문제가 동시에 사라진다:
    · GPS 가 **카메라 중심**을 직접 구속한다. 기울기 오염이 없다 → σ 1.5 m 로 세게 걸 수 있다.
    · 그래서 축척이 GPS 미터로 절대 고정된다. 사영 드리프트가 생길 자유도 자체가 없다.
    · 지형 기복은 3D 점으로 표현되므로 평면 가정을 강요하지 않는다.

그리고 정사보정은 **수면 평면**에만 하면 된다. 물은 완전한 평면이라 광선-평면 교점이 정확하다.
육상은 기복 때문에 틀어지지만 어차피 NDWI 로 버린다.

파이프라인
    ① 매칭+트랙   SIFT → 에센셜 행렬로 걸러 쌍 매칭(특징점 ID 보존) → union-find 로 트랙
    ② 회전 초기화 상대회전을 신장트리로 이어 붙이고, 베이스라인 방향 ↔ GPS 변위로 전역회전 결정
    ③ 삼각측량    트랙별 3D 점 (DLT + 시차각·cheirality·고도·재투영 걸러내기)
    ④ 번들조정    (R_i, C_i, X_k) 를 **픽셀** 재투영오차로 동시 최적화 + GPS prior
    ⑤ 정사보정    수면 평면 z=0 으로 광선 투영 → 격자 → 픽셀별 중앙값
    ⑥ 출력        GeoTIFF (UTM 52N, --wgs84 면 EPSG:4326 도)

※ 회전 초기값을 mosaic.py 의 호모그래피에서 뽑으려 했으나 **못 쓴다**. 평면 모자이크는
  기울기를 사영항이 아니라 아핀부에 흡수해서, 뽑아 보면 전 프레임이 완벽한 나디르
  (R[2,2] = −1.000)로 나온다. 실제 기울기는 13~27°이고 그 상태로 6dof 를 만들면 코너가
  74 m 어긋난다. 에센셜 행렬 경로는 기울기 중앙 18.3°(범위 3.4~55.7°)로 제대로 복원한다.
"""
import argparse
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mosaic as M                      # 프레임 메타·카메라·왜곡·UTM·렌더 도우미 재사용

SIGMA_PIX = 1.0        # 재투영오차 표준편차 (픽셀) — SIFT 정확도
SIGMA_GPS_XY = 1.5     # GPS 수평 표준편차 (m). XMP GPSXYAccuracy 실측 1.10
SIGMA_GPS_Z = 2.0      # GPS 수직 표준편차 (m). XMP GPSZAccuracy 실측 1.33


# ══════════════════════════════════════════════════════════════════════
#  ① 매칭 + 트랙
# ══════════════════════════════════════════════════════════════════════
def build_tracks(frames, scale=0.5, nfeat=4000, ratio=0.75, ransac=2.0,
                 min_inl=30, neigh_time=2, neigh_gps=6, gps_radius=250.0,
                 min_len=3, max_tracks=12000):
    """SIFT 매칭 → 트랙. mosaic.build_matches 와 달리 **특징점 ID를 보존**한다.

    트랙 = 여러 프레임에 걸쳐 같은 3D 점을 가리키는 관측들의 묶음. union-find 로 쌍 매칭을
    이어 붙여 만든다. 삼각측량과 번들조정은 트랙 단위로 돌아간다.
    """
    import cv2
    cv2.setRNGSeed(M.SEED)                     # findEssentialMat/recoverPose RANSAC 재현성
    n = len(frames)
    K, dist = M.camera_model(frames[0])

    print(f"[SfM] SIFT 검출 — {n}장 (축소 {scale}, 최대 {nfeat}점)")
    sift = cv2.SIFT_create(nfeatures=nfeat)
    kps, dess = [], []
    t0 = time.time()
    for i, fr in enumerate(frames):
        kp, des = sift.detectAndCompute(M._prep_gray(fr["path"], scale), None)
        pts = np.array([k.pt for k in kp], np.float64) / scale if kp else np.zeros((0, 2))
        kps.append(M.undistort_norm(pts, K, dist) if len(pts) else np.zeros((0, 2)))
        dess.append(des if des is not None else np.zeros((0, 128), np.float32))
        if (i + 1) % 40 == 0 or i + 1 == n:
            print(f"   검출 {i+1}/{n}  ({time.time()-t0:.0f}s)")

    xy = np.array([M.utm52n(f["lat"], f["lon"]) for f in frames])
    cand = set()
    for i in range(n):
        for d in range(1, neigh_time + 1):
            if i + d < n:
                cand.add((i, i + d))
        dd = np.hypot(*(xy - xy[i]).T)
        dd[i] = np.inf
        for j in np.argsort(dd)[:neigh_gps]:
            if dd[j] < gps_radius:
                cand.add((min(i, int(j)), max(i, int(j))))
    cand = sorted(cand)
    print(f"[SfM] 후보 쌍 {len(cand)}개")

    # union-find (프레임, 특징점) → 트랙
    off = np.r_[0, np.cumsum([len(k) for k in kps])]
    parent = np.arange(off[-1])

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    knn2 = _knn2_matcher(dess, ratio)
    rel = []                                  # (i, j, R_rel, t_rel, inlier수)
    npair, t0 = 0, time.time()
    for c, (i, j) in enumerate(cand, 1):
        if len(dess[i]) < 10 or len(dess[j]) < 10:
            continue
        qi, ti = knn2(i, j)
        if len(qi) < 8:
            continue
        # 정규화 좌표에서 에센셜 행렬로 걸러낸다 (내부표정을 아니까 F 보다 정확하다)
        E, mask = cv2.findEssentialMat(kps[i][qi], kps[j][ti], np.eye(3),
                                       cv2.RANSAC, 0.999, ransac / K[0, 0])
        if E is None or mask is None:
            continue
        keep = mask.ravel().astype(bool)
        if keep.sum() < min_inl:
            continue
        # 상대 자세도 같이 뽑는다 — 호모그래피는 기울기를 못 살리므로 이게 회전 초기값이 된다
        nin, R_rel, t_rel, _ = cv2.recoverPose(E, kps[i][qi][keep], kps[j][ti][keep],
                                               np.eye(3))
        if nin < min_inl // 2:
            continue
        rel.append((i, j, R_rel, t_rel.ravel(), int(keep.sum())))
        for a, b in zip(qi[keep], ti[keep]):
            union(off[i] + a, off[j] + b)
        npair += 1
        if c % 100 == 0 or c == len(cand):
            print(f"   매칭 {c}/{len(cand)}  채택 {npair}쌍  ({time.time()-t0:.0f}s)")

    # 트랙 수집
    groups = {}
    img_of = np.repeat(np.arange(n), [len(k) for k in kps])
    for a in range(off[-1]):
        groups.setdefault(find(a), []).append(a)

    tracks = []
    for g in groups.values():
        if len(g) < min_len:
            continue
        imgs = img_of[g]
        if len(set(imgs.tolist())) != len(imgs):      # 한 프레임에 두 점 → 잘못된 병합
            continue
        tracks.append([(int(im), kps[im][a - off[im]]) for im, a in zip(imgs, g)])

    tracks.sort(key=len, reverse=True)
    if len(tracks) > max_tracks:                      # 긴 트랙 우선 + 공간 분산
        step = max(1, len(tracks) // max_tracks)
        tracks = tracks[:max_tracks // 2] + tracks[max_tracks // 2::step]
        tracks = tracks[:max_tracks]
    ln = np.array([len(t) for t in tracks])
    print(f"[SfM] 트랙 {len(tracks)}개 · 관측 {int(ln.sum())}개 · "
          f"길이 중앙 {np.median(ln):.0f} 최대 {ln.max()}  · 상대자세 {len(rel)}쌍")
    return tracks, rel


def _knn2_matcher(dess, ratio):
    """(i, j) → (qi, ti) — 2-NN + 비율 검정. torch 가 있으면 GPU/CPU 텐서로, 없으면 cv2.

    BFMatcher(NORM_L2).knnMatch(k=2) 와 같은 규칙이다 — 결과가 같아야 트랙이 같다.
    842쌍 × 4000×4000 거리행렬이 CPU 에서 ~20 s, GPU 에서 수 초.
    """
    try:
        import torch
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        td = [torch.as_tensor(d, dtype=torch.float32, device=dev) for d in dess]

        def knn(i, j):
            D = torch.cdist(td[i], td[j])                         # (ni, nj)
            v, ix = D.topk(2, dim=1, largest=False)
            good = v[:, 0] < ratio * v[:, 1]
            qi = torch.nonzero(good).ravel()
            return qi.cpu().numpy(), ix[good, 0].cpu().numpy()
        print(f"[SfM] 매칭 — torch ({dev})")
        return knn
    except ImportError:
        import cv2
        bf = cv2.BFMatcher()

        def knn(i, j):
            good = [m for m, nn in bf.knnMatch(dess[i], dess[j], k=2)
                    if m.distance < ratio * nn.distance]
            return (np.array([m.queryIdx for m in good], int),
                    np.array([m.trainIdx for m in good], int))
        print("[SfM] 매칭 — cv2 BFMatcher (torch 없음)")
        return knn


def save_tracks(path, tracks, rel):
    cnt = np.array([len(t) for t in tracks], np.int32)
    img = np.concatenate([[o[0] for o in t] for t in tracks]).astype(np.int32)
    uv = np.concatenate([[o[1] for o in t] for t in tracks]).astype(np.float32)
    np.savez_compressed(
        path, cnt=cnt, img=img, uv=uv,
        rel_ij=np.array([[r[0], r[1]] for r in rel], np.int32),
        rel_R=np.stack([r[2] for r in rel]) if rel else np.zeros((0, 3, 3)),
        rel_t=np.stack([r[3] for r in rel]) if rel else np.zeros((0, 3)),
        rel_n=np.array([r[4] for r in rel], np.int32))


def load_tracks(path):
    # ⚠ NpzFile 은 `z["img"]` 를 부를 때마다 압축을 다시 푼다. 관측마다 인덱싱했더니
    #   20230831(관측 85,286) 에서 **289 s** 가 여기서 나갔다 (번들조정 34 s 보다 훨씬 길다).
    #   배열을 한 번만 꺼내 둔다 → 0.5 s.
    z = np.load(path)
    cnt, img, uv = z["cnt"], z["img"], z["uv"].astype(np.float64)
    rel_ij, rel_R, rel_t, rel_n = z["rel_ij"], z["rel_R"], z["rel_t"], z["rel_n"]
    off = np.r_[0, np.cumsum(cnt)]
    tracks = [[(int(img[k]), uv[k]) for k in range(off[t], off[t + 1])] for t in range(len(cnt))]
    rel = [(int(rel_ij[k, 0]), int(rel_ij[k, 1]), rel_R[k], rel_t[k], int(rel_n[k]))
           for k in range(len(rel_n))]
    return tracks, rel


def init_rotations(n, rel, gps_xyz):
    """상대회전을 신장트리로 이어 전역 회전을 만든다.

    호모그래피에서 회전을 뽑는 방법은 못 쓴다 — 평면 모자이크는 기울기를 사영항이 아니라
    아핀부(전단·비등방축척)에 흡수해서, 뽑아 보면 모든 프레임이 완벽한 나디르(R[2,2]=−1.000)
    로 나온다. 실제로는 13~27° 기울어져 있고, 그 상태로 6dof 모델을 만들면 코너가 74 m
    어긋난다 (검증 완료).

    상대회전은 정규직교라 체인을 곱해도 축척처럼 발산하지 않는다. 남는 것은 전역 회전
    자유도 하나뿐인데, 에센셜 행렬이 같이 주는 **베이스라인 방향**을 GPS 변위 방향과
    맞추면 (Kabsch) 딱 정해진다.
    """
    adj = {}
    for (i, j, R, t, w) in rel:
        adj.setdefault(i, []).append((j, w, R))            # R_j = R @ R_i
        adj.setdefault(j, []).append((i, w, R.T))
    if not adj:
        raise SystemExit("상대자세 쌍이 없다.")
    import heapq
    root = max(adj, key=lambda i: sum(w for _, w, _ in adj[i]))
    Rl = [None] * n
    Rl[root] = np.eye(3)
    heap = [(-w, root, j, R) for j, w, R in adj[root]]
    heapq.heapify(heap)
    while heap:
        _, i, j, R = heapq.heappop(heap)
        if Rl[j] is not None:
            continue
        Rl[j] = R @ Rl[i]
        for k, w, Rk in adj.get(j, []):
            if Rl[k] is None:
                heapq.heappush(heap, (-w, j, k, Rk))
    linked = [i for i in range(n) if Rl[i] is not None]

    # 전역 회전 Rg: v_ij = −(R_j^local)^T t_ij 가 GPS 변위 방향 d_ij 와 맞도록
    V, D = [], []
    for (i, j, R, t, w) in rel:
        if Rl[i] is None or Rl[j] is None:
            continue
        d = gps_xyz[j] - gps_xyz[i]
        nd = np.linalg.norm(d)
        if nd < 20:                                        # 너무 가까우면 방향이 불안정
            continue
        V.append(-(Rl[j].T @ t) * w)
        D.append(d / nd * w)
    V, D = np.array(V), np.array(D)
    U, _, Vt = np.linalg.svd(V.T @ D)                      # Kabsch: Rg^T v ≈ d
    Rg_T = U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt
    Rg = Rg_T.T
    R = np.stack([Rl[i] @ Rg for i in linked])
    cos = np.clip(-R[:, 2, 2], -1, 1)
    print(f"[SfM] 회전 초기화 {len(linked)}/{n}장 (베이스라인 {len(V)}개로 전역회전 결정)")
    print(f"      나디르 대비 기울기  중앙 {np.degrees(np.arccos(cos)).mean():.1f}° "
          f"범위 {np.degrees(np.arccos(cos)).min():.1f}~{np.degrees(np.arccos(cos)).max():.1f}°"
          f"   ← DLS 실측 13~27° 와 비교할 것")
    return R, linked


# ══════════════════════════════════════════════════════════════════════
#  ② 포즈 초기화 — 호모그래피 해 + GPS
# ══════════════════════════════════════════════════════════════════════
def rodrigues(r):
    """(n,3) 회전벡터 → (n,3,3). 벡터화."""
    th = np.linalg.norm(r, axis=1, keepdims=True)
    k = r / np.maximum(th, 1e-12)
    K = np.zeros((len(r), 3, 3))
    K[:, 0, 1], K[:, 0, 2] = -k[:, 2], k[:, 1]
    K[:, 1, 0], K[:, 1, 2] = k[:, 2], -k[:, 0]
    K[:, 2, 0], K[:, 2, 1] = -k[:, 1], k[:, 0]
    c, s = np.cos(th)[:, :, None], np.sin(th)[:, :, None]
    return (np.eye(3) * c + s * K + (1 - c) * (k[:, :, None] * k[:, None, :]))


def inv_rodrigues(R):
    """(n,3,3) → (n,3)."""
    import cv2
    return np.stack([cv2.Rodrigues(r)[0].ravel() for r in R])


# ══════════════════════════════════════════════════════════════════════
#  ③ 삼각측량
# ══════════════════════════════════════════════════════════════════════
def triangulate(tracks, R, C, pos, z_lim=(-400.0, 600.0), max_rep_px=80.0,
                min_angle_deg=1.5, f_px=1439.0):
    """트랙별 3D 점 (선형 DLT) + 걸러내기.

    거르지 않으면 번들이 발산한다. 실제로 처음엔 점 고도가 −1.2e10 까지 튀었다.
    · 시차각이 작으면 깊이가 사실상 미정 → 버린다
    · 모든 뷰에서 카메라 앞(양의 깊이)이어야 한다
    · 수면 기준 고도가 상식 범위여야 한다 (호수 −, 산 +)
    · 초기 재투영이 너무 크면 잘못 병합된 트랙이다
    """
    X = np.zeros((len(tracks), 3))
    ok = np.zeros(len(tracks), bool)
    drop = dict(short=0, dlt=0, angle=0, cheir=0, alt=0, rep=0)
    for t, obs in enumerate(tracks):
        ks = [pos[im] for im, _ in obs if im in pos]
        uvs = [uv for im, uv in obs if im in pos]
        if len(ks) < 2:
            drop["short"] += 1
            continue
        rows = []
        for k, uv in zip(ks, uvs):
            P = np.hstack([R[k], -R[k] @ C[k][:, None]])       # 3x4
            rows.append(uv[0] * P[2] - P[0])
            rows.append(uv[1] * P[2] - P[1])
        _, _, Vt = np.linalg.svd(np.array(rows))
        h = Vt[-1]
        if abs(h[3]) < 1e-12:
            drop["dlt"] += 1
            continue
        x = h[:3] / h[3]
        # 시차각: 가장 멀리 떨어진 두 카메라에서 본 방향 사이 각
        dirs = np.array([x - C[k] for k in ks])
        dn = dirs / np.maximum(np.linalg.norm(dirs, axis=1, keepdims=True), 1e-9)
        cosmin = (dn @ dn.T).min()
        if math.degrees(math.acos(max(-1.0, min(1.0, cosmin)))) < min_angle_deg:
            drop["angle"] += 1
            continue
        xc = np.array([R[k] @ (x - C[k]) for k in ks])
        if (xc[:, 2] <= 1e-6).any():
            drop["cheir"] += 1
            continue
        if not (z_lim[0] <= x[2] <= z_lim[1]):
            drop["alt"] += 1
            continue
        rep = np.hypot(*((xc[:, :2] / xc[:, 2:3] - np.array(uvs)) * f_px).T)
        if np.median(rep) > max_rep_px:
            drop["rep"] += 1
            continue
        X[t], ok[t] = x, True
    print(f"[SfM] 삼각측량 {ok.sum()}/{len(tracks)}  탈락: " +
          " ".join(f"{k}={v}" for k, v in drop.items() if v))
    return X, ok


# ══════════════════════════════════════════════════════════════════════
#  ④ 번들조정
# ══════════════════════════════════════════════════════════════════════
def bundle_sfm(R, C, X, obs_cam, obs_pt, obs_uv, gps, f_px,
               sigma_pix=SIGMA_PIX, sxy=SIGMA_GPS_XY, sz=SIGMA_GPS_Z,
               max_nfev=200, verbose=2):
    """(R_i, C_i, X_k) 동시 최적화.

    잔차 ① 재투영 (픽셀)          — 관측당 2개
          ② GPS 카메라중심 (m)    — 카메라당 3개.  ★ 기울기 오염이 없어 세게 걸 수 있다.
    """
    from scipy.optimize import least_squares
    from scipy.sparse import csr_matrix

    ncam, npt, nobs = len(C), len(X), len(obs_cam)
    rv = inv_rodrigues(R)
    p0 = np.concatenate([rv.ravel(), C.ravel(), X.ravel()])
    sg = np.array([sxy, sxy, sz])

    def unpack(p):
        rv = p[:ncam * 3].reshape(ncam, 3)
        Cc = p[ncam * 3:ncam * 6].reshape(ncam, 3)
        Xx = p[ncam * 6:].reshape(npt, 3)
        return rodrigues(rv), Cc, Xx

    def resid(p):
        Rr, Cc, Xx = unpack(p)
        d = Xx[obs_pt] - Cc[obs_cam]                       # (nobs,3) world
        xc = np.einsum("nij,nj->ni", Rr[obs_cam], d)       # → camera
        z = np.where(np.abs(xc[:, 2]) < 1e-6, 1e-6, xc[:, 2])
        proj = xc[:, :2] / z[:, None]
        rep = ((proj - obs_uv) * (f_px / sigma_pix)).ravel()
        return np.concatenate([rep, ((Cc - gps) / sg).ravel()])

    # 야코비안 희소구조: 재투영은 카메라 6열 + 점 3열, GPS 는 카메라 중심 3열
    rows_r = np.repeat(np.arange(2 * nobs), 9)
    cr = np.concatenate([obs_cam[:, None] * 3 + np.arange(3),
                         ncam * 3 + obs_cam[:, None] * 3 + np.arange(3),
                         ncam * 6 + obs_pt[:, None] * 3 + np.arange(3)], 1)
    cols_r = np.repeat(cr, 2, axis=0).ravel()
    rows_g = np.repeat(np.arange(2 * nobs, 2 * nobs + 3 * ncam), 3)
    cols_g = np.repeat((ncam * 3 + np.arange(ncam)[:, None] * 3 + np.arange(3)),
                       3, axis=0).ravel()
    S = csr_matrix((np.ones(len(rows_r) + len(rows_g), np.int8),
                    (np.r_[rows_r, rows_g], np.r_[cols_r, cols_g])),
                   shape=(2 * nobs + 3 * ncam, len(p0)))

    def report(p, tag):
        Rr, Cc, Xx = unpack(p)
        d = Xx[obs_pt] - Cc[obs_cam]
        xc = np.einsum("nij,nj->ni", Rr[obs_cam], d)
        z = np.where(np.abs(xc[:, 2]) < 1e-6, 1e-6, xc[:, 2])
        e = np.hypot(*((xc[:, :2] / z[:, None] - obs_uv) * f_px).T)
        g = np.linalg.norm(Cc - gps, axis=1)
        print(f"   {tag}  재투영 중앙 {np.median(e):7.2f} px  p90 {np.percentile(e,90):8.2f} px"
              f"  |  GPS 중앙 {np.median(g):5.2f} m  p90 {np.percentile(g,90):5.2f} m"
              f"  |  점 고도 p10 {np.percentile(Xx[:,2],10):6.1f} "
              f"p50 {np.percentile(Xx[:,2],50):6.1f} p90 {np.percentile(Xx[:,2],90):6.1f} m")

    print(f"[번들] 카메라 {ncam} · 3D점 {npt} · 관측 {nobs} · 파라미터 {len(p0)}")
    report(p0, "초기 ")
    t0 = time.time()

    # ★ torch 가 있으면 GPU/CPU LM + Schur 보완 (greenalgae/pose/bundle.py) — 같은 잔차, 같은 2단계.
    #   scipy 판은 20230831 에서 251 s 걸리고도 200회 상한에서 수렴 못 한 채 멈췄다.
    try:
        from . import bundle as _bundle
    except ImportError:                          # `python greenalgae/pose/sfm.py` 로 직접 실행
        import bundle as _bundle                 # noqa
    try:
        import torch  # noqa: F401
        has_torch = True
    except ImportError:
        has_torch = False
    if has_torch:
        def _rep(rv_, C_, X_, tag):
            report(np.concatenate([rv_.ravel(), C_.ravel(), X_.ravel()]), f"{tag}단계")
        rv2, C2, X2 = _bundle.solve(rv, C, X, obs_cam, obs_pt, obs_uv, gps, f_px, sigma_pix, sg,
                                    phases=(("linear", 1.0, max_nfev), ("huber", 3.0, max_nfev)),
                                    report=_rep)
        print(f"[번들] 완료 {time.time()-t0:.0f}s")
        return rodrigues(rv2), C2, X2

    # 2단계로 나눈다. 초기 잔차가 ~30 px 인데 Huber f_scale=3 을 바로 걸면 모든 관측이
    # 이상치 취급되어 손실이 선형이 되고 기울기가 죽는다 (실제로 44회 만에 ftol 로 멈췄다).
    # ① 순수 최소제곱으로 골짜기에 들어간 뒤  ② Huber 로 잘못 병합된 트랙을 걷어낸다.
    x = p0
    for phase, (loss, fs, nf) in enumerate(
            [("linear", 1.0, max_nfev), ("huber", 3.0, max_nfev)], 1):
        sol = least_squares(resid, x, jac_sparsity=S, x_scale="jac",
                            loss=loss, f_scale=fs, method="trf",
                            max_nfev=nf, verbose=verbose)
        x = sol.x
        report(x, f"{phase}단계({loss})")
    print(f"[번들] 완료 {time.time()-t0:.0f}s")
    return unpack(x)


# ══════════════════════════════════════════════════════════════════════
#  ⑤ 수면 평면 정사보정
# ══════════════════════════════════════════════════════════════════════
def render_plane(frames, idx, R, C, source, dataset_dir, preds_dir, cell,
                 tile=384, cache_n=64, z=0.0):
    """수면 평면(z) 위 격자에 정사보정. 물은 완전 평면이라 광선-평면 교점이 정확하다."""
    import cv2
    K, dist = M.camera_model(frames[0])
    f_px, cx, cy = K[0, 0], K[0, 2], K[1, 2]
    W, Hh = frames[0]["W"], frames[0]["H"]

    # 프레임별 지상 풋프린트: 이미지 네 코너의 광선을 평면과 만나게 한다
    corners, foot = {}, {}
    cn = M.undistort_norm(np.array([[0, 0], [W - 1, 0], [W - 1, Hh - 1], [0, Hh - 1]],
                                   np.float64), K, dist)
    # 기울기가 크면 코너 광선이 거의 수평이 되어 평면과 아주 멀리서 만난다. 거르지 않으면
    # 풋프린트가 폭주해 격자가 29 x 49 km 로 잡힌다 (측량구역은 1.4 x 1.2 km 다).
    tilt = np.degrees(np.arccos(np.clip(-R[:, 2, 2], -1, 1)))
    agl = C[:, 2] - z
    r_expect = np.median(agl) * np.hypot(*cn.max(0))          # 나디르에서 코너까지 기대 거리
    for k, i in enumerate(idx):
        if not (0 < tilt[k] < 40) or agl[k] <= 0:             # DLS 실측 최대 ~28°
            continue
        d = np.hstack([cn, np.ones((4, 1))]) @ R[k]          # 카메라→월드 방향 (R^T d_c)
        t = (z - C[k][2]) / np.where(np.abs(d[:, 2]) < 1e-9, -1e-9, d[:, 2])
        g = C[k][None, :2] + t[:, None] * d[:, :2]
        if not np.all(np.isfinite(g)) or (t <= 0).any():
            continue
        if np.hypot(*(g - C[k][:2]).T).max() > 3 * r_expect:  # 나디르에서 너무 먼 코너
            continue
        corners[i], foot[i] = g, (g[:, 0].min(), g[:, 0].max(),
                                  g[:, 1].min(), g[:, 1].max())
    # 풋프린트 면적이 비정상인 프레임도 뺀다 (고도가 거의 일정하므로 다 비슷해야 한다)
    if corners:
        ar = {i: 0.5 * abs(np.dot(g[:, 0], np.roll(g[:, 1], -1))
                           - np.dot(g[:, 1], np.roll(g[:, 0], -1)))
              for i, g in corners.items()}
        med = np.median(list(ar.values()))
        for i in [i for i, v in ar.items() if not (0.5 <= v / med <= 2.0)]:
            corners.pop(i), foot.pop(i)
        print(f"[정사보정] 풋프린트 중앙 {med/1e4:.1f} ha")
    live = [i for i in idx if i in corners]
    print(f"[정사보정] 유효 프레임 {len(live)}/{len(idx)}  "
          f"(기울기 중앙 {np.median(tilt):.1f}° · 40° 초과 {(tilt>=40).sum()}장 제외)")

    allc = np.concatenate([corners[i] for i in live])
    x0, x1 = allc[:, 0].min(), allc[:, 0].max()
    y0, y1 = allc[:, 1].min(), allc[:, 1].max()
    Wg, Hg = int(math.ceil((x1 - x0) / cell)), int(math.ceil((y1 - y0) / cell))
    print(f"[정사보정] 격자 {Wg} x {Hg} @ {cell} m ({(x1-x0)/1000:.2f} x {(y1-y0)/1000:.2f} km)")

    kpos = {i: k for k, i in enumerate(idx)}
    have = [i for i in live
            if os.path.exists(os.path.join(dataset_dir, f"{frames[i]['name']}_x.npy"))
            or (preds_dir and os.path.exists(
                os.path.join(preds_dir, f"{frames[i]['name']}_{source}.npy")))]
    if not have:
        raise SystemExit(f"'{source}' 값 맵을 하나도 못 찾았다. --dataset / --preds 확인.")
    if len(have) < len(live):
        print(f"   값 맵 없는 프레임 {len(live)-len(have)}장 제외 → {len(have)}장")
    probe = next((v for v in (M.load_value(frames[i], source, dataset_dir, preds_dir)[0]
                              for i in have) if v is not None), None)
    nb = 1 if probe.ndim == 2 else probe.shape[2]

    gsd = np.median([np.hypot(*(corners[i][1] - corners[i][0])) / W for i in have])
    ksz = max(1, int(round(cell / max(gsd, 1e-6))))
    print(f"   원본 GSD ~{gsd*100:.1f} cm → 사전 평활 {ksz}px")
    r_lim = np.hypot(*cn.T).max() * 1.02

    out = np.full((Hg, Wg, nb), np.nan, np.float32)
    cnt = np.zeros((Hg, Wg), np.int16)
    spread = np.full((Hg, Wg), np.nan, np.float32)
    cache = {}

    def val(i):
        if i not in cache:
            v, offs = M.load_value(frames[i], source, dataset_dir, preds_dir)
            if v is not None and ksz > 1:
                mk = np.isfinite(v).astype(np.float32)
                s = cv2.blur(np.nan_to_num(v, nan=0.0), (ksz, ksz))
                w_ = cv2.blur(mk, (ksz, ksz))
                v = np.where(w_ > 0.35, s / np.maximum(w_, 1e-6), np.nan).astype(np.float32)
            cache[i] = (v, offs)
            if len(cache) > cache_n:
                cache.pop(next(iter(cache)))
        return cache[i]

    nt = 0
    for ty in range(0, Hg, tile):
        for tx in range(0, Wg, tile):
            th, tw = min(tile, Hg - ty), min(tile, Wg - tx)
            gx0, gx1 = x0 + tx * cell, x0 + (tx + tw) * cell
            gy1, gy0 = y1 - ty * cell, y1 - (ty + th) * cell
            hit = [i for i in have
                   if not (foot[i][1] < gx0 or foot[i][0] > gx1
                           or foot[i][3] < gy0 or foot[i][2] > gy1)]
            nt += 1
            if not hit:
                continue
            Xg, Yg = np.meshgrid(gx0 + (np.arange(tw) + .5) * cell,
                                 gy1 - (np.arange(th) + .5) * cell)
            P = np.stack([Xg.ravel(), Yg.ravel(), np.full(Xg.size, z)], -1)
            stack = []
            for i in hit:
                v, (oy, ox) = val(i)
                if v is None:
                    continue
                k = kpos[i]
                xc = (P - C[k]) @ R[k].T                       # world → camera
                zc = xc[:, 2]
                good = zc > 1e-6
                nrm = np.zeros((len(P), 2))
                nrm[good] = xc[good, :2] / zc[good, None]
                inside = good & (np.hypot(nrm[:, 0], nrm[:, 1]) <= r_lim)
                px = M.distort_to_px(nrm, K, dist)
                c_, r_ = px[:, 0] - ox, px[:, 1] - oy
                h_, w_ = v.shape[:2]
                okm = inside & (c_ >= 0) & (c_ <= w_ - 1) & (r_ >= 0) & (r_ <= h_ - 1)
                if okm.sum() < 16:
                    continue
                vi = v if v.ndim == 3 else v[..., None]
                samp = np.full((th * tw, nb), np.nan, np.float32)
                for b in range(nb):
                    s = cv2.remap(vi[..., b],
                                  np.where(okm, c_, -1).astype(np.float32).reshape(th, tw),
                                  np.where(okm, r_, -1).astype(np.float32).reshape(th, tw),
                                  cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                                  borderValue=np.nan)
                    samp[:, b] = s.ravel()
                stack.append(samp.reshape(th, tw, nb))
            if not stack:
                continue
            S_ = np.stack(stack)
            with np.errstate(all="ignore"):
                out[ty:ty + th, tx:tx + tw] = np.nanmedian(S_, axis=0)
                if len(stack) >= 4:
                    q = np.nanpercentile(S_[..., 0], (25, 75), axis=0)
                    spread[ty:ty + th, tx:tx + tw] = q[1] - q[0]
            cnt[ty:ty + th, tx:tx + tw] = np.isfinite(S_[..., 0]).sum(0)

    okc = cnt > 0
    print(f"[정사보정] 유효 셀 {okc.sum():,} ({100*okc.mean():.1f}%)  "
          f"중복도 중앙 {np.median(cnt[okc]) if okc.any() else 0:.0f}겹  최대 {cnt.max()}겹")
    sv = spread[np.isfinite(spread)]
    if sv.size:
        print(f"[품질] 프레임 간 사분위범위 p50 {np.percentile(sv,50):.4f}")
    return (out[..., 0] if nb == 1 else out), cnt, spread, (x0, y1, cell)


# ══════════════════════════════════════════════════════════════════════
#  ⑥ 출력 — UTM + 위경도
# ══════════════════════════════════════════════════════════════════════
def utm52n_inv(E, N):
    """UTM 52N → WGS84 (lat, lon). 벡터화 (Krüger 역급수)."""
    a, f = 6378137.0, 1 / 298.257223563
    n = f / (2 - f)
    k0, lon0 = 0.9996, math.radians(129.0)
    A = a / (1 + n) * (1 + n ** 2 / 4 + n ** 4 / 64)
    be = [n / 2 - 2 * n ** 2 / 3 + 37 * n ** 3 / 96,
          n ** 2 / 48 + n ** 3 / 15, 17 * n ** 3 / 480]
    de = [2 * n - 2 * n ** 2 / 3 - 2 * n ** 3,
          7 * n ** 2 / 3 - 8 * n ** 3 / 5, 56 * n ** 3 / 15]
    xi = N / (k0 * A)
    eta = (E - 500000) / (k0 * A)
    xip = xi - sum(be[j] * np.sin(2 * (j + 1) * xi) * np.cosh(2 * (j + 1) * eta)
                   for j in range(3))
    etap = eta - sum(be[j] * np.cos(2 * (j + 1) * xi) * np.sinh(2 * (j + 1) * eta)
                     for j in range(3))
    chi = np.arcsin(np.clip(np.sin(xip) / np.cosh(etap), -1, 1))
    lat = chi + sum(de[j] * np.sin(2 * (j + 1) * chi) for j in range(3))
    lon = lon0 + np.arctan2(np.sinh(etap), np.cos(xip))
    return np.degrees(lat), np.degrees(lon)


def write_wgs84(path, arr, x0, y_top, cell, cellsize_deg=None):
    """UTM 격자를 위경도 격자로 재표본해 EPSG:4326 GeoTIFF 로 저장한다.

    카카오/네이버 지도, QGIS 웹 배경지도, 그리고 외주 산출물(All.tif)이 전부 EPSG:4326 이라
    겹쳐 보려면 이쪽이 편하다.
    """
    import tifffile
    Hg, Wg = arr.shape[:2]
    # UTM 격자 네 모서리의 위경도 → 출력 범위
    Ec = np.array([x0, x0 + Wg * cell, x0, x0 + Wg * cell])
    Nc = np.array([y_top, y_top, y_top - Hg * cell, y_top - Hg * cell])
    la, lo = utm52n_inv(Ec, Nc)
    lat0, lat1, lon0_, lon1 = la.min(), la.max(), lo.min(), lo.max()
    if cellsize_deg is None:                       # UTM 셀과 같은 지상거리로
        cellsize_deg = cell / 111320.0
    Wo = int(math.ceil((lon1 - lon0_) / cellsize_deg))
    Ho = int(math.ceil((lat1 - lat0) / (cell / 110946.0)))
    dlat = (lat1 - lat0) / Ho
    lon = lon0_ + (np.arange(Wo) + .5) * cellsize_deg
    lat = lat1 - (np.arange(Ho) + .5) * dlat
    LO, LA = np.meshgrid(lon, lat)
    E, N = M.utm52n_np(LA, LO)
    gx = ((E - x0) / cell).astype(np.int32)
    gy = ((y_top - N) / cell).astype(np.int32)
    ok = (gx >= 0) & (gx < Wg) & (gy >= 0) & (gy < Hg)
    nb = 1 if arr.ndim == 2 else arr.shape[2]
    out = np.full((Ho, Wo, nb), np.nan, np.float32)
    src = arr if arr.ndim == 3 else arr[..., None]
    out[ok] = src[gy[ok], gx[ok]]
    out = out[..., 0] if nb == 1 else out

    keys = [1, 1, 0, 4, 1024, 0, 1, 2, 1025, 0, 1, 1, 2048, 0, 1, 4326, 2054, 0, 1, 9102]
    extra = [(33550, "d", 3, (float(cellsize_deg), float(dlat), 0.0), True),
             (33922, "d", 6, (0.0, 0.0, 0.0, float(lon0_), float(lat1), 0.0), True),
             (34735, "H", len(keys), tuple(keys), True)]
    kw = dict(photometric="minisblack") if out.ndim == 2 else dict(planarconfig="contig")
    tifffile.imwrite(path, np.ascontiguousarray(out, np.float32),
                     compression="zlib", extratags=extra, **kw)
    print(f"[저장] {path}  {out.shape}  (EPSG:4326, {cellsize_deg*3600:.3f}\" ≈ {cell} m)")




# ══════════════════════════════════════════════════════════════════════
def _stdout_utf8():
    """cp949 콘솔로 리다이렉트하면 진행 로그의 '—' 하나에 SfM 전체가 죽는다.

    `python sfm.py 20230904 > log 2>&1` 로 돌리면 stdout 이 파이프가 되어 인코딩이
    cp949 로 잡히고, 첫 진행 출력에서 UnicodeEncodeError 로 끝난다(실측 2026-08-13).
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def main():
    _stdout_utf8()
    ap = argparse.ArgumentParser(description="6dof SfM 정사보정 (mosaic.py 의 정확한 판)")
    ap.add_argument("dates", nargs="+")
    ap.add_argument("--raw", default=M.DEFAULT_RAW)
    ap.add_argument("--dataset", default="./dataset")
    ap.add_argument("--preds", default=None)
    ap.add_argument("--out", default="./sfm")
    ap.add_argument("--source", default="ndci",
                    choices=["ndci", "ndwi", "rgb", "heat", "prob", "mask"])
    ap.add_argument("--cell", type=float, default=1.0)
    ap.add_argument("--water-h", type=float, default=M.WATER_H,
                    help="수면 타원체고 가정 (m). 좌표 기준일 뿐이고 실제 평면은 재구성이 정한다")
    ap.add_argument("--water-z", type=float, default=None,
                    help="정사보정 평면 z (m, water-h 기준). 생략하면 재구성 점 p5 로 자동 추정")
    ap.add_argument("--nfeat", type=int, default=4000)
    ap.add_argument("--max-tracks", type=int, default=12000)
    ap.add_argument("--max-iter", type=int, default=200)
    ap.add_argument("--wgs84", action="store_true", help="EPSG:4326 GeoTIFF 도 저장")
    ap.add_argument("--stage", default="all", choices=["all", "track", "solve", "render"])
    ap.add_argument("--retrack", action="store_true")
    a = ap.parse_args()

    for date in a.dates:
        print(f"\n{'='*70}\n[{date}]  6dof SfM\n{'='*70}")
        od = os.path.join(a.out, date)
        os.makedirs(od, exist_ok=True)
        ds_dir = os.path.join(a.dataset, date)
        frames = M.list_flight_frames(a.raw, date)
        K, _ = M.camera_model(frames[0])
        f_px = K[0, 0]

        tp = os.path.join(od, "tracks.npz")
        if a.stage in ("all", "track") and (a.retrack or not os.path.exists(tp)):
            tr, rl = build_tracks(frames, nfeat=a.nfeat, max_tracks=a.max_tracks)
            save_tracks(tp, tr, rl)
        if a.stage == "track":
            continue
        tracks, rel = load_tracks(tp)
        print(f"[SfM] 트랙 캐시 {len(tracks)}개 · 상대자세 {len(rel)}쌍 로드")

        pp = os.path.join(od, "poses.npz")
        if a.stage in ("all", "solve") or not os.path.exists(pp):
            gps_all = np.array([[*M.utm52n(f["lat"], f["lon"]), f["alt"] - a.water_h]
                                for f in frames])
            # ★ 국소 좌표계. UTM 절대좌표(E≈372,000 N≈4,034,000)를 그대로 최적화에 넣으면
            #   회전(~1)과 9자리 차이가 나 신뢰영역이 곧바로 xtol 로 멈춘다 (mosaic.py 와 같은 함정).
            ctr = np.r_[gps_all[:, :2].mean(0), 0.0]
            gps_all = gps_all - ctr
            print(f"[SfM] 국소 원점 E{ctr[0]:.0f} N{ctr[1]:.0f} (최적화 조건수용)")
            R0, idx = init_rotations(len(frames), rel, gps_all)
            C0 = gps_all[idx]
            pos = {i: k for k, i in enumerate(idx)}

            X0, okt = triangulate(tracks, R0, C0, pos, f_px=f_px)
            keep = [t for t, o in enumerate(okt) if o]

            oc, op, ou = [], [], []
            for new_t, t in enumerate(keep):
                for im, uv in tracks[t]:
                    if im in pos:
                        oc.append(pos[im]); op.append(new_t); ou.append(uv)
            oc = np.array(oc); op = np.array(op); ou = np.array(ou)
            gps = C0.copy()
            R, C, X = bundle_sfm(R0, C0, X0[keep], oc, op, ou, gps, f_px,
                                 max_nfev=a.max_iter)
            np.savez(pp, R=R, C=C + ctr, idx=np.array(idx), X=X + ctr)   # UTM 절대로 복귀
        if a.stage == "solve":
            continue
        zf = np.load(pp)
        idx, R, C, X = list(zf["idx"]), zf["R"], zf["C"], zf["X"]
        print(f"[SfM] 포즈 {len(idx)}장 로드")

        # 정사보정 평면 = 실제 수면. 재구성이 알려준다 — 수면 아래에는 특징점이 있을 수 없으므로
        # 점 고도의 하위 백분위가 수면이다. (--water-h 가정이 틀려도 여기서 교정된다)
        if a.water_z is not None:
            wz = a.water_z
            print(f"[정사보정] 수면 평면 z={wz:+.1f} m (사용자 지정)")
        else:
            wz = float(np.percentile(X[:, 2], 5))
            print(f"[정사보정] 수면 평면 z={wz:+.1f} m — 재구성 점 고도 p5 로 추정 "
                  f"(p1 {np.percentile(X[:,2],1):+.1f} p50 {np.percentile(X[:,2],50):+.1f} "
                  f"p95 {np.percentile(X[:,2],95):+.1f})")
            print(f"            → 실제 수면 타원체고 ≈ {a.water_h + wz:.1f} m "
                  f"(가정 {a.water_h:.0f} m 대비 {wz:+.1f} m)")

        arr, cnt, spread, (x0, y_top, cell) = render_plane(
            frames, idx, R, C, a.source, ds_dir, a.preds, a.cell, z=wz)
        base = os.path.join(od, f"{a.source}_sfm")
        M.write_geotiff(base + ".tif", arr, x0, y_top, cell)
        M.write_geotiff(base + "_count.tif", cnt.astype(np.float32), x0, y_top, cell)
        if a.wgs84:
            write_wgs84(base + "_wgs84.tif", arr, x0, y_top, cell)
        vr = (0.0, 0.30) if a.source in ("ndci", "heat") else (None, None)
        M.quicklook(base + ".png", arr, cnt, spread, f"{a.source} (SfM)", *vr)


if __name__ == "__main__":
    main()
