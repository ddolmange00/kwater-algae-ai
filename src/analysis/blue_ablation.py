# -*- coding: utf-8 -*-
"""Blue 밴드를 빼면 unet-s42 판정이 얼마나 유지되나 — 재학습·라벨 없이 재는 실험.

배경: 서버 데이터(Parrot Sequoia)는 Green·Red·RedEdge·NIR 4밴드라 Blue 가 없다.
모델 가중치를 그대로 두고 Blue 자리를 무엇으로 채워야 판정이 덜 바뀌는지 잰다.

기준 = 같은 프레임에 진짜 5밴드를 넣은 판정. (사람 라벨이 아니다 — "Blue 가 없어서
생기는 차이"만 분리해서 보려는 것이다.)

채우기 방식
    full       진짜 Blue (기준)
    mean       학습 평균 (표준화 뒤 0)
    zero       반사율 0
    lin        Blue ≈ a + b·[G,R,RE,NIR]          ← 다른 촬영일 화소로 맞춘 회귀
    poly2      Blue ≈ 2차 다항(G,R,RE,NIR)         ← 〃
    lin_log    log Blue ≈ a + b·log[G,R,RE,NIR]    ← 〃

판정은 서비스와 같은 함수(`greenalgae.detect.infer.Model.prob / wet`)를 쓴다.

    python src/analysis/blue_ablation.py --data <dataset 루트> --eval 20220831 20220920 ...
                                         --fit 20220916 20221005 --out <결과 폴더>
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time

import numpy as np

TEAM = os.environ.get("ALGAE_TEAM_ROOT",
                      os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
                          os.path.abspath(__file__)))), ".worktrees", "team-final"))
sys.path.insert(0, TEAM)


def frames(day_dir):
    return sorted(glob.glob(os.path.join(day_dir, "IMG_*_x.npy")))


def load(fx):
    x = np.load(fx).astype(np.float32)
    v = np.load(fx.replace("_x.npy", "_valid.npy")).astype(bool)
    return x, v & np.isfinite(x).all(0)


def feats(x, kind):
    """x (5,N) → 설계행렬 (N,k). Blue(0)는 쓰지 않는다."""
    G, R, RE, N = x[1], x[2], x[3], x[4]
    one = np.ones_like(G)
    if kind == "lin":
        return np.stack([one, G, R, RE, N], 1)
    if kind == "lin_log":
        e = 1e-6
        return np.stack([one] + [np.log(np.maximum(b, e)) for b in (G, R, RE, N)], 1)
    if kind == "poly2":
        b = [G, R, RE, N]
        cols = [one] + b + [b[i] * b[j] for i in range(4) for j in range(i, 4)]
        return np.stack(cols, 1)
    raise ValueError(kind)


def fit(data, dates, per_frame=4000, seed=0):
    rng = np.random.default_rng(seed)
    xs = []
    for d in dates:
        for fx in frames(os.path.join(data, d)):
            x, v = load(fx)
            idx = np.flatnonzero(v.ravel())
            if idx.size == 0:
                continue
            pick = rng.choice(idx, min(per_frame, idx.size), replace=False)
            xs.append(x.reshape(5, -1)[:, pick])
    X = np.concatenate(xs, 1)
    coef = {}
    for k in ("lin", "poly2", "lin_log"):
        A = feats(X, k)
        y = np.log(np.maximum(X[0], 1e-6)) if k == "lin_log" else X[0]
        w, *_ = np.linalg.lstsq(A.astype(np.float64), y.astype(np.float64), rcond=None)
        coef[k] = w
    coef["_range"] = np.percentile(X[0], [0.1, 99.9])        # 예측 Blue 를 이 범위로 자른다
    return coef, X.shape[1]


def fill(x, how, coef, mean_b, stat=None):
    y = x.copy()
    if how == "full":
        return y
    if how == "mean":
        y[0] = mean_b
    elif how == "zero":
        y[0] = 0.0
    elif how in coef:
        flat = x.reshape(5, -1)
        b = feats(flat, how) @ coef[how]
        if how == "lin_log":
            with np.errstate(over="ignore"):
                b = np.exp(b)
        lo, hi = coef["_range"]
        if stat is not None:                   # 자르기 전 범위 이탈 비율 (화소 수 기준)
            stat["out"] = stat.get("out", 0) + int(((b < lo) | (b > hi) | ~np.isfinite(b)).sum())
            stat["all"] = stat.get("all", 0) + int(b.size)
        b = np.clip(np.nan_to_num(b, nan=lo, posinf=hi, neginf=lo), lo, hi)
        y[0] = b.reshape(x.shape[1:]).astype(np.float32)
    return y


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--eval", nargs="+", required=True)
    ap.add_argument("--fit", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ckpt", default=os.path.join(TEAM, "runs", "unet-s42", "best.pt"))
    ap.add_argument("--max-frames", type=int, default=0, help="촬영일당 프레임 상한(0=전부)")
    a = ap.parse_args()
    assert not set(a.eval) & set(a.fit), "회귀를 맞춘 날짜로 평가하면 안 된다"
    os.makedirs(a.out, exist_ok=True)

    from greenalgae.detect.infer import Model
    m = Model(ckpt=a.ckpt, cache=False)
    mean_b = float(m.mean[0, 0, 0])
    print("ckpt Blue 평균(반사율) = %.4f" % mean_b)
    t0 = time.time()
    coef, n_fit = fit(a.data, a.fit)
    print("회귀 적합 화소 %d개 (%s) · %.0fs" % (n_fit, ",".join(a.fit), time.time() - t0))

    hows = ["full", "mean", "zero", "lin", "poly2", "lin_log"]
    MIN_REF = 2000                              # 기준 녹조 화소가 이보다 적으면 녹조 지표는 null
    taus = (0.3, m.tau)
    rows = []
    for d in a.eval:
        fl = frames(os.path.join(a.data, d))
        if a.max_frames:
            fl = fl[:: max(1, len(fl) // a.max_frames)][: a.max_frames]
        acc = {h: {"blue_mae": [], "blue_true": []} for h in hows}
        clip = {h: {} for h in hows}
        cnt = {h: {} for h in hows}
        for i, fx in enumerate(fl):
            x, v = load(fx)
            if v.sum() < 1000:
                continue
            p0 = m.prob(x)
            w0 = m.wet(x)
            for h in hows:
                xf = fill(x, h, coef, mean_b, clip[h])
                p1 = m.prob(xf)
                w1 = m.wet(xf)
                c = cnt[h]
                vv = v & np.isfinite(p0) & np.isfinite(p1)
                for t in taus:
                    a0, a1 = (p0 >= t) & vv, (p1 >= t) & vv
                    for k, val in (("tp", (a0 & a1).sum()), ("fp", (~a0 & a1).sum()),
                                   ("fn", (a0 & ~a1).sum())):
                        c["%s@%.2f" % (k, t)] = c.get("%s@%.2f" % (k, t), 0) + int(val)
                ww0, ww1 = (w0 >= 0.5) & vv, (w1 >= 0.5) & vv
                c["w_tp"] = c.get("w_tp", 0) + int((ww0 & ww1).sum())
                c["w_un"] = c.get("w_un", 0) + int((ww0 | ww1).sum())
                c["dp_sum"] = c.get("dp_sum", 0.0) + float(np.abs(p1 - p0)[vv].sum())
                c["n"] = c.get("n", 0) + int(vv.sum())
                if h not in ("full", "mean", "zero"):
                    acc[h]["blue_mae"].append(float(np.median(np.abs(xf[0] - x[0])[v])))
                    acc[h]["blue_true"].append(float(np.median(x[0][v])))
            if (i + 1) % 20 == 0:
                print("  %s %d/%d" % (d, i + 1, len(fl)), flush=True)
        for h in hows:
            c = cnt[h]
            r = {"date": d, "fill": h, "frames": len(fl), "pixels": c.get("n", 0),
                 "mean_abs_dprob": c["dp_sum"] / max(c["n"], 1),
                 "water_iou": c["w_tp"] / max(c["w_un"], 1)}
            for t in taus:
                tp, fp, fn = (c["%s@%.2f" % (k, t)] for k in ("tp", "fp", "fn"))
                ok = (tp + fn) >= MIN_REF
                r["algae_px_ref@%.2f" % t] = tp + fn
                r["algae_px_fill@%.2f" % t] = tp + fp
                r["algae_iou@%.2f" % t] = tp / (tp + fp + fn) if ok else None
                r["algae_keep@%.2f" % t] = tp / (tp + fn) if ok else None   # 기준 녹조 중 유지
                r["algae_new@%.2f" % t] = fp / (tp + fn) if ok else None    # 기준 대비 새로 생긴 녹조
            if clip[h].get("all"):
                r["blue_clipped_frac"] = clip[h]["out"] / clip[h]["all"]
            if acc[h]["blue_mae"]:
                r["blue_rel_err_med"] = float(np.median(np.array(acc[h]["blue_mae"]) /
                                                        np.maximum(acc[h]["blue_true"], 1e-6)))
            rows.append(r)
            print(json.dumps(r, ensure_ascii=False))
        npx = {cnt[h].get("n", 0) for h in hows}
        assert len(npx) == 1, "채우기 방식마다 채점 화소 수가 다르다: %s" % npx
    with open(os.path.join(a.out, "blue_ablation.json"), "w", encoding="utf-8") as f:
        json.dump({"ckpt": a.ckpt, "fit_dates": a.fit, "n_fit_px": n_fit,
                   "mean_b": mean_b, "coef": {k: np.asarray(v).tolist() for k, v in coef.items()}, "rows": rows}, f,
                  ensure_ascii=False, indent=1)
    print("저장:", os.path.join(a.out, "blue_ablation.json"))


if __name__ == "__main__":
    main()
