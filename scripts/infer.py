# -*- coding: utf-8 -*-
"""학습된 모델로 raw 5밴드 → 녹조 히트맵(값) 추론 (낱장). 이후 스티칭.

기본: 값(.npy)만 저장 — 용량 절약 (PNG 미저장). --png 로 히트맵도 저장.
--tta: 뒤집기 4종 평균(Test-Time Augmentation) — 약간 느리지만 정확도·안정성↑.

사용:
  python scripts/infer.py --ckpt runs/unet/best.pt --data ./dataset/20230814 --out preds/unet
  python scripts/infer.py --ckpt runs/unet/best.pt --data ./dataset/20230814 --out preds/unet --tta
"""
import argparse
import glob
import os
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.dataset import normalize
from greenalgae.model import get_model

VMIN, VMAX = -0.4, 0.4


@torch.no_grad()
def predict(model, x, tta: bool):
    """x: (1,5,H,W). 반환: water_prob(H,W), index(H,W) numpy."""
    if not tta:
        w, i = model(x)
        return torch.sigmoid(w)[0, 0].cpu().numpy(), i[0, 0].cpu().numpy()
    ws, iss = [], []
    for fh in (False, True):
        for fv in (False, True):
            xt = x
            if fh: xt = torch.flip(xt, dims=[3])
            if fv: xt = torch.flip(xt, dims=[2])
            w, i = model(xt)
            if fh: w = torch.flip(w, dims=[3]); i = torch.flip(i, dims=[3])
            if fv: w = torch.flip(w, dims=[2]); i = torch.flip(i, dims=[2])
            ws.append(torch.sigmoid(w)); iss.append(i)
    w = torch.stack(ws).mean(0)[0, 0].cpu().numpy()
    i = torch.stack(iss).mean(0)[0, 0].cpu().numpy()
    return w, i


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="preds")
    ap.add_argument("--png", action="store_true", help="히트맵 PNG도 저장(기본 미저장)")
    ap.add_argument("--tta", action="store_true", help="뒤집기 4종 평균(정확도↑, 느려짐)")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"

    ck = torch.load(a.ckpt, map_location=dev)
    model = get_model(ck.get("arch", "unet"), 5, ck.get("base", 32)).to(dev).eval()
    model.load_state_dict(ck["model"])

    if a.png:
        import matplotlib
        import matplotlib.colors as mcolors
        from matplotlib import image as mpimg
        cmap = matplotlib.colormaps["RdYlGn"]; norm = mcolors.Normalize(VMIN, VMAX)

    files = sorted(glob.glob(os.path.join(a.data, "IMG_*.npz")))
    for f in files:
        cid = os.path.basename(f).split("_")[1].split(".")[0]
        d = np.load(f)
        x = normalize(d["x"], d["cal"].astype(np.float32))
        wprob, idx = predict(model, torch.from_numpy(x)[None].to(dev), a.tta)
        water = wprob > 0.5
        pred = np.where(water, idx, np.nan).astype(np.float16)   # 육지=NaN
        np.save(os.path.join(a.out, f"IMG_{cid}_pred.npy"), pred)
        if a.png:
            rgba = cmap(norm(np.nan_to_num(pred.astype(np.float32), nan=VMIN)))
            rgba[..., 3] = water.astype(np.float32)
            mpimg.imsave(os.path.join(a.out, f"IMG_{cid}_pred.png"), rgba)

    tag = " +TTA" if a.tta else ""
    print(f"추론 완료{tag} {len(files)}장 → {a.out}  (값 npy{'/.png' if a.png else ', PNG 미저장'})")


if __name__ == "__main__":
    main()
