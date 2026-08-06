# -*- coding: utf-8 -*-
"""raw 낱장 예측 → 겹침 기반 2D 모자이크(전체 맵). All.tif 미사용.

전제: v1/scripts/infer.py 로 preds/<model>/IMG_XXXX_pred.npy (녹조지수, 육지=NaN) 생성됨.
흐름: GPS 위치·이웃 → (배치된 이웃과 ORB 매칭으로 정합) → 페더 블렌딩 → 모자이크.

사용:
  python v1/scripts/infer.py --ckpt runs/unet64/best.pt --data ./dataset/20230814 --out preds/unet64
  python v1/scripts/mosaic_scene.py --date 20230814 --preds preds/unet64 --model unet64
  python v1/scripts/mosaic_scene.py --date 20230814 --preds preds/unet64 --model unet64 --no-refine   # GPS만
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.mosaic import (collect_frames, local_xy, neighbor_graph,
                               frame_gray, feather_weight, relative_transform, compose)

ROOT = r"D:\수자원공사_프로젝트"
BOUNDS = (36.42, 36.45, 127.57, 127.60)     # 회남(낙동강 이상프레임 제외)
GSD = 0.26                                   # m/px (All.tif와 동일 스케일)
VMIN, VMAX = -0.2, 0.3


def green_dir(date):
    for yr in ("2023", "2022"):
        p = os.path.join(ROOT, f"(대청회남) {yr}년 다중분광영상", date, "Green")
        if os.path.isdir(p):
            return p, os.path.dirname(p)
    raise FileNotFoundError(date)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="20230814")
    ap.add_argument("--preds", default="preds/unet64")
    ap.add_argument("--model", default="unet64")
    ap.add_argument("--data", default=None, help="npz 폴더(기본 dataset/<date>)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-refine", action="store_true", help="ORB 정합 없이 GPS 배치만")
    ap.add_argument("--gsd", type=float, default=GSD)
    a = ap.parse_args()

    gdir, base = green_dir(a.date)
    data = a.data or os.path.join(ROOT, "dataset", a.date)
    out = a.out or os.path.join(ROOT, "maps", f"{a.date}_{a.model}_mosaic")
    os.makedirs(out, exist_ok=True)
    t0 = time.time()

    frames = collect_frames(gdir, BOUNDS)
    frames = [f for f in frames if os.path.exists(os.path.join(a.preds, f"IMG_{f[0]}_pred.npy"))
              and os.path.exists(os.path.join(data, f"IMG_{f[0]}.npz"))]
    N = len(frames)
    centers, (lat0, lon0) = local_xy(frames, a.gsd)
    print(f"[mosaic] 프레임 {N}장 · GSD {a.gsd}m/px · refine={not a.no_refine}")

    # 프레임 크기(첫 예측)
    p0 = np.load(os.path.join(a.preds, f"IMG_{frames[0][0]}_pred.npy"))
    h, w = p0.shape
    # 캔버스 크기
    cx, cy = centers[:, 0], centers[:, 1]
    W = int(cx.max() - cx.min() + w * 1.5); H = int(cy.max() - cy.min() + h * 1.5)
    off = np.array([w * 0.75 - cx.min(), h * 0.75 - cy.min()])
    print(f"[mosaic] 캔버스 {W}x{H}px (~{W*a.gsd:.0f}x{H*a.gsd:.0f}m)")

    radius = 0.85 * min(h, w)
    nb = neighbor_graph(centers, radius)

    # 배치 순서: 중심(centroid)에 가까운 순
    cen = centers.mean(0)
    order = np.argsort(np.hypot(centers[:, 0] - cen[0], centers[:, 1] - cen[1]))

    fw = feather_weight(h, w)
    acc_i = np.zeros((H, W), np.float32)     # Σ idx·weight
    acc_w = np.zeros((H, W), np.float32)     # Σ weight
    T = [None] * N                            # 전역 2x3 (frame→canvas)
    grays = {}                                # 캐시

    def gray(i):
        if i not in grays:
            grays[i] = frame_gray(os.path.join(data, f"IMG_{frames[i][0]}.npz"))
        return grays[i]

    def trans(i):                             # GPS 기반 평행이동(회전 없음)
        tx = centers[i, 0] + off[0] - w / 2
        ty = centers[i, 1] + off[1] - h / 2
        return np.array([[1, 0, tx], [0, 1, ty]], np.float32)

    import cv2
    placed = []
    n_ref = n_gps = 0
    for k, i in enumerate(order):
        placed_nb = [j for j in nb[i] if T[j] is not None]
        Ti = None
        if not a.no_refine and placed_nb:
            cands = []
            for j in sorted(placed_nb, key=lambda j: -len(nb[j]))[:4]:
                M, inl = relative_transform(gray(j), gray(i))     # j좌표 ← i프레임
                if M is not None and inl >= 15:
                    cands.append((compose(T[j], M), inl))
            if cands:
                Ti = cands[int(np.argmax([c[1] for c in cands]))][0]
                n_ref += 1
        if Ti is None:                        # 첫 프레임/매칭 실패 → GPS 배치
            # 이미 배치된 이웃의 회전 성분을 물려받아 일관성 유지
            if placed_nb:
                Tj = T[max(placed_nb, key=lambda j: len(nb[j]))]
                R = Tj[:, :2]
                Ti = np.hstack([R, trans(i)[:, 2:3]])   # 이웃 회전 + GPS 평행이동
            else:
                Ti = trans(i)
            n_gps += 1
        T[i] = Ti.astype(np.float32); placed.append(i)

        # 블렌딩: 물(pred 유한) 영역만
        idx = p0 if i == 0 else np.load(os.path.join(a.preds, f"IMG_{frames[i][0]}_pred.npy"))
        idx = idx.astype(np.float32)
        wmask = np.isfinite(idx).astype(np.float32)
        wgt = fw * wmask
        contrib = np.nan_to_num(idx) * wgt
        acc_i += cv2.warpAffine(contrib, T[i], (W, H))
        acc_w += cv2.warpAffine(wgt, T[i], (W, H))
        if (k + 1) % 25 == 0 or k + 1 == N:
            print(f"    {k+1}/{N} placed  (refine {n_ref} / gps {n_gps})  {time.time()-t0:.0f}s", flush=True)

    mosaic = np.where(acc_w > 1e-3, acc_i / np.maximum(acc_w, 1e-6), np.nan).astype(np.float32)
    np.save(os.path.join(out, "mosaic_index.npy"), mosaic)
    cover = acc_w > 1e-3
    print(f"[mosaic] 완료 refine={n_ref} gps={n_gps} · 커버 {100*cover.mean():.1f}% · {time.time()-t0:.0f}s")

    save_png(mosaic, out, a.date, a.model, n_ref, n_gps)
    print("[mosaic] →", out)


def save_png(mosaic, out, date, model, n_ref, n_gps):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    fp = r"C:\Windows\Fonts\malgun.ttf"
    if os.path.exists(fp):
        fm.fontManager.addfont(fp); plt.rcParams["font.family"] = fm.FontProperties(fname=fp).get_name()
    plt.rcParams["axes.unicode_minus"] = False
    wv = mosaic[np.isfinite(mosaic)]
    fig, ax = plt.subplots(figsize=(12, 12), dpi=130)
    im = ax.imshow(np.ma.masked_invalid(mosaic), cmap="turbo", vmin=VMIN, vmax=VMAX)
    ax.set_title(f"대청호 회남 녹조지수 모자이크(raw 스티칭) · {date} · {model}", fontsize=15, fontweight="bold", pad=12)
    ax.axis("off")
    cb = fig.colorbar(im, ax=ax, fraction=0.038, pad=0.02); cb.set_label("녹조지수 (NDCI)", fontsize=11)
    if len(wv):
        ax.text(0.5, -0.03, f"특징점정합 {n_ref} · GPS배치 {n_gps} · 중앙 {np.median(wv):.3f} · P90 {np.percentile(wv,90):.3f}",
                transform=ax.transAxes, ha="center", fontsize=10, color="#444")
    fig.savefig(os.path.join(out, f"mosaic_{date}_{model}.png"), bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
