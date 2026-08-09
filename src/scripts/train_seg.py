# -*- coding: utf-8 -*-
"""녹조 의미분할 학습 — UBAI(학교 GPU) 실행용.

    python src/scripts/train_seg.py --data ~/algae_v1 --name base_6ch
    python src/scripts/train_seg.py --data ~/algae_v1 --name base_5ch --channels 5
    python src/scripts/train_seg.py --data ~/algae_v1 --name base_6ch --resume   # 이어받기
    python src/scripts/train_seg.py --data ~/algae_v1 --dry                      # 확인만

설계 = 문서/설계/학습_파이프라인_설계.md · 라벨 정의 = 라벨_공식_SSOT.md

핵심 결정과 이유
----------------
입력      **6채널 = 5밴드 + NDCI** (기본), 5채널(밴드만)을 비교군.
          원 계획은 5밴드+회남식+NDCI 7채널이었으나 **회남식은 프레임에서 못 쓴다**
          (지수부 −13~−34, 라벨과 음의 상관). MCI 도 스컴에서 역방향이라 기각.

정규화    **밴드만 프레임별 표준화. NDCI 채널은 손대지 않는다.**
          밴드는 촬영일 간 반사도가 11.5배 흔들려 절대값을 못 믿지만,
          NDCI 는 **0 이 물리적 기준**(RedEdge=Red)이라 표준화하면 그 의미가 사라진다.

분할      **촬영일 단위.** 프레임 중첩이 70~80% 라 프레임으로 나누면
          인접 프레임이 train/test 에 섞여 성능이 부풀려진다.

손실      Dice + Focal, **255 는 두 항 모두에서 제외**.
          녹조는 유효화소의 1.5% 뿐(1:60). BCE 단독이면 전부 0 을 찍고 98% 를 보고한다.
          255 를 안 빼면 그게 '녹조 아님' 으로 들어가 최악이 된다.

샘플링    녹조가 있는 곳을 절반 확률로 크롭. 안 하면 배치 대부분이 음성뿐이다.

지표      **녹조 IoU · Recall · Precision.** pixel accuracy 는 쓰지 않는다.
"""
import argparse
import json
import os
import random
import time

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

IGNORE = 255


# ── 데이터 ────────────────────────────────────────────────────────────────
class AlgaeSet(Dataset):
    """memmap 패키지에서 512 크롭 한 장. 녹조가 있으면 절반 확률로 그 주변을 뽑는다."""

    def __init__(self, root, split, size=512, channels=6, pos_ratio=0.5, train=True):
        self.idx = json.load(open(os.path.join(root, "index.json"), encoding="utf-8"))
        n, c, h, w = (self.idx["shape"][k] for k in ("n", "c", "h", "w"))
        self.x = np.load(os.path.join(root, "x.f16"), mmap_mode="r")
        self.y = np.load(os.path.join(root, "y.u8"), mmap_mode="r")
        self.rows = [r for r in self.idx["frames"] if r["split"] == split]
        self.size, self.channels, self.pos_ratio, self.train = size, channels, pos_ratio, train
        self.hw = (h, w)

    def __len__(self):
        return len(self.rows)

    def _box(self, y):
        s = self.size
        H, W = self.hw
        if self.train and random.random() < self.pos_ratio:
            ys, xs = np.nonzero(y == 1)
            if len(ys):
                i = random.randrange(len(ys))
                return (int(np.clip(ys[i] - s // 2, 0, max(H - s, 0))),
                        int(np.clip(xs[i] - s // 2, 0, max(W - s, 0))))
        if self.train:
            return random.randrange(max(H - s, 0) + 1), random.randrange(max(W - s, 0) + 1)
        return max((H - s) // 2, 0), max((W - s) // 2, 0)      # 검증은 항상 중앙

    def __getitem__(self, i):
        r = self.rows[i]
        j = r["i"]
        x = np.asarray(self.x[j], dtype=np.float32)            # (5,H,W)
        y = np.asarray(self.y[j])

        # 유효 화소 = 라벨이 255 가 아닌 곳 (255 는 무효·제외를 모두 포함한다)
        v = y != IGNORE
        if not v.any():
            v = np.ones_like(y, bool)

        # 밴드만 프레임별 표준화. 촬영일 드리프트를 여기서 흡수한다.
        mu = x[:, v].mean(1)[:, None, None]
        sd = x[:, v].std(1)[:, None, None] + 1e-6
        xs = (x - mu) / sd

        if self.channels >= 6:
            # NDCI 는 원본 반사율로 계산하고 **표준화하지 않는다** (0 이 물리적 기준)
            red, rededge = x[2], x[3]
            den = rededge + red
            ndci = np.zeros_like(den)
            m = np.abs(den) > 1e-9
            ndci[m] = (rededge[m] - red[m]) / den[m]
            xs = np.concatenate([xs, np.clip(ndci, -1, 1)[None]], 0)

        y0, x0 = self._box(y)
        s = self.size
        xc, yc = xs[:, y0:y0 + s, x0:x0 + s], y[y0:y0 + s, x0:x0 + s]
        if xc.shape[1] != s or xc.shape[2] != s:
            ph, pw = s - xc.shape[1], s - xc.shape[2]
            xc = np.pad(xc, ((0, 0), (0, ph), (0, pw)))
            yc = np.pad(yc, ((0, ph), (0, pw)), constant_values=IGNORE)

        if self.train:                     # 증강은 뒤집기·회전만 (밝기·색은 표준화 축을 흔든다)
            if random.random() < 0.5:
                xc, yc = xc[:, :, ::-1], yc[:, ::-1]
            if random.random() < 0.5:
                xc, yc = xc[:, ::-1], yc[::-1]
            k = random.randrange(4)
            if k:
                xc, yc = np.rot90(xc, k, (1, 2)), np.rot90(yc, k)

        return (torch.from_numpy(np.ascontiguousarray(xc)),
                torch.from_numpy(np.ascontiguousarray(yc)).long())


# ── 손실 ──────────────────────────────────────────────────────────────────
class DiceFocal(nn.Module):
    def __init__(self, alpha=0.75, gamma=2.0, w_dice=1.0, w_focal=1.0):
        super().__init__()
        self.a, self.g, self.wd, self.wf = alpha, gamma, w_dice, w_focal

    def forward(self, logit, target):
        logit = logit.squeeze(1)
        m = target != IGNORE                      # ← 제외 화소는 학습 신호를 주지 않는다
        if not m.any():
            return logit.sum() * 0.0
        z, t = logit[m], target[m].float()
        p = torch.sigmoid(z)
        bce = F.binary_cross_entropy_with_logits(z, t, reduction="none")
        pt = p * t + (1 - p) * (1 - t)
        at = self.a * t + (1 - self.a) * (1 - t)
        focal = (at * (1 - pt).pow(self.g) * bce).mean()
        dice = 1 - (2 * (p * t).sum() + 1.0) / (p.sum() + t.sum() + 1.0)
        return self.wd * dice + self.wf * focal


@torch.no_grad()
def evaluate(model, loader, dev, thr=0.5, limit=0):
    model.eval()
    tp = fp = fn = 0
    for bi, (xb, yb) in enumerate(loader):
        if limit and bi >= limit:
            break
        xb, yb = xb.to(dev, non_blocking=True), yb.to(dev, non_blocking=True)
        with torch.autocast("cuda", dtype=torch.float16, enabled=dev.type == "cuda"):
            pr = torch.sigmoid(model(xb).squeeze(1)) > thr
        m = yb != IGNORE
        t = (yb == 1) & m
        tp += int((pr & t).sum()); fp += int((pr & ~t & m).sum()); fn += int((~pr & t).sum())
    return {"iou": tp / max(tp + fp + fn, 1), "recall": tp / max(tp + fn, 1),
            "precision": tp / max(tp + fp, 1), "dice": 2 * tp / max(2 * tp + fp + fn, 1),
            "tp": tp, "fp": fp, "fn": fn}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="make_dataset.py 가 만든 폴더")
    ap.add_argument("--out", default="runs")
    ap.add_argument("--name", default="base_6ch")
    ap.add_argument("--channels", type=int, default=6, choices=[5, 6])
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--bs", type=int, default=16, help="A10 24GB 기준 16~32")
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--size", type=int, default=512)
    ap.add_argument("--encoder", default="resnet34")
    ap.add_argument("--pretrained", default="imagenet", help="none 이면 scratch")
    ap.add_argument("--workers", type=int, default=8, help="UBAI 는 28코어 배정")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--smoke", type=int, default=0,
                    help="배치 N개만 돌려 학습 경로를 검증한다 (서버 첫 실행 전 확인용)")
    a = ap.parse_args()

    torch.manual_seed(a.seed); np.random.seed(a.seed); random.seed(a.seed)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    tr = AlgaeSet(a.data, "train", a.size, a.channels, train=True)
    va = AlgaeSet(a.data, "val", a.size, a.channels, train=False)
    sp = tr.idx["split_dates"]
    print(f"데이터  {a.data}")
    print(f"        train {len(tr):,} · val {len(va):,} 프레임")
    print(f"        train {len(sp['train'])}일 · val {sp['val']} · test {sp['test']} (test 는 열지 않는다)")
    print(f"입력    {a.channels}채널 " + ("(5밴드 + NDCI)" if a.channels == 6 else "(5밴드만)"))
    print(f"장치    {dev} " + (torch.cuda.get_device_name(0) if dev.type == "cuda" else ""))

    import segmentation_models_pytorch as smp
    model = smp.Unet(encoder_name=a.encoder,
                     encoder_weights=None if a.pretrained == "none" else a.pretrained,
                     in_channels=a.channels, classes=1).to(dev)
    print(f"모델    smp.Unet({a.encoder}, {a.pretrained}) "
          f"{sum(p.numel() for p in model.parameters())/1e6:.1f}M")

    if a.dry:
        xb, yb = tr[0]
        print(f"\n[dry] 크롭 {tuple(xb.shape)} · 라벨 {tuple(yb.shape)}")
        print(f"[dry] 녹조 {(yb==1).float().mean()*100:.2f}% · 제외 {(yb==255).float().mean()*100:.2f}%")
        print(f"[dry] 채널별 평균 {[round(float(xb[c].mean()),3) for c in range(xb.shape[0])]}")
        with torch.no_grad():
            print(f"[dry] forward → {tuple(model(xb[None].to(dev)).shape)}")
        return

    dl_tr = DataLoader(tr, batch_size=a.bs, shuffle=True, num_workers=a.workers,
                       pin_memory=True, drop_last=True, persistent_workers=a.workers > 0)
    dl_va = DataLoader(va, batch_size=a.bs, shuffle=False, num_workers=a.workers,
                       pin_memory=True, persistent_workers=a.workers > 0)

    crit = DiceFocal()
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=a.epochs)
    scaler = torch.amp.GradScaler("cuda", enabled=dev.type == "cuda")

    run = os.path.join(a.out, a.name)
    os.makedirs(run, exist_ok=True)
    hist, best, ep0 = [], -1.0, 1

    # SLURM 은 48시간 제한이 있고 잡이 끊길 수 있다. 마지막 상태에서 이어받는다.
    last = os.path.join(run, "last.pt")
    if a.resume and os.path.exists(last):
        ck = torch.load(last, map_location=dev)
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"])
        sched.load_state_dict(ck["sched"]); scaler.load_state_dict(ck["scaler"])
        ep0 = ck["epoch"] + 1; best = ck.get("best", -1.0); hist = ck.get("history", [])
        print(f"이어받기 epoch {ep0} 부터 (best IoU {best:.4f})")

    print(f"\n{'ep':>3} {'loss':>8} {'IoU':>7} {'Recall':>7} {'Prec':>7} {'Dice':>7} {'sec':>6}")
    print("-" * 52)
    for ep in range(ep0, a.epochs + 1):
        model.train(); t0 = time.time(); tot = n = 0
        for bi, (xb, yb) in enumerate(dl_tr):
            if a.smoke and bi >= a.smoke:
                break
            xb, yb = xb.to(dev, non_blocking=True), yb.to(dev, non_blocking=True)
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda", dtype=torch.float16, enabled=dev.type == "cuda"):
                loss = crit(model(xb), yb)
            scaler.scale(loss).backward(); scaler.step(opt); scaler.update()
            tot += float(loss) * xb.size(0); n += xb.size(0)
        sched.step()

        m = evaluate(model, dl_va, dev, limit=a.smoke)
        m.update(epoch=ep, loss=tot / max(n, 1), sec=round(time.time() - t0, 1))
        hist.append(m)
        print(f"{ep:>3} {m['loss']:>8.4f} {m['iou']:>7.4f} {m['recall']:>7.4f} "
              f"{m['precision']:>7.4f} {m['dice']:>7.4f} {m['sec']:>6.0f}", flush=True)

        if a.smoke:                       # 스모크는 경로 검증만 — runs/ 를 더럽히지 않는다
            print(f"\n[smoke] 배치 {a.smoke}개 학습·평가 통과. 실제 학습은 --smoke 없이.")
            return

        json.dump({"args": vars(a), "split": sp, "history": hist},
                  open(os.path.join(run, "history.json"), "w"), indent=1)
        state = {"model": model.state_dict(), "opt": opt.state_dict(),
                 "sched": sched.state_dict(), "scaler": scaler.state_dict(),
                 "epoch": ep, "best": best, "history": hist, "args": vars(a), "split": sp}
        torch.save(state, last)
        if m["iou"] > best:
            best = m["iou"]; state["best"] = best
            torch.save(state, os.path.join(run, "best.pt"))
    print("-" * 52)
    print(f"최고 val 녹조 IoU {best:.4f} → {run}/best.pt")


if __name__ == "__main__":
    main()
