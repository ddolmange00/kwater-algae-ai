# -*- coding: utf-8 -*-
"""raw 5밴드 → 녹조 히트맵 U-Net 학습 (서버 GPU: 6000 Ada / A10).

사용:
  python scripts/train.py --data ./학습데이터셋/20230814 --epochs 60 --patch 384 --bs 8
"""
import argparse
import csv
import os
import sys
import time

import numpy as np
import torch
from torch.utils.data import DataLoader

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.dataset import GreenAlgaeSet, split_files
from greenalgae.losses import masked_mse, water_loss
from greenalgae.metrics import masked_r2, water_iou
from greenalgae.model import get_model


def set_seed(s: int):
    np.random.seed(s); torch.manual_seed(s); torch.cuda.manual_seed_all(s)


@torch.no_grad()
def evaluate(model, loader, dev):
    model.eval(); mse = r2 = iou = 0.0; n = 0
    for x, y, m in loader:
        x, y, m = x.to(dev), y.to(dev), m.to(dev)
        w_logit, idx = model(x)
        mse += masked_mse(idx, y, m).item(); r2 += masked_r2(idx, y, m); iou += water_iou(w_logit, m); n += 1
    return mse / n, r2 / n, iou / n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="IMG_XXXX.npz 폴더")
    ap.add_argument("--model", default="unet", choices=["unet", "attunet", "hrnet"])
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--patch", type=int, default=384)
    ap.add_argument("--bs", type=int, default=8)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--base", type=int, default=32)
    ap.add_argument("--mse-weight", type=float, default=10.0)
    ap.add_argument("--patience", type=int, default=0, help="조기종료 인내(에폭). 0=조기종료 없음(전체 epoch 실행)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="runs")
    ap.add_argument("--resume", default="")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    set_seed(a.seed)

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    print("device:", dev, torch.cuda.get_device_name(0) if dev == "cuda" else "")

    tr_f, va_f = split_files(a.data, seed=a.seed)
    tr = DataLoader(GreenAlgaeSet(a.data, a.patch, True, tr_f), batch_size=a.bs, shuffle=True,
                    num_workers=a.workers, drop_last=True, pin_memory=(dev == "cuda"))
    va = DataLoader(GreenAlgaeSet(a.data, None, False, va_f), batch_size=1, shuffle=False,
                    num_workers=max(1, a.workers // 2), pin_memory=(dev == "cuda"))
    print(f"train {len(tr_f)}  val {len(va_f)}")

    model = get_model(a.model, 5, a.base).to(dev)
    nparam = sum(p.numel() for p in model.parameters())
    print(f"model: {a.model}  파라미터 {nparam:,} (~{nparam/1e6:.1f}M)")
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, a.epochs)
    # 회귀 안정성: Ampere+ 이면 bf16(scaler 불필요), 아니면 fp16(scaler)
    use_bf16 = (dev == "cuda") and torch.cuda.is_bf16_supported()
    amp_dtype = torch.bfloat16 if use_bf16 else torch.float16
    scaler = torch.cuda.amp.GradScaler(enabled=(dev == "cuda" and not use_bf16))
    print("AMP:", "bf16" if use_bf16 else ("fp16" if dev == "cuda" else "off"))

    start_ep, best, bad = 1, 1e9, 0
    if a.resume and os.path.exists(a.resume):
        ck = torch.load(a.resume, map_location=dev)
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"])
        start_ep = ck["epoch"] + 1; best = ck.get("best", 1e9)
        print(f"resumed from {a.resume} @ep{ck['epoch']}")

    log_path = os.path.join(a.out, "metrics.csv")
    if start_ep == 1:
        with open(log_path, "w", newline="") as f:
            csv.writer(f).writerow(["epoch", "train_loss", "val_mse", "val_r2", "val_iou", "lr", "sec"])

    for ep in range(start_ep, a.epochs + 1):
        model.train(); t0 = time.time(); run = 0.0
        for x, y, m in tr:
            x, y, m = x.to(dev), y.to(dev), m.to(dev)
            opt.zero_grad()
            with torch.cuda.amp.autocast(enabled=(dev == "cuda"), dtype=amp_dtype):
                w_logit, idx = model(x)
                loss = water_loss(w_logit, m) + a.mse_weight * masked_mse(idx, y, m)
            if use_bf16:
                loss.backward(); opt.step()
            else:
                scaler.scale(loss).backward(); scaler.step(opt); scaler.update()
            run += loss.item()
        sched.step()
        vmse, vr2, viou = evaluate(model, va, dev)
        dt = time.time() - t0
        lr = opt.param_groups[0]["lr"]
        print(f"ep{ep:03d}  loss {run/len(tr):.4f}  val_mse {vmse:.5f}  R2 {vr2:.4f}  IoU {viou:.4f}  ({dt:.1f}s)")
        with open(log_path, "a", newline="") as f:
            csv.writer(f).writerow([ep, f"{run/len(tr):.5f}", f"{vmse:.6f}", f"{vr2:.5f}", f"{viou:.5f}", f"{lr:.2e}", f"{dt:.1f}"])

        ck = {"model": model.state_dict(), "opt": opt.state_dict(), "epoch": ep, "best": best,
              "base": a.base, "arch": a.model}
        torch.save(ck, os.path.join(a.out, "last.pt"))
        if vmse < best:
            best = vmse; bad = 0
            torch.save(ck, os.path.join(a.out, "best.pt"))
        else:
            bad += 1
            if a.patience > 0 and bad >= a.patience:
                print(f"조기종료: val_mse {a.patience}에폭 개선 없음"); break

    print(f"best val_mse {best:.5f} → {os.path.join(a.out, 'best.pt')}")


if __name__ == "__main__":
    main()
