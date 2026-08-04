# -*- coding: utf-8 -*-
"""추론 + 최종 평가 (docs/DESIGN.md §6·§11).  ※ 수식은 모델 밖에서만 등장한다.

    # 추론만
    python v1/scripts/infer.py --ckpt runs/v1/best.pt --data ./dataset/20221021 --out preds/v1 --tta

    # 테스트 날짜 최종 평가 (label.npy 필요) — ★ 마지막에 딱 한 번만
    python v1/scripts/infer.py --ckpt runs/v1/best.pt --data ./dataset/20221021 --out preds/v1 --tta --eval

흐름 (§6):  5밴드 → 모델(이진 0/1) → binary × NDCI → 지수맵
    NDCI 는 **원본 반사율에서** 계산한다: (RedEdge − Red)/(RedEdge + Red)  (NDWI 안 씀)
    값은 NDCI에서, 모델은 게이팅(on/off)만.

출력
    IMG_XXXX_heat.npy   float32  where(녹조 & valid, NDCI, NaN)
    IMG_XXXX_prob.npy   float32  녹조 확률 (선택)
    IMG_XXXX_mask.npy   uint8    녹조 이진 (선택)
"""
import argparse
import glob
import os
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.dataset import GreenAlgaeSet, find_captures, sibling
from greenalgae.metrics import Evaluator, format_report
from greenalgae.model import get_model

VMIN, VMAX = 0.0, 0.30      # NDCI 표시 범위


def ndci_from_refl(x_raw: np.ndarray) -> np.ndarray:
    """원본 반사율 (5,H,W) [B,G,R,RE,NIR] → NDCI (H,W). NDWI 안 씀."""
    R, RE = x_raw[2], x_raw[3]
    den = RE + R
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (RE[m] - R[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


@torch.no_grad()
def _forward(model, x):
    return torch.sigmoid(model(x).float())


@torch.no_grad()
def _forward_tta(model, x, tta: bool):
    """좌우/상하 뒤집기 4종 평균. 회전은 안 넣는다 (분광 불변이라 뒤집기만으로 충분)."""
    if not tta:
        return _forward(model, x)
    ps = []
    for fh in (False, True):
        for fv in (False, True):
            xt = x
            if fh:
                xt = torch.flip(xt, dims=[3])
            if fv:
                xt = torch.flip(xt, dims=[2])
            p = _forward(model, xt)
            if fh:
                p = torch.flip(p, dims=[3])
            if fv:
                p = torch.flip(p, dims=[2])
            ps.append(p)
    return torch.stack(ps).mean(0)


def _window(t: int, device) -> torch.Tensor:
    w = torch.hann_window(t, periodic=False, device=device).clamp_min(1e-3)
    return w[:, None] * w[None, :]


def _starts(n: int, tile: int, step: int):
    s = list(range(0, n - tile + 1, step))
    if not s or s[-1] != n - tile:
        s.append(n - tile)
    return s


@torch.no_grad()
def predict(model, x, tta: bool, tile: int, overlap: int) -> np.ndarray:
    """x: (1,5,H,W) 표준화 완료. 반환: prob (H,W) numpy."""
    _, _, H, W = x.shape
    if not tile:
        return _forward_tta(model, x, tta)[0, 0].cpu().numpy()

    dev = x.device
    ph, pw = max(0, tile - H), max(0, tile - W)
    if ph or pw:
        x = torch.nn.functional.pad(x, (0, pw, 0, ph), mode="reflect")
    Hp, Wp = H + ph, W + pw
    step = max(1, tile - overlap)
    acc_p = torch.zeros(Hp, Wp, device=dev)
    acc_w = torch.zeros(Hp, Wp, device=dev)
    win = _window(tile, dev)
    for y in _starts(Hp, tile, step):
        for xx in _starts(Wp, tile, step):
            p = _forward_tta(model, x[:, :, y:y + tile, xx:xx + tile], tta)
            acc_p[y:y + tile, xx:xx + tile] += p[0, 0] * win
            acc_w[y:y + tile, xx:xx + tile] += win
    return (acc_p / acc_w.clamp_min(1e-6))[:H, :W].cpu().numpy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--data", required=True, help="IMG_XXXX_x.npy 가 있는 폴더 (하위 재귀)")
    ap.add_argument("--out", default="preds")
    ap.add_argument("--tta", action="store_true")
    ap.add_argument("--tile", type=int, default=512, help="0 = 전체 이미지 한 번에")
    ap.add_argument("--overlap", type=int, default=128)
    ap.add_argument("--tau", type=float, default=None, help="기본값 = 체크포인트에 저장된 τ")
    ap.add_argument("--png", action="store_true")
    ap.add_argument("--save-prob", action="store_true")
    ap.add_argument("--save-mask", action="store_true")
    ap.add_argument("--eval", action="store_true", help="label.npy 가 있으면 §11 평가표를 낸다")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"

    ck = torch.load(a.ckpt, map_location=dev, weights_only=False)
    model = get_model(ck["arch"], 5, ck["base"]).to(dev).eval()
    model.load_state_dict(ck["model"])
    mean, std = np.asarray(ck["mean"], np.float32), np.asarray(ck["std"], np.float32)
    tau = float(a.tau if a.tau is not None else ck["tau"])
    print(f"ckpt: {a.ckpt}  arch={ck['arch']} base={ck['base']}  τ={tau:.2f}")

    files = find_captures(a.data)
    if not files:
        files = sorted(glob.glob(os.path.join(a.data, "IMG_*_x.npy")))
    if not files:
        raise SystemExit(f"캡처를 못 찾았다: {a.data}")
    print(f"캡처 {len(files)}장  tile={a.tile} overlap={a.overlap} tta={a.tta}")

    if a.png:
        import matplotlib
        import matplotlib.colors as mcolors
        from matplotlib import image as mpimg
        cmap = matplotlib.colormaps["turbo"]
        norm = mcolors.Normalize(VMIN, VMAX)

    m3 = mean.reshape(5, 1, 1)
    s3 = np.maximum(std, 1e-6).reshape(5, 1, 1)

    for f in files:
        stem = os.path.basename(f)[: -len("_x.npy")]
        x_raw = np.load(f).astype(np.float32)
        ndci = ndci_from_refl(x_raw)                     # 원본 반사율에서 NDCI (NDWI 안 씀)
        xt = torch.from_numpy((x_raw - m3) / s3)[None].to(dev)
        prob = predict(model, xt, a.tta, a.tile, a.overlap)

        water = prob > tau
        vp = sibling(f, "valid")
        if os.path.exists(vp):
            water &= np.load(vp)                         # 정합 가장자리 등 제외
        heat = np.where(water, ndci, np.nan).astype(np.float32)   # ★ binary × NDCI

        np.save(os.path.join(a.out, f"{stem}_heat.npy"), heat)
        if a.save_prob:
            np.save(os.path.join(a.out, f"{stem}_prob.npy"), prob.astype(np.float32))
        if a.save_mask:
            np.save(os.path.join(a.out, f"{stem}_mask.npy"), water.astype(np.uint8))
        if a.png:
            rgba = cmap(norm(np.nan_to_num(heat, nan=VMIN)))
            rgba[..., 3] = water.astype(np.float32)      # 녹조 아님 = 투명
            mpimg.imsave(os.path.join(a.out, f"{stem}_heat.png"), rgba)

    print(f"추론 완료{' +TTA' if a.tta else ''}  {len(files)}장 → {a.out}")

    # ── 최종 평가 (§11). label.npy 필요. test 날짜는 여기서 '한 번만'. ──
    if a.eval:
        if not os.path.exists(sibling(files[0], "label")):
            print("\n[--eval] label.npy 가 없다. 평가를 건너뛴다.")
            return
        ds = GreenAlgaeSet(files, (mean, std), patch=None, train=False)
        ev = Evaluator()
        with torch.no_grad():
            for i in range(len(ds)):
                b = {k: (v[None].to(dev) if torch.is_tensor(v) else v) for k, v in ds[i].items()}
                prob = predict(model, b["x"], a.tta, a.tile, a.overlap)
                ev.update(torch.from_numpy(prob).to(dev)[None, None], b, is_prob=True)
        print()
        print(format_report(ev.compute(tau), f"AI  (arch={ck['arch']}, τ={tau:.2f})"))


if __name__ == "__main__":
    main()
