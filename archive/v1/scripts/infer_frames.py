# -*- coding: utf-8 -*-
"""raw 낱장 → 녹조지수 예측(견고판). 손상/잠금 npz는 건너뛴다.

infer.py와 동일 산출(preds/<...>/IMG_XXXX_pred.npy, 육지=NaN)이나, 한 파일이 깨져도
전체가 죽지 않도록 프레임별 try/except + 재시도. 모자이크(mosaic_scene.py) 입력용.
"""
import argparse
import glob
import os
import sys
import time

import numpy as np
import torch

torch.set_num_threads(os.cpu_count() or 4)   # CPU 코어 전부 사용(추론 가속)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.dataset import normalize
from greenalgae.model import get_model


@torch.no_grad()
def predict(model, x, dev, tta):
    t = torch.from_numpy(x)[None].to(dev)
    def fwd(tt):
        w, i = model(tt); return w, i
    if not tta:
        w, i = fwd(t)
        return torch.sigmoid(w)[0, 0].cpu().numpy(), i[0, 0].cpu().numpy()
    ws, iss = [], []
    for fh in (False, True):
        for fv in (False, True):
            tt = t
            if fh: tt = torch.flip(tt, [3])
            if fv: tt = torch.flip(tt, [2])
            w, i = fwd(tt)
            if fh: w = torch.flip(w, [3]); i = torch.flip(i, [3])
            if fv: w = torch.flip(w, [2]); i = torch.flip(i, [2])
            ws.append(torch.sigmoid(w)); iss.append(i)
    return torch.stack(ws).mean(0)[0, 0].cpu().numpy(), torch.stack(iss).mean(0)[0, 0].cpu().numpy()


def load_npz(path, retries=3):
    for k in range(retries):
        try:
            d = np.load(path)
            y = d["y"] if "y" in d.files else None
            return d["x"], d["cal"].astype(np.float32), y
        except PermissionError:
            time.sleep(0.5)                       # 일시적 잠금 → 재시도
        except Exception:
            return None                            # 손상 → 건너뜀
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="runs/unet64/best.pt")
    ap.add_argument("--data", default="dataset/20230814")
    ap.add_argument("--out", default="preds/unet64")
    ap.add_argument("--tta", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    ck = torch.load(a.ckpt, map_location=dev)
    model = get_model(ck.get("arch", "unet"), 5, ck.get("base", 32)).to(dev).eval()
    model.load_state_dict(ck["model"])

    files = sorted(glob.glob(os.path.join(a.data, "IMG_*.npz")))
    t0 = time.time(); ok = 0; skip = []
    for k, f in enumerate(files, 1):
        cid = os.path.basename(f).split("_")[1].split(".")[0]
        loaded = load_npz(f)
        if loaded is None:
            skip.append(cid); continue
        raw, cal, y = loaded
        x = normalize(raw, cal)
        wprob, idx = predict(model, x, dev, a.tta)
        # 물 = 모델 물헤드 ∩ NDWI(공식) 물마스크 → 육지 오탐 제거
        water = wprob > 0.5
        if y is not None:
            water = water & np.isfinite(y.astype(np.float32))
        pred = np.where(water, idx, np.nan).astype(np.float16)
        np.save(os.path.join(a.out, f"IMG_{cid}_pred.npy"), pred)
        ok += 1
        if k % 20 == 0 or k == len(files):
            print(f"    {k}/{len(files)}  ok={ok} skip={len(skip)}  {time.time()-t0:.0f}s", flush=True)
    print(f"[infer] 완료 {ok}/{len(files)} → {a.out}  건너뜀={skip}")


if __name__ == "__main__":
    main()
