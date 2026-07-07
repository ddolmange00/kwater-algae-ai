# -*- coding: utf-8 -*-
"""학습된 모델로 raw 5밴드 → 녹조 히트맵 추론 (낱장). 이후 스티칭.

사용:
  python scripts/infer.py --ckpt runs/best.pt --data ./학습데이터셋/20230814 --out preds
"""
import argparse
import glob
import os
import sys

import numpy as np
import torch
import matplotlib
import matplotlib.colors as mcolors
from matplotlib import image as mpimg

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.dataset import normalize
from greenalgae.model import UNet

VMIN, VMAX = -0.4, 0.4


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="preds")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"

    ck = torch.load(a.ckpt, map_location=dev)
    model = UNet(5, ck.get("base", 32)).to(dev).eval()
    model.load_state_dict(ck["model"])
    cmap = matplotlib.colormaps["RdYlGn"]; norm = mcolors.Normalize(VMIN, VMAX)

    files = sorted(glob.glob(os.path.join(a.data, "IMG_*.npz")))
    for f in files:
        cid = os.path.basename(f).split("_")[1].split(".")[0]
        d = np.load(f)
        x = normalize(d["x"], d["cal"].astype(np.float32))
        with torch.no_grad():
            w_logit, idx = model(torch.from_numpy(x)[None].to(dev))
            water = (torch.sigmoid(w_logit)[0, 0] > 0.5).cpu().numpy()
            idx = idx[0, 0].cpu().numpy()
        pred = np.where(water, idx, np.nan).astype(np.float16)
        np.save(os.path.join(a.out, f"IMG_{cid}_pred.npy"), pred)
        rgba = cmap(norm(np.nan_to_num(pred.astype(np.float32), nan=VMIN)))
        rgba[..., 3] = water.astype(np.float32)
        mpimg.imsave(os.path.join(a.out, f"IMG_{cid}_pred.png"), rgba)
    print(f"추론 완료 {len(files)}장 → {a.out}  (IMG_XXXX_pred.npy/.png)")


if __name__ == "__main__":
    main()
