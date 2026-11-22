# -*- coding: utf-8 -*-
"""물만 찍힌 프레임에 자세를 붙인다 — 서비스 SfM 이 못 푼 프레임용.

왜 필요한가
    서비스 SfM 은 특징점으로 자세를 푼다. 물만 찍힌 사진에는 특징점이 없어 못 푼다
    (10/7 10시 431장 중 156장, 10/15 11시 480장 중 86장만 풀림). 그래서 지도가 강변 띠만 나온다.

방법 (프레임마다)
    위치 C  = Sequoia GPS(UTM) + (풀린 프레임에서 잰 SfM−GPS 평균 차이)
    방향 R  = B(진행방위) · T(진행방위)
        T = GPS 궤적 진행방향 기준의 '이상적 나디르' 회전.
        B = 장착각 + 바람 때문에 기체가 틀어진 몫(크랩). 진행방위 칸(45° 8칸)마다 풀린 프레임의 평균으로 잡는다.
            Sequoia 는 기체에 고정이라 카메라 방위 = 기체 방위 ≠ 궤적 방위. 바람이면 차이가 생기고 왕복선에서 부호가 바뀐다
            → 방위 칸별로 따로 잡는다. 풀린 프레임이 없는 칸은 전체 평균으로 두고 표시한다.
    선회 중(진행방위 변화 > 2°/s) 프레임과, 풀린 프레임이 10장 미만인 방위 칸의 프레임은 붙이지 않는다.

검증
    풀린 프레임을 비행선(연속 구간) 단위로 하나씩 빼고, 나머지로 B 를 잡아 그 선을 예측한다.
    오차 = 영상 중심·네 모서리 광선이 수면 평면에 닿는 점의 거리(m).

출력
    <out_sfm>/<날짜>/poses.npz — 원래 키(idx,R,C,X) + pred_idx(예측으로 붙인 프레임 번호).
    원래 풀린 프레임은 그대로 둔다.

    python src/sequoia/augment_poses.py <변환 루트> <날짜> <원래 sfm 루트> <새 sfm 루트> --water-h 30 --min-alt 100
"""
import argparse
import contextlib
import io
import json
import os
import sys

import numpy as np
from scipy.spatial.transform import Rotation as Rot

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TEAM = os.environ.get("ALGAE_TEAM_ROOT", os.path.join(ROOT, ".worktrees", "team-final"))
sys.path.insert(0, TEAM)
sys.path.insert(0, os.path.join(TEAM, "greenalgae", "pose"))

NBIN = 8
TURN_MAX = 2.0          # °/s
MIN_BIN = 10            # 방위 칸에 풀린 프레임이 이만큼 있어야 그 방향 프레임을 붙인다


def track_frame(a):
    """세계(E,N,U) → 이상적 나디르 카메라(OpenCV: x 오른쪽, y 아래, z 앞=지면). 이미지 위 = 진행방향."""
    fwd = np.array([np.sin(a), np.cos(a), 0.0])
    right = np.array([np.cos(a), -np.sin(a), 0.0])
    return np.stack([right, -fwd, [0, 0, -1.0]])


def hbin(a):
    return (np.floor(((np.degrees(a) % 360) + 360 / NBIN / 2) / (360 / NBIN)) % NBIN).astype(int)


def fit_B(Rs, Ts, bins):
    """방위 칸별 평균 B (R = B T → B = R Tᵀ)."""
    Bs = np.einsum("nij,nkj->nik", Rs, Ts)
    glob = Rot.from_matrix(Bs).mean().as_matrix()
    out = {}
    for b in range(NBIN):
        m = bins == b
        out[b] = (Rot.from_matrix(Bs[m]).mean().as_matrix(), int(m.sum())) if m.sum() >= 3 else (glob, 0)
    return out, glob


def ground_pts(R, C, K, W, H, z):
    """영상 중심·네 모서리 광선이 z 평면에 닿는 점 (5,2)."""
    uv = np.array([[W / 2, H / 2], [0, 0], [W, 0], [0, H], [W, H]], float)
    rays = (np.linalg.inv(K) @ np.c_[uv, np.ones(5)].T).T          # 카메라 좌표
    d = (R.T @ rays.T).T                                           # 세계
    s = (z - C[2]) / d[:, 2]
    return C[None, :2] + s[:, None] * d[:, :2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("conv")
    ap.add_argument("date")
    ap.add_argument("sfm_in")
    ap.add_argument("sfm_out")
    ap.add_argument("--water-h", type=float, required=True)
    ap.add_argument("--min-alt", type=float, required=True)
    ap.add_argument("--report")
    a = ap.parse_args()
    import mosaic as M
    from greenalgae import capture
    M.MIN_FLIGHT_ALT = a.min_alt
    capture.MIN_FLIGHT_ALT = a.min_alt
    with contextlib.redirect_stdout(io.StringIO()):
        fr = M.list_flight_frames(a.conv, a.date)
        meta = capture.list_flight_frames(a.conv, a.date)
    assert [f["name"] for f in fr] == [m["name"] for m in meta], "프레임 목록 순서가 다르다"
    K, _ = capture.camera_model(meta[0])
    W, H = meta[0]["W"], meta[0]["H"]

    z = np.load(os.path.join(a.sfm_in, a.date, "poses.npz"))
    idx, Rs, Cs, X = np.asarray(z["idx"]), z["R"], z["C"], z["X"]
    wz = float(np.percentile(X[:, 2], 5))
    t = np.array([f["t"] for f in fr], float)
    G = np.array([M.utm52n(f["lat"], f["lon"]) for f in fr])
    Z = np.array([f["alt"] for f in fr]) - a.water_h
    # 진행방위: GPS 를 시간으로 미분 (이웃 2장 창)
    dG = np.gradient(G, t, axis=0)
    trk = np.arctan2(dG[:, 0], dG[:, 1])
    turn = np.degrees(np.abs(np.gradient(np.unwrap(trk), t)))
    T = np.stack([track_frame(x) for x in trk])
    bins = hbin(trk)

    # 위치 오프셋 (SfM − GPS)
    off = np.r_[np.median(Cs[:, :2] - G[idx], 0), np.median(Cs[:, 2] - Z[idx])]
    res = dict(date=a.date, frames=len(fr), solved=int(len(idx)), water_plane_z=wz,
               gps_to_sfm_offset_m=off.round(2).tolist(),
               gps_resid_horiz_m=dict(median=float(np.median(np.linalg.norm(Cs[:, :2] - G[idx] - off[:2], axis=1))),
                                      p90=float(np.percentile(np.linalg.norm(Cs[:, :2] - G[idx] - off[:2], axis=1), 90))))

    # 비행선 = 풀린 프레임 중 시간 간격 > 6 s 또는 방위 칸이 바뀌면 끊는다
    order = np.argsort(t[idx])
    lines = np.zeros(len(idx), int)
    for k in range(1, len(order)):
        i0, i1 = idx[order[k - 1]], idx[order[k]]
        lines[order[k]] = lines[order[k - 1]] + int(t[i1] - t[i0] > 6 or bins[i1] != bins[i0])
    straight = turn[idx] < TURN_MAX
    # 검증: 선 하나씩 빼기 (직선 구간 프레임만 평가)
    errs_c, errs_all, used_glob = [], [], 0
    for L in np.unique(lines):
        te = (lines == L) & straight
        tr = (lines != L) & straight
        if te.sum() == 0 or tr.sum() < 10:
            continue
        Bd, glob = fit_B(Rs[tr], T[idx[tr]], bins[idx[tr]])
        for k in np.where(te)[0]:
            i = idx[k]
            B, n = Bd[bins[i]]
            used_glob += n == 0
            Rp = B @ T[i]
            Cp = np.r_[G[i] + off[:2], Z[i] + off[2]]
            g_true = ground_pts(Rs[k], Cs[k], K, W, H, wz)
            g_pred = ground_pts(Rp, Cp, K, W, H, wz)
            e = np.linalg.norm(g_true - g_pred, axis=1)
            errs_c.append(e[0])
            errs_all.append(e.max())
    errs_c, errs_all = np.array(errs_c), np.array(errs_all)
    res["validation_leave_line_out"] = dict(
        lines=int(len(np.unique(lines))), frames=int(len(errs_c)), used_global_bin=int(used_glob),
        center_err_m=dict(median=float(np.median(errs_c)), p90=float(np.percentile(errs_c, 90))),
        worst_corner_err_m=dict(median=float(np.median(errs_all)), p90=float(np.percentile(errs_all, 90))))

    # 전체로 다시 잡아 못 푼 프레임에 붙인다
    Bd, glob = fit_B(Rs[straight], T[idx[straight]], bins[idx[straight]])
    res["bins"] = {int(b): dict(n_solved=n, deg=np.round(Rot.from_matrix(B).as_euler("xyz", degrees=True), 2).tolist())
                   for b, (B, n) in Bd.items()}
    solved = set(idx.tolist())
    # 풀린 프레임이 MIN_BIN 장 이상인 방위 칸만 붙인다 (그 방향의 장착각·크랩을 실제로 잰 칸)
    add = [i for i in range(len(fr)) if i not in solved and turn[i] < TURN_MAX and Bd[bins[i]][1] >= MIN_BIN]
    res["added"] = len(add)
    res["skipped_turning"] = int(sum(1 for i in range(len(fr)) if i not in solved and turn[i] >= TURN_MAX))
    res["skipped_weak_bin"] = int(sum(1 for i in range(len(fr)) if i not in solved and turn[i] < TURN_MAX
                                      and Bd[bins[i]][1] < MIN_BIN))
    Radd = np.stack([Bd[bins[i]][0] @ T[i] for i in add]) if add else np.zeros((0, 3, 3))
    Cadd = np.stack([np.r_[G[i] + off[:2], Z[i] + off[2]] for i in add]) if add else np.zeros((0, 3))
    od = os.path.join(a.sfm_out, a.date)
    os.makedirs(od, exist_ok=True)
    np.savez(os.path.join(od, "poses.npz"), idx=np.r_[idx, np.array(add, int)], R=np.concatenate([Rs, Radd]),
             C=np.concatenate([Cs, Cadd]), X=X, pred_idx=np.array(add, int))
    rep = a.report or os.path.join(od, "augment_report.json")
    json.dump(res, open(rep, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
