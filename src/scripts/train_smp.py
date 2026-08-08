#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""녹조 세그멘테이션 U-Net 학습 — 5밴드 프레임 → 녹조 이진마스크.

파이프라인(과업② 픽셀 세그멘테이션 쇼케이스):
  원본 5밴드 프레임 → dataset_loader(입력·라벨 페어) → smp.Unet(in_ch=5, classes=1)
  → 손실 Dice+Focal → 평가 녹조 IoU/Recall/Precision.

정직한 한계(7/12 설계문서 §3 pseudo-label):
  라벨은 '물(NDWI>0) & NDCI>0' 규칙으로 만든 pseudo-label이다. 즉 이 학습은
  "NDCI 임계 규칙을 U-Net이 재현·일반화하는가"를 보는 것이지, Chl-a 정량 정확도 향상이 아니다.
  → 장면단위 분할(train=한 날짜 / val=다른 날짜)로 '새 비행 일반화'를 정직하게 측정한다.

데이터 누수 차단(CLAUDE.md 함정①): 반드시 '장면(날짜) 단위'로 train/val 분할.
  기본값: train=20220812  /  val=20220819.

정규화(설계문서 §6): ImageNet mean/std 쓰지 않음. dataset_loader가 전밴드 공통 SCALE로
  정규화해 밴드 비율(NDWI/NDCI)을 보존한다.

사용:
  python scripts/train.py --smoke                      # 1스텝 스모크(구조 검증, 빠름)
  python scripts/train.py --epochs 15                  # 기본 학습
  python scripts/train.py --train_dates 20220812 --val_dates 20220819 --epochs 20

Kaggle 이식(GPU 1순위): dataset_loader 의 DATA_ROOT/MASK_ROOT 경로만 Kaggle 입력경로로 바꾸면
  동일 코드로 CUDA 학습됨(device 자동 감지). 나머지 로직 변경 불필요.
"""
import os, sys, time, argparse
import numpy as np
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader
import segmentation_models_pytorch as smp

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dataset_loader import AlgaeFrameDataset
from trainset_loader import TrainsetDataset

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트
CKPT_DIR = os.path.join(PROJ, "data", "03_derived", "algae_dataset_2022", "_ckpt")


def pick_device():
    """CUDA(Kaggle) > MPS(Mac) > CPU 순으로 자동 선택."""
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def focal_binary(logit, target, alpha=0.25, gamma=2.0):
    """표준 이진 focal loss(RetinaNet) — logits 입력. 녹조 픽셀 소수 → 어려운 픽셀에 가중.
    smp.losses.FocalLoss가 MPS에서 target.type(output.type()) 문자열 버그로 깨져 직접 구현.
    sigmoid/BCE/pow/mean만 사용 → MPS·CUDA·CPU 모두 동작(Kaggle 이식 동일 코드)."""
    ce = F.binary_cross_entropy_with_logits(logit, target, reduction="none")
    p = torch.sigmoid(logit)
    p_t = p * target + (1.0 - p) * (1.0 - target)          # 정답 클래스 확률
    loss = ce * (1.0 - p_t).pow(gamma)                      # 잘 맞춘 픽셀은 가중↓
    alpha_t = alpha * target + (1.0 - alpha) * (1.0 - target)
    return (alpha_t * loss).mean()


def _metrics(tp, fp, fn):
    """녹조(양성) 클래스 IoU/Recall/Precision — TP/FP/FN에서 직접(reduction 의미 모호 방지)."""
    eps = 1e-9
    iou = tp / (tp + fp + fn + eps)     # 교집합/합집합
    rec = tp / (tp + fn + eps)          # 실제 녹조 중 맞춘 비율
    pre = tp / (tp + fp + eps)          # 녹조라 예측한 것 중 실제 비율
    return float(iou), float(rec), float(pre)


def evaluate(model, loader, device, loss_fns):
    """val 전체 프레임에 대해 손실·녹조클래스 IoU/Recall/Precision 산출."""
    model.eval()
    TP = FP = FN = 0.0
    tot_loss, n = 0.0, 0
    with torch.no_grad():
        for x, y in loader:
            x, y = x.to(device), y.to(device)
            logit = model(x)
            loss = sum(fn(logit, y) for fn in loss_fns)
            tot_loss += float(loss); n += 1
            prob = logit.sigmoid()
            tp, fp, fn_, tn = smp.metrics.get_stats(
                prob, y.long(), mode="binary", threshold=0.5)
            TP += float(tp.sum()); FP += float(fp.sum()); FN += float(fn_.sum())
    iou, rec, pre = _metrics(TP, FP, FN)
    return tot_loss / max(n, 1), iou, rec, pre


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train_dates", nargs="+", default=["20220812"])
    ap.add_argument("--val_dates", nargs="+", default=["20220819"])
    ap.add_argument("--trainset", default=None,
                    help="자체완결형 폴더(algae_trainset) 경로. 주면 원본프레임 대신 이 폴더로 학습")
    ap.add_argument("--epochs", type=int, default=15)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--patch", type=int, default=256)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--encoder", default="resnet34")
    ap.add_argument("--encoder_weights", default="imagenet",
                    help="'imagenet' 또는 'none'(무작위 초기화)")
    ap.add_argument("--in_channels", type=int, default=5)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--cosine", action="store_true",
                    help="코사인 LR 스케줄러(기본 off). 희소 라벨에선 초기 붕괴 탈출 전 LR을 낮춰 역효과 → 기본 상수 LR")
    ap.add_argument("--smoke", action="store_true",
                    help="1 train + 1 val 배치만 돌려 구조 검증 후 종료")
    a = ap.parse_args()

    device = pick_device()
    weights = None if a.encoder_weights.lower() == "none" else a.encoder_weights
    print(f"[train] device={device.type}  train={a.train_dates}  val={a.val_dates}")
    print(f"        encoder={a.encoder}  weights={weights}  in_ch={a.in_channels}  "
          f"patch={a.patch}  batch={a.batch}  lr={a.lr}")

    # 장면단위 분할 (누수 차단): 학습은 패치+증강, val은 전체 프레임
    if a.trainset:                       # 자체완결형 폴더(입력+라벨 내장)
        tr_ds = TrainsetDataset(a.trainset, "train", patch=a.patch, train=True)
        va_ds = TrainsetDataset(a.trainset, "val",   patch=None,    train=False)
        print(f"        trainset={a.trainset}")
    else:                                # 원본 프레임 온더플라이
        tr_ds = AlgaeFrameDataset(a.train_dates, patch=a.patch, train=True)
        va_ds = AlgaeFrameDataset(a.val_dates,   patch=None,    train=False)
    print(f"        train {len(tr_ds)}프레임 / val {len(va_ds)}프레임")

    tr = DataLoader(tr_ds, batch_size=a.batch, shuffle=True,
                    num_workers=a.workers, drop_last=True)
    va = DataLoader(va_ds, batch_size=1, shuffle=False, num_workers=a.workers)

    model = smp.Unet(encoder_name=a.encoder, encoder_weights=weights,
                     in_channels=a.in_channels, classes=1, activation=None).to(device)

    # 손실 = Dice + Focal (녹조 픽셀 소수 → 클래스 불균형; 둘 다 logits 입력)
    # Dice=smp(정상), Focal=자체구현(smp FocalLoss는 MPS 버그) → 둘 다 (logit, target) 시그니처
    dice = smp.losses.DiceLoss(mode="binary", from_logits=True)
    loss_fns = [dice, focal_binary]
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    # 코사인 스케줄러는 옵션(--cosine). 희소 라벨에선 초기 all-negative 붕괴 탈출 전에 LR을 낮춰
    # 오히려 학습을 막음(실측: 상수 LR은 0.48 수렴 vs 코사인은 붕괴). 기본은 상수 LR.
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=a.epochs, eta_min=a.lr * 0.02) if a.cosine else None

    # ---- 스모크: 1스텝 forward/loss/backward + val 1배치 지표 ----
    if a.smoke:
        model.train()
        x, y = next(iter(tr))
        x, y = x.to(device), y.to(device)
        logit = model(x)
        loss = sum(fn(logit, y) for fn in loss_fns)
        loss.backward(); opt.step()
        print(f"[smoke] X{tuple(x.shape)} Y{tuple(y.shape)} → logit{tuple(logit.shape)}  "
              f"loss={loss.item():.4f}")
        xv, yv = next(iter(va))
        with torch.no_grad():
            pv = model(xv.to(device)).sigmoid()
        tp, fp, fn_, tn = smp.metrics.get_stats(pv, yv.to(device).long(),
                                                mode="binary", threshold=0.5)
        iou, rec, pre = _metrics(float(tp.sum()), float(fp.sum()), float(fn_.sum()))
        print(f"[smoke] val 1배치 IoU={iou:.4f} Recall={rec:.4f} Prec={pre:.4f}  "
              f"→ 구조 OK. 실제 학습은 --smoke 빼고 실행.")
        return

    # ---- 학습 루프 ----
    os.makedirs(CKPT_DIR, exist_ok=True)
    best = -1.0
    for ep in range(1, a.epochs + 1):
        model.train()
        t0, run, nb = time.time(), 0.0, 0
        for x, y in tr:
            x, y = x.to(device), y.to(device)
            opt.zero_grad()
            logit = model(x)
            loss = sum(fn(logit, y) for fn in loss_fns)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)   # 진동 억제(gradient clipping)
            opt.step()
            run += loss.item(); nb += 1
        if sched: sched.step()
        vl, iou, rec, pre = evaluate(model, va, device, loss_fns)
        dt = time.time() - t0
        lr_now = sched.get_last_lr()[0] if sched else a.lr
        print(f"[ep {ep:2d}/{a.epochs}] train_loss={run/max(nb,1):.4f}  "
              f"val_loss={vl:.4f}  녹조IoU={iou:.3f}  Recall={rec:.3f}  Prec={pre:.3f}  "
              f"lr={lr_now:.1e}  ({dt:.0f}s)")
        if iou > best:
            best = iou
            torch.save({"model": model.state_dict(), "epoch": ep, "iou": iou,
                        "cfg": vars(a)}, os.path.join(CKPT_DIR, "best.pt"))
            print(f"          ↳ best 갱신 (IoU={iou:.3f}) 저장: {CKPT_DIR}/best.pt")
    print(f"\n완료. best 녹조 IoU={best:.3f}")


if __name__ == "__main__":
    main()
