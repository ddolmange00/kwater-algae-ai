#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""학습된 U-Net으로 val 프레임 예측 → 발표용 오버레이 패널 PNG 생성.

각 프레임 4열: [원본 RGB | 정답(빨강) | 예측(빨강) | 예측확률 히트맵]  + 프레임별 IoU.
학습(train.py) 이후 실행:
  python scripts/predict_overlay.py                     # val=0819에서 6프레임(녹조비율 스펙트럼)
  python scripts/predict_overlay.py --date 20220819 --n 6
"""
import os, sys, glob, argparse
import numpy as np
import torch
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
# macOS 한글 폰트(없으면 tofu 박스) — AppleGothic은 기본 탑재
for _f in ("AppleGothic", "Apple SD Gothic Neo", "NanumGothic"):
    try:
        matplotlib.font_manager.findfont(_f, fallback_to_default=False)
        matplotlib.rcParams["font.family"] = _f; break
    except Exception:
        continue
matplotlib.rcParams["axes.unicode_minus"] = False
import segmentation_models_pytorch as smp
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from green_algae_from_frames import load_rad, DATA_ROOT, ORDER
from dataset_loader import normalize, MASK_ROOT, excluded_cids

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트
CKPT = os.path.join(MASK_ROOT, "_ckpt", "best.pt")
OUT = os.path.join(PROJ, "data", "03_derived", "녹조Unet_예측")


def stretch(x):
    lo, hi = np.nanpercentile(x, 2), np.nanpercentile(x, 98)
    return np.clip((x - lo) / (hi - lo + 1e-9), 0, 1)


def pick_device():
    if torch.cuda.is_available(): return torch.device("cuda")
    if torch.backends.mps.is_available(): return torch.device("mps")
    return torch.device("cpu")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="20220819", help="예측할 비행일(val 권장)")
    ap.add_argument("--n", type=int, default=6, help="패널에 넣을 프레임 수")
    a = ap.parse_args()

    if not os.path.exists(CKPT):
        sys.exit(f"[에러] 체크포인트 없음: {CKPT}  → 먼저 train.py 실행")
    dev = pick_device()
    ck = torch.load(CKPT, map_location=dev, weights_only=False)
    cfg = ck.get("cfg", {})
    model = smp.Unet(encoder_name=cfg.get("encoder", "resnet34"), encoder_weights=None,
                     in_channels=cfg.get("in_channels", 5), classes=1, activation=None).to(dev)
    model.load_state_dict(ck["model"]); model.eval()
    print(f"[예측] ckpt epoch={ck.get('epoch')} val_IoU={ck.get('iou'):.3f} | device={dev.type}")

    # 라벨 있는 캡처 중 녹조비율 스펙트럼으로 n개 균등 샘플 (패널·개발지 제외)
    skip = excluded_cids(a.date)
    masks = [m for m in sorted(glob.glob(os.path.join(MASK_ROOT, a.date, "masks", "IMG_*.png")))
             if os.path.basename(m).split("_")[1].split(".")[0] not in skip]
    cids = [os.path.basename(m).split("_")[1].split(".")[0] for m in masks]
    fracs = []
    for m in masks:
        g = np.asarray(Image.open(m)) > 127
        fracs.append(g.mean())
    order = np.argsort(fracs)                       # 녹조 적은→많은 순
    idx = np.linspace(0, len(order) - 1, a.n).astype(int)
    sel = [cids[order[i]] for i in idx]
    print(f"  선택 캡처(녹조비율 저→고): {sel}")

    date_dir = os.path.join(DATA_ROOT, a.date)
    fig, axes = plt.subplots(len(sel), 4, figsize=(16, 4 * len(sel)))
    if len(sel) == 1: axes = axes[None, :]
    for r, cid in enumerate(sel):
        x = normalize(date_dir, cid)                                  # (5,H,W)
        gt = (np.asarray(Image.open(os.path.join(MASK_ROOT, a.date, "masks", f"IMG_{cid}.png"))) > 127)
        with torch.no_grad():
            prob = model(torch.from_numpy(x)[None].to(dev)).sigmoid()[0, 0].cpu().numpy()
        pred = prob > 0.5
        inter = (pred & gt).sum(); union = (pred | gt).sum()
        iou = inter / max(union, 1)

        B, G, R = x[0], x[1], x[2]
        rgb = np.dstack([stretch(R), stretch(G), stretch(B)])
        ov_gt = rgb.copy(); ov_gt[gt] = [1, 0, 0]
        ov_pr = rgb.copy(); ov_pr[pred] = [1, 0, 0]

        for c, (img, ttl, cmap) in enumerate([
                (rgb, f"IMG_{cid} 원본RGB", None),
                (ov_gt, f"정답(NDCI규칙) 녹조 {100*gt.mean():.0f}%", None),
                (ov_pr, f"U-Net 예측  IoU={iou:.2f}", None),
                (prob, "예측 확률", "RdYlGn")]):
            axes[r, c].imshow(img, cmap=cmap, vmin=0 if cmap else None, vmax=1 if cmap else None)
            axes[r, c].set_title(ttl, fontsize=11); axes[r, c].axis("off")

    plt.tight_layout()
    os.makedirs(OUT, exist_ok=True)
    fp = os.path.join(OUT, f"예측패널_{a.date}.png")
    plt.savefig(fp, dpi=110, bbox_inches="tight"); plt.close()
    print(f"  저장: {fp}")


if __name__ == "__main__":
    main()
