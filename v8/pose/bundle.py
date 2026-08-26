# -*- coding: utf-8 -*-
"""번들조정 — torch 로 Levenberg–Marquardt + Schur 보완 (GPU 가 있으면 GPU · 없으면 CPU).

`sfm.py:bundle_sfm` 이 이 모듈을 부른다. 잔차는 그쪽 정의와 **같다**:

    재투영   ((R_c (X_k − C_c))_{xy}/z − uv) · f_px/σ_pix     관측당 2개
    GPS      (C_c − gps_c) / σ_gps                              카메라당 3개

## 왜 바꿨나 — scipy 판은 GPU 가 없어서가 아니라 방법이 느렸다

20230831 (카메라 259 · 3D점 11,475 · 관측 81,216) 실측: `scipy.least_squares(trf)` 가
251 s 걸리고도 200회 상한에 걸려 **수렴하지 못한 채** 멈췄다(1차 최적성 1.4e3). 야코비안을
수치미분(희소 그룹핑)으로 구해 반복마다 잔차를 수십 번 평가했고, 솔버는 일반 희소 LSMR 이었다.
번들조정은 구조가 정해져 있어 그럴 필요가 없다:

  ① 야코비안은 해석적으로 — `torch.func.vmap(jacrev)` 로 관측마다 카메라 2×6 · 점 2×3 블록.
  ② 정규방정식을 Schur 보완으로 — 점 블록(3×3 × 11,475)은 배치로 뒤집고, 카메라 블록
     (6·259 = 1,554 정방)만 밀집으로 푼다. 같은 점을 보는 관측 쌍마다 6×6 블록을 흩뿌리는
     희소 방식이라 큰 밀집 행렬을 만들지 않는다 (쌍 ≈ 관측 × 트랙 길이 ≈ 100만).
  ③ Huber 는 IRLS 가중치로, 감쇠는 Marquardt(λ·diag) — scipy 의 `x_scale="jac"` 와 같은 역할.
  ④ scipy 판과 같은 2단계: 선형 최소제곱으로 골짜기에 들어간 뒤 Huber(f_scale 3)로 잘못
     병합된 트랙을 걷어낸다 (sfm.py 의 주석 참고 — Huber 를 처음부터 걸면 기울기가 죽는다).

수치 정밀도는 float64 다 — 잔차 배율이 f/σ ≈ 1,600 이라 float32 로는 정규방정식이 깨진다.
RTX 3060 Ti 급의 float64 는 느리지만(1/64) 문제가 작아 반복당 0.1 s 안쪽이다.

torch 가 없으면 `sfm.py` 가 옛 scipy 경로로 돌아간다 — 결과 규약(rv, C, X)이 같다.
"""
from __future__ import annotations

import time

import numpy as np


def device_name():
    """'cuda' · 'cpu' · None(torch 없음). `ALGAE_DEVICE=cpu` 로 강제할 수 있다 (실측·비교용)."""
    import os
    try:
        import torch
        forced = os.environ.get("ALGAE_DEVICE")
        if forced:
            return forced
        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return None


def _rod(rv):
    """(n,3) 로드리게스 → (n,3,3). 0 근방에서도 미분 가능하게 θ 를 sqrt(‖r‖²+ε) 로 잡는다."""
    import torch
    th = torch.sqrt((rv * rv).sum(1, keepdim=True) + 1e-30)          # (n,1)
    k = rv / th
    kx, ky, kz = k[:, 0], k[:, 1], k[:, 2]
    z = torch.zeros_like(kx)
    K = torch.stack([torch.stack([z, -kz, ky], 1),
                     torch.stack([kz, z, -kx], 1),
                     torch.stack([-ky, kx, z], 1)], 1)                # (n,3,3)
    s = torch.sin(th)[..., None]
    c = torch.cos(th)[..., None]
    I = torch.eye(3, dtype=rv.dtype, device=rv.device)[None]
    return I + s * K + (1 - c) * (K @ K)


def solve(rv, C, X, obs_cam, obs_pt, obs_uv, gps, f_px, sigma_pix, sg,
          phases=(("linear", 1.0, 200), ("huber", 3.0, 200)), device=None,
          report=None, log=print):
    """(rv, C, X) → 최적화된 (rv, C, X). 전부 numpy float64.

    phases   [(loss, f_scale, max_iter), …]  — 'linear' 또는 'huber'
    report   각 단계 끝에 (rv, C, X, tag) 로 부르는 콜백 (sfm.py 의 report)
    """
    import torch
    from torch.func import jacrev, vmap

    dev = device or device_name() or "cpu"
    dt = torch.float64
    T = lambda a: torch.as_tensor(np.asarray(a), dtype=dt, device=dev)
    rv, C, X = T(rv).clone(), T(C).clone(), T(X).clone()
    cam = torch.as_tensor(np.asarray(obs_cam), dtype=torch.long, device=dev)
    pt = torch.as_tensor(np.asarray(obs_pt), dtype=torch.long, device=dev)
    uv = T(obs_uv)
    gps = T(gps)
    ncam, npt, nobs = len(C), len(X), len(cam)
    scale = float(f_px) / float(sigma_pix)
    sg = T(sg)                                   # (3,)
    inv_sg2 = 1.0 / (sg * sg)

    # ── 잔차 (관측 하나) 와 그 야코비안 ─────────────────────────────
    def f_one(rv_c, C_c, X_k, uv_n):
        R = _rod(rv_c[None])[0]
        xc = R @ (X_k - C_c)
        z = xc[2]
        z = torch.where(z.abs() < 1e-6, torch.full_like(z, 1e-6), z)
        return (xc[:2] / z - uv_n) * scale

    f_batch = vmap(f_one)
    jac_batch = vmap(jacrev(f_one, argnums=(0, 1, 2)))

    def residuals(rv, C, X):
        return f_batch(rv[cam], C[cam], X[pt], uv)               # (N,2)

    def cost_of(r, rg, fs, loss):
        if loss == "huber":
            a = r.abs()
            rho = torch.where(a <= fs, r * r, fs * (2 * a - fs))
        else:
            rho = r * r
        return 0.5 * (rho.sum() + (rg * rg).sum())

    # ── 같은 점을 보는 관측 쌍 (Schur 보완의 카메라-카메라 블록) ───────
    order = torch.argsort(pt)
    pt_s = pt[order]
    counts = torch.bincount(pt_s, minlength=npt)                  # 점마다 관측 수
    starts = torch.cumsum(counts, 0) - counts
    rep = counts[pt_s]                                            # 정렬 순서의 관측마다 m_k
    A = torch.repeat_interleave(torch.arange(nobs, device=dev), rep)
    exc = torch.cumsum(rep, 0) - rep
    off = torch.arange(int(rep.sum()), device=dev) - torch.repeat_interleave(exc, rep)
    B = torch.repeat_interleave(starts[pt_s], rep) + off
    pa, pb = order[A], order[B]                                   # 원래 관측 번호의 쌍
    n_blind = int((torch.bincount(cam, minlength=ncam) == 0).sum())
    log(f"[번들/torch] {dev} · 카메라 {ncam} · 점 {npt} · 관측 {nobs} · 관측쌍 {len(pa):,}"
        + (f" · 관측 없는 카메라 {n_blind}" if n_blind else ""))

    eye6 = torch.eye(6, dtype=dt, device=dev)
    eye3 = torch.eye(3, dtype=dt, device=dev)
    cc_idx = (cam[pa] * ncam + cam[pb])                           # S 블록 (c_a, c_b) 평면 인덱스

    t_all = time.time()
    for loss, fs, max_iter in phases:
        lam, it, nfev = 1e-3, 0, 0
        r = residuals(rv, C, X)
        rg = (C - gps) / sg
        cost = cost_of(r, rg, fs, loss)
        t0 = time.time()
        while it < max_iter:
            it += 1
            Jc_r, Jc_C, Jp = jac_batch(rv[cam], C[cam], X[pt], uv)   # (N,2,3) ×3
            Jc = torch.cat([Jc_r, Jc_C], 2)                           # (N,2,6)
            if loss == "huber":
                a = r.abs()
                w = torch.where(a <= fs, torch.ones_like(a), fs / a)  # IRLS 가중치 (성분마다)
            else:
                w = torch.ones_like(r)
            Jcw, Jpw = Jc * w[..., None], Jp * w[..., None]
            Hcc_n = torch.einsum("nia,nib->nab", Jcw, Jc)             # (N,6,6)
            Hpp_n = torch.einsum("nia,nib->nab", Jpw, Jp)             # (N,3,3)
            Hcp = torch.einsum("nia,nib->nab", Jcw, Jp)               # (N,6,3)
            gc_n = torch.einsum("nia,ni->na", Jcw, r)                 # (N,6)
            gp_n = torch.einsum("nia,ni->na", Jpw, r)                 # (N,3)
            Hcc = torch.zeros(ncam, 6, 6, dtype=dt, device=dev).index_add_(0, cam, Hcc_n)
            Hpp = torch.zeros(npt, 3, 3, dtype=dt, device=dev).index_add_(0, pt, Hpp_n)
            gc = torch.zeros(ncam, 6, dtype=dt, device=dev).index_add_(0, cam, gc_n)
            gp = torch.zeros(npt, 3, dtype=dt, device=dev).index_add_(0, pt, gp_n)
            # GPS 항 — 카메라 중심 3열에 대각으로
            Hcc[:, 3:, 3:] += torch.diag(inv_sg2)[None]
            gc[:, 3:] += rg / sg

            # 절대 정규화 — 관측이 없는 카메라(트랙이 다 탈락한 프레임)는 회전 블록이 0 이라
            # λ·diag 만으로는 특이하다 (실측: cholesky "leading minor of order 1"). 대각 평균의
            # 1e-9 를 더해 그런 파라미터는 제자리에 머물게 한다 — scipy 의 LSMR 이 암묵적으로 하던 일.
            dcc = torch.diagonal(Hcc, dim1=1, dim2=2)
            dpp = torch.diagonal(Hpp, dim1=1, dim2=2)
            eps_c = 1e-9 * float(dcc.mean()) + 1e-12
            eps_p = 1e-9 * float(dpp.mean()) + 1e-12
            accepted = False
            for _try in range(8):
                # Marquardt 감쇠
                Hcc_d = Hcc + (lam * dcc + eps_c)[..., None] * eye6[None]
                Hpp_d = Hpp + (lam * dpp + eps_p)[..., None] * eye3[None]
                Hpp_i = torch.linalg.inv(Hpp_d)
                # Schur:  S = Hcc − Σ_pairs Hcp_a Hpp⁻¹ Hcp_bᵀ
                blk = Hcp[pa] @ Hpp_i[pt[pa]] @ Hcp[pb].transpose(1, 2)        # (P,6,6)
                S = torch.zeros(ncam * ncam, 6, 6, dtype=dt, device=dev).index_add_(0, cc_idx, -blk)
                S = S.view(ncam, ncam, 6, 6)
                S[torch.arange(ncam), torch.arange(ncam)] += Hcc_d
                S = S.permute(0, 2, 1, 3).reshape(ncam * 6, ncam * 6)
                # 우변:  −gc + Σ_n Hcp_n (Hpp⁻¹ gp)_k
                y = (Hpp_i @ gp[..., None])[..., 0]                                # (npt,3)
                rhs = -gc + torch.zeros_like(gc).index_add_(0, cam, (Hcp @ y[pt][..., None])[..., 0])
                try:
                    L = torch.linalg.cholesky(S)
                    dc = torch.cholesky_solve(rhs.reshape(-1, 1), L).view(ncam, 6)
                except Exception:
                    dc = torch.linalg.solve(S, rhs.reshape(-1)).view(ncam, 6)
                # δp = −Hpp⁻¹ (gp + Hpc δc)
                hpc_dc = torch.zeros_like(gp).index_add_(0, pt, (Hcp.transpose(1, 2) @ dc[cam][..., None])[..., 0])
                dp = -(Hpp_i @ (gp + hpc_dc)[..., None])[..., 0]

                rv2, C2, X2 = rv + dc[:, :3], C + dc[:, 3:], X + dp
                r2 = residuals(rv2, C2, X2)
                rg2 = (C2 - gps) / sg
                cost2 = cost_of(r2, rg2, fs, loss)
                nfev += 1
                if torch.isfinite(cost2) and cost2 < cost:
                    rel = float((cost - cost2) / cost)
                    rv, C, X, r, rg = rv2, C2, X2, r2, rg2
                    cost = cost2
                    lam = max(lam / 3.0, 1e-12)
                    accepted = True
                    break
                lam *= 4.0
            if it % 10 == 0 or not accepted:
                log(f"   {loss} {it:3d}회  cost {float(cost):.4e}  λ {lam:.1e}  ({time.time()-t0:.0f}s)")
            if not accepted:
                log(f"   {loss} — 더 줄지 않는다 ({it}회)")
                break
            if rel < 1e-9:
                log(f"   {loss} — 수렴 ({it}회 · 상대감소 {rel:.1e})")
                break
        log(f"[번들/torch] {loss} 단계 {it}회 · 잔차 평가 {nfev}회 · {time.time()-t0:.0f}s")
        if report:
            report(rv.cpu().numpy(), C.cpu().numpy(), X.cpu().numpy(), f"{loss}")
    log(f"[번들/torch] 완료 {time.time()-t_all:.0f}s")
    return rv.cpu().numpy(), C.cpu().numpy(), X.cpu().numpy()
