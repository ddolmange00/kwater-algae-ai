# -*- coding: utf-8 -*-
"""
train.py — K-water 녹조 이진 세그멘테이션 학습 스크립트
====================================================================
데이터 규약 (docs/DESIGN.md, greenalgae/ 와 동일):
    IMG_XXXX_x.npy      float16/32 (5,H,W)  반사율 [Blue,Green,Red,RedEdge,NIR]
    IMG_XXXX_label.npy  uint8      (H,W)     0=배경 · 1=녹조 · 255=학습제외
    IMG_XXXX_valid.npy  bool       (H,W)     False=신뢰 불가

    학습 타깃  y    = (label == 1)
    손실 마스크 mask = valid & (label != 255)   ← 여기서만 손실·평가

핵심 설계:
    · 손실   = BCEWithLogits + Dice (둘 다 ignore 마스크 적용)
    · 평가   = IoU · F1(Dice) · precision · recall (녹조 클래스, mask 안에서만)
    · 분할   = **촬영일 단위** (날짜 누수 방지, 무작위 분할 금지)
    · 증강   = 좌우/상하 flip
    · 모델   = UNet / AttentionUNet 선택 (models 패키지)

사용 예:
    python models/train.py --root ./dataset --model attunet --epochs 50 --crop 512
    python models/train.py --root ./dataset --model unet --val-dates 20231006
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
from typing import Dict, List, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import Dataset, DataLoader

# ── models 패키지 import (패키지/스크립트 실행 모두 지원) ──
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from models import UNet, AttentionUNet          # repo 루트에서 실행 시
except ImportError:
    from unet import UNet                            # models/ 안에서 직접 실행 시
    from attention_unet import AttentionUNet

IGNORE = 255


# ══════════════════════════════ 데이터 ══════════════════════════════
def find_captures(root: str) -> List[str]:
    """root 아래 모든 IMG_*_x.npy (촬영일 폴더 재귀)."""
    return sorted(glob.glob(os.path.join(root, "**", "IMG_*_x.npy"), recursive=True))


def sibling(x_path: str, kind: str) -> str:
    return x_path[: -len("_x.npy")] + f"_{kind}.npy"


def date_of(x_path: str) -> str:
    """촬영일 = _x.npy 가 들어있는 폴더명 끝 8자리(YYYYMMDD)."""
    name = os.path.basename(os.path.dirname(x_path))
    for i in range(len(name) - 7):
        c = name[i:i + 8]
        if c.isdigit() and c.startswith("20"):
            return c
    return name


def split_by_date(files: Sequence[str], val_dates: Sequence[str]
                  ) -> Tuple[List[str], List[str]]:
    """촬영일 단위 train/val 분할. val_dates 에 든 날짜만 검증셋."""
    val = set(val_dates)
    tr = [f for f in files if date_of(f) not in val]
    va = [f for f in files if date_of(f) in val]
    return tr, va


def compute_band_stats(files: Sequence[str], max_files: int = 40
                       ) -> Tuple[np.ndarray, np.ndarray]:
    """채널별 mean/std — **학습 날짜의 valid 픽셀에서만**. 체크포인트에 저장해 추론 때 재사용."""
    use = files[:max_files] if max_files else files
    n = np.zeros(5); s = np.zeros(5); ss = np.zeros(5)
    for f in use:
        x = np.load(f, mmap_mode="r")
        v = np.asarray(np.load(sibling(f, "valid"), mmap_mode="r"), bool)
        for c in range(5):
            xc = np.asarray(x[c], np.float64)[v]
            n[c] += xc.size; s[c] += xc.sum(); ss[c] += (xc ** 2).sum()
    mean = s / np.maximum(n, 1)
    std = np.sqrt(np.maximum(ss / np.maximum(n, 1) - mean ** 2, 1e-12))
    return mean.astype(np.float32), std.astype(np.float32)


class GreenAlgaeSet(Dataset):
    """(_x, _label, _valid) → (x, y, mask) 텐서.

    train=True: 랜덤 crop + flip 증강 / False: 전체 이미지 그대로(배치 1 권장).
    """

    def __init__(self, files: Sequence[str], mean: np.ndarray, std: np.ndarray,
                 crop: int = 512, train: bool = True, seed: int = 0):
        self.files = list(files)
        self.mean = mean.reshape(5, 1, 1)
        self.std = std.reshape(5, 1, 1)
        self.crop = crop
        self.train = train
        self.rng = np.random.default_rng(seed)

    def __len__(self) -> int:
        return len(self.files)

    def _load(self, f: str):
        x = np.asarray(np.load(f), np.float32)                       # (5,H,W)
        label = np.asarray(np.load(sibling(f, "label")))             # (H,W) 0/1/255
        valid = np.asarray(np.load(sibling(f, "valid")), bool)       # (H,W)
        y = (label == 1).astype(np.float32)
        mask = (valid & (label != IGNORE)).astype(np.float32)        # 손실/평가 영역
        return x, y, mask

    def _rand_crop(self, x, y, mask):
        _, H, W = x.shape
        c = self.crop
        if H < c or W < c:                                           # 작으면 패딩
            ph, pw = max(c - H, 0), max(c - W, 0)
            x = np.pad(x, ((0, 0), (0, ph), (0, pw)))
            y = np.pad(y, ((0, ph), (0, pw)))
            mask = np.pad(mask, ((0, ph), (0, pw)))                  # 패딩부는 mask=0
            _, H, W = x.shape
        top = int(self.rng.integers(0, H - c + 1))
        left = int(self.rng.integers(0, W - c + 1))
        sl = (slice(top, top + c), slice(left, left + c))
        return x[:, sl[0], sl[1]], y[sl], mask[sl]

    def _flip(self, x, y, mask):
        if self.rng.random() < 0.5:                                 # 좌우
            x, y, mask = x[:, :, ::-1], y[:, ::-1], mask[:, ::-1]
        if self.rng.random() < 0.5:                                 # 상하
            x, y, mask = x[:, ::-1, :], y[::-1, :], mask[::-1, :]
        return np.ascontiguousarray(x), np.ascontiguousarray(y), np.ascontiguousarray(mask)

    def __getitem__(self, i: int):
        x, y, mask = self._load(self.files[i])
        if self.train:
            x, y, mask = self._rand_crop(x, y, mask)
            x, y, mask = self._flip(x, y, mask)
        x = (x - self.mean) / self.std                              # 채널 표준화
        return {
            "x": torch.from_numpy(x).float(),                       # (5,H,W)
            "y": torch.from_numpy(y).float().unsqueeze(0),          # (1,H,W)
            "mask": torch.from_numpy(mask).float().unsqueeze(0),    # (1,H,W)
        }


# ══════════════════════════════ 손실 ══════════════════════════════
def masked_bce(logit, y, mask, pos_weight=None):
    pw = None if pos_weight is None else torch.as_tensor(pos_weight, device=logit.device)
    bce = F.binary_cross_entropy_with_logits(logit, y, reduction="none", pos_weight=pw)
    return (bce * mask).sum() / mask.sum().clamp_min(1.0)


def masked_dice(logit, y, mask, eps=1.0):
    p = torch.sigmoid(logit) * mask
    t = y * mask
    dims = (1, 2, 3)
    inter = (p * t).sum(dims)
    union = p.sum(dims) + t.sum(dims)
    return (1.0 - (2 * inter + eps) / (union + eps)).mean()


def bce_dice_loss(logit, y, mask, pos_weight=None):
    """BCE + Dice (둘 다 ignore 마스크 적용). 클래스 불균형(물≫녹조)에 강건."""
    return masked_bce(logit, y, mask, pos_weight) + masked_dice(logit, y, mask)


# ══════════════════════════════ 평가 ══════════════════════════════
class ConfusionMeter:
    """mask 안에서 TP/FP/FN 누적 → IoU·F1·precision·recall (녹조 클래스, τ=0.5)."""

    def __init__(self, tau: float = 0.5):
        self.tau = tau
        self.tp = self.fp = self.fn = 0.0

    @torch.no_grad()
    def update(self, logit, batch):
        m = batch["mask"].bool().reshape(-1)
        if not bool(m.any()):
            return
        prob = torch.sigmoid(logit.reshape(-1)[m])
        y = batch["y"].bool().reshape(-1)[m]
        pred = prob > self.tau
        self.tp += float((pred & y).sum())
        self.fp += float((pred & ~y).sum())
        self.fn += float((~pred & y).sum())

    def compute(self) -> Dict[str, float]:
        tp, fp, fn = self.tp, self.fp, self.fn
        iou = tp / (tp + fp + fn) if (tp + fp + fn) else 0.0
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0     # = Dice
        return {"IoU": iou, "F1": f1, "precision": prec, "recall": rec}


# ══════════════════════════════ 학습 루프 ══════════════════════════════
def build_model(name: str) -> nn.Module:
    name = name.lower()
    if name in ("unet", "u-net"):
        return UNet(in_channels=5, n_classes=1)
    if name in ("attunet", "attention_unet", "attention-unet", "aunet"):
        return AttentionUNet(in_channels=5, n_classes=1)
    raise ValueError(f"알 수 없는 모델: {name} (unet | attunet)")


def auto_val_dates(files: Sequence[str]) -> List[str]:
    """--val-dates 미지정 시: 촬영일 중 가장 최근 1개를 검증셋으로."""
    dates = sorted({date_of(f) for f in files})
    return dates[-1:] if len(dates) >= 2 else dates


def train(args):
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"[device] {device}")

    files = find_captures(args.root)
    # 라벨이 있는 캡처만 사용 (_label.npy 존재)
    files = [f for f in files if os.path.exists(sibling(f, "label"))]
    if not files:
        print(f"[!] '{args.root}' 에 라벨(_label.npy) 있는 캡처가 없다."); sys.exit(1)

    val_dates = args.val_dates or auto_val_dates(files)
    tr_files, va_files = split_by_date(files, val_dates)
    print(f"[split] train {len(tr_files)}장 / val {len(va_files)}장  (val 날짜={val_dates})")
    if not tr_files or not va_files:
        print("[!] train 또는 val 이 비었다. --val-dates 확인."); sys.exit(1)

    mean, std = compute_band_stats(tr_files)
    print(f"[stats] mean={np.round(mean,4)}  std={np.round(std,4)}")

    tr_set = GreenAlgaeSet(tr_files, mean, std, crop=args.crop, train=True, seed=args.seed)
    va_set = GreenAlgaeSet(va_files, mean, std, train=False)
    tr_loader = DataLoader(tr_set, batch_size=args.batch, shuffle=True,
                           num_workers=args.workers, drop_last=True)
    va_loader = DataLoader(va_set, batch_size=1, shuffle=False, num_workers=args.workers)

    model = build_model(args.model).to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"[model] {args.model}  params={n_params/1e6:.2f}M")

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=args.wd)
    os.makedirs(args.out, exist_ok=True)
    ckpt_path = os.path.join(args.out, f"best_{args.model}.pt")
    best_iou = -1.0

    for epoch in range(1, args.epochs + 1):
        # ── train ──
        model.train()
        run = 0.0
        for batch in tr_loader:
            x = batch["x"].to(device); y = batch["y"].to(device); m = batch["mask"].to(device)
            logit = model(x)
            loss = bce_dice_loss(logit, y, m, pos_weight=args.pos_weight)
            opt.zero_grad(); loss.backward(); opt.step()
            run += loss.item()
        tr_loss = run / max(len(tr_loader), 1)

        # ── val ──
        model.eval()
        meter = ConfusionMeter(tau=args.tau)
        with torch.no_grad():
            for batch in va_loader:
                x = batch["x"].to(device)
                logit = model(x)
                meter.update(logit.cpu(), batch)
        mt = meter.compute()
        print(f"[epoch {epoch:3d}] loss={tr_loss:.4f}  "
              f"IoU={mt['IoU']:.4f}  F1={mt['F1']:.4f}  "
              f"P={mt['precision']:.4f}  R={mt['recall']:.4f}")

        # ── best-by-val-IoU 저장 ──
        if mt["IoU"] > best_iou:
            best_iou = mt["IoU"]
            torch.save({"model": args.model, "state_dict": model.state_dict(),
                        "mean": mean, "std": std, "val_dates": val_dates,
                        "epoch": epoch, "val_IoU": best_iou, "tau": args.tau},
                       ckpt_path)
            print(f"           ↳ best 갱신 (IoU={best_iou:.4f}) → {ckpt_path}")

    print(f"\n완료. best val IoU={best_iou:.4f}  체크포인트: {ckpt_path}")


# ══════════════════════════ Hugging Face 연동 ══════════════════════════
# datasets 라이브러리로 (1) 로컬 데이터 → 비공개 HF repo 업로드, (2) HF → 로드.
# 필요 패키지:  pip install datasets huggingface_hub
# 사전 로그인:  huggingface-cli login   (또는 HF_TOKEN 환경변수)
#
# 5밴드 입력은 크기가 크므로 Array3D(shape=(5,H,W)) 피처로 저장한다.

def push_dataset_to_hf(root: str, repo_id: str, private: bool = True):
    """로컬 dataset/ 을 비공개 HF 데이터셋 repo 로 push.

    예:  push_dataset_to_hf("./dataset", "haehaehae/kwater-greenalgae", private=True)
    """
    from datasets import Dataset as HFDataset, Features, Array3D, Array2D, Value

    files = [f for f in find_captures(root) if os.path.exists(sibling(f, "label"))]

    def gen():
        for f in files:
            x = np.load(f).astype(np.float32)                       # (5,H,W)
            label = np.load(sibling(f, "label")).astype(np.uint8)   # (H,W)
            valid = np.load(sibling(f, "valid")).astype(bool)       # (H,W)
            yield {
                "x": x, "label": label, "valid": valid,
                "date": date_of(f),
                "name": os.path.basename(f)[: -len("_x.npy")],
            }

    # 이미지마다 H,W 가 다르면 고정 shape Array 대신 시퀀스로 바꾸거나 타일 통일 필요.
    # 여기서는 동일 해상도(예: 880×1200) 가정.
    H, W = np.load(files[0]).shape[1:]
    features = Features({
        "x": Array3D(shape=(5, H, W), dtype="float32"),
        "label": Array2D(shape=(H, W), dtype="uint8"),
        "valid": Array2D(shape=(H, W), dtype="bool"),
        "date": Value("string"),
        "name": Value("string"),
    })
    ds = HFDataset.from_generator(gen, features=features)
    ds.push_to_hub(repo_id, private=private)
    print(f"[HF] push 완료 → {repo_id} (private={private}, {len(ds)} samples)")


def load_dataset_from_hf(repo_id: str, split: str = "train"):
    """HF hub 에서 데이터셋 로드. 예: load_dataset_from_hf('haehaehae/kwater-greenalgae')."""
    from datasets import load_dataset
    ds = load_dataset(repo_id, split=split)
    ds = ds.with_format("numpy")            # x:(5,H,W), label:(H,W), valid:(H,W)
    print(f"[HF] load 완료 ← {repo_id} ({len(ds)} samples)")
    return ds


# ══════════════════════════════ CLI ══════════════════════════════
def build_argparser():
    ap = argparse.ArgumentParser(description="K-water 녹조 세그멘테이션 학습")
    ap.add_argument("--root", default="./dataset", help="촬영일 폴더들의 상위 경로")
    ap.add_argument("--model", default="unet", help="unet | attunet")
    ap.add_argument("--val-dates", nargs="*", default=None, help="검증 촬영일(YYYYMMDD)")
    ap.add_argument("--epochs", type=int, default=50)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--crop", type=int, default=512, help="학습 랜덤 crop 크기")
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--wd", type=float, default=1e-4)
    ap.add_argument("--pos-weight", type=float, default=None, help="BCE 양성 가중(불균형 보정)")
    ap.add_argument("--tau", type=float, default=0.5, help="평가 임계 확률")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="./checkpoints")
    return ap


if __name__ == "__main__":
    train(build_argparser().parse_args())
