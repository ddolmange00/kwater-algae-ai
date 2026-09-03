# -*- coding: utf-8 -*-
"""학습 (docs/DESIGN.md §5·§8·§11).  ※ 수식 없음 — 정답 .npy 만 읽는다.

    python greenalgae/learn/train.py --data ./dataset --arch unet \
        --val-dates 20221013 --test-dates 20221021 --out runs/v1

버전 로드맵 (§11): --arch unet(v1) / unet_se(v2) / attunet(v3). 다른 건 다 고정하고
아키텍처만 바꿔 비교한다. test 날짜는 학습 중 절대 열지 않는다.
"""
import argparse
import csv
import json
import os
import sys
import time

import numpy as np
import torch
from torch.utils.data import DataLoader

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from dataset import (GreenAlgaeSet, compute_stats, date_of,
                                find_captures, split_by_date)
from losses import total_loss
from metrics import ALGAE_CH, Evaluator, format_report
from greenalgae.detect.model import get_model


def set_seed(s: int):
    np.random.seed(s); torch.manual_seed(s); torch.cuda.manual_seed_all(s)


def to_dev(batch, dev):
    return {k: (v.to(dev, non_blocking=True) if torch.is_tensor(v) else v)
            for k, v in batch.items()}


@torch.no_grad()
def evaluate(model, loader, dev, amp_dtype):
    model.eval()
    ev = Evaluator()
    for batch in loader:
        batch = to_dev(batch, dev)
        with torch.autocast(dev, dtype=amp_dtype, enabled=(dev == "cuda")):
            logit = model(batch["x"])
        ev.update(logit.float(), batch)
    return ev


def auto_class_weight(files, n_class, cap=10.0, sample=200):
    """빈도가 낮은 클래스에 무게를 준다 — 「중앙 빈도 나누기 제 빈도」.

    2026-08-30 실측(24 촬영일 5,198캡처): 물 27.0 % · 녹조 12.4 % · 육지 52.7 % ·
    **그림자 0.51 %**. 가중치 없이 CrossEntropy 를 돌리면 육지가 절반을 넘어
    그림자는 아예 안 배우고 녹조도 묻힌다 (greenalgae/learn/losses.py 머리말).

    순수 역수(1/f)는 그림자에 180배를 줘서 학습이 그쪽으로 쏠린다. 그래서
    **중앙 빈도 기준**으로 누르고 `cap` 에서 자른다. 인쇄된 값을 그대로
    `--pos-weight` 에 넣어 손으로 바꿀 수 있다.
    """
    idx = np.linspace(0, len(files) - 1, min(sample, len(files))).astype(int)
    cnt = np.zeros(256, np.int64)
    for i in idx:
        lab = np.load(files[i].replace("_x.npy", "_label.npy"), mmap_mode="r")
        v, c = np.unique(np.asarray(lab), return_counts=True)
        cnt[v] += c
    f = cnt[:n_class].astype(np.float64)
    f = f / max(f.sum(), 1.0)
    seen = f > 0
    if not seen.any():
        return [1.0] * n_class
    med = float(np.median(f[seen]))
    w = np.where(seen, np.minimum(med / np.maximum(f, 1e-12), cap), 1.0)
    return [round(float(x), 4) for x in w]


@torch.no_grad()
def mine_hard_negatives(model, files, stats, dev, amp_dtype, rng,
                        n_files: int, per_file: int, thr: float):
    """모델 자신의 오답(녹조로 잘못 찍은 곳)에서 하드 네거티브를 뽑는다. 학습셋에서만."""
    model.eval()
    idxs = rng.choice(len(files), size=min(n_files, len(files)), replace=False)
    ds = GreenAlgaeSet([files[i] for i in idxs], stats, patch=None, train=False)
    pools = {}
    for j in range(len(ds)):
        b = ds[j]
        x = b["x"][None].to(dev)
        with torch.autocast(dev, dtype=amp_dtype, enabled=(dev == "cuda")):
            out = model(x).float()
        # 다클래스에서 채널 0 은 「물」이다 — sigmoid 를 씌우면 물 확률을 녹조로 읽는다.
        prob = (torch.softmax(out, 1)[0, ALGAE_CH] if out.shape[1] > 1
                else torch.sigmoid(out)[0, 0])
        wrong = (prob > thr).cpu().numpy() & (~b["y"][0].bool().numpy()) & b["mask"][0].numpy()
        ys, xs = np.nonzero(wrong)
        if len(ys) == 0:
            continue
        if len(ys) > per_file:
            k = rng.choice(len(ys), per_file, replace=False)
            ys, xs = ys[k], xs[k]
        pools[int(idxs[j])] = np.stack([ys, xs], 1).astype(np.int32)
    return pools


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="IMG_XXXX_x.npy 가 촬영일 폴더별로 있는 루트")
    ap.add_argument("--val-dates", nargs="+", required=True)
    ap.add_argument("--test-dates", nargs="+", required=True)
    ap.add_argument("--arch", default="unet", choices=["unet", "unet_se", "attunet"])
    ap.add_argument("--base", type=int, default=32)
    ap.add_argument("--classes", type=int, default=2, choices=[2, 3, 4],
                    help="2 = 녹조 이진 (기본) · 3 = +육지 · 4 = +그림자 (greenalgae/learn/codes.py)")
    ap.add_argument("--patch", type=int, default=512)
    ap.add_argument("--ppi", type=int, default=8)
    ap.add_argument("--bs", type=int, default=8)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--patience", type=int, default=12, help="조기종료 (기준: val IoU)")
    # 값 하나면 이진(녹조 양성 가중), 클래스 수만큼이면 다클래스 CE 가중치.
    # 육지가 화소의 52.7%, 그림자가 0.51% 라 가중치 없이 돌리면 그림자를 아예 못 배우고
    # 녹조도 육지에 묻힌다 (greenalgae/learn/losses.py:masked_ce 가 weight 를 받는다).
    ap.add_argument("--pos-weight", type=float, nargs="+", default=None,
                    metavar="W", help="이진: 값 1개 · 다클래스: --classes 개수만큼")
    ap.add_argument("--mine-every", type=int, default=1, help="0 = 끔")
    ap.add_argument("--mine-files", type=int, default=24)
    ap.add_argument("--mine-per-file", type=int, default=2048)
    ap.add_argument("--mine-thr", type=float, default=0.5)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="runs/v1")
    ap.add_argument("--resume", default="")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    set_seed(a.seed)
    rng = np.random.RandomState(a.seed)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    print("device:", dev, torch.cuda.get_device_name(0) if dev == "cuda" else "")

    files = find_captures(a.data)
    if not files:
        raise SystemExit(f"캡처를 못 찾았다: {a.data}/**/IMG_*_x.npy")
    tr_f, va_f, te_f = split_by_date(files, a.val_dates, a.test_dates)
    tr_dates = sorted({date_of(f) for f in tr_f})
    print(f"분할  train {len(tr_f)}캡처 / {len(tr_dates)}일  {tr_dates}")
    print(f"      val   {len(va_f)}캡처  {sorted(a.val_dates)}")
    print(f"      test  {len(te_f)}캡처  {sorted(a.test_dates)}  ← 마지막에 한 번만")
    if not tr_f or not va_f:
        raise SystemExit("train 또는 val 이 비었다. 날짜 이름을 확인할 것.")

    t0 = time.time()
    mean, std = compute_stats(tr_f)
    print(f"표준화(학습 날짜·valid만)  mean={np.round(mean, 4)}  std={np.round(std, 4)}"
          f"  ({time.time() - t0:.1f}s)")
    stats = (mean, std)

    tr_ds = GreenAlgaeSet(tr_f, stats, patch=a.patch, train=True,
                          patches_per_image=a.ppi, seed=a.seed)
    va_ds = GreenAlgaeSet(va_f, stats, patch=None, train=False)
    tr = DataLoader(tr_ds, batch_size=a.bs, shuffle=True, num_workers=a.workers,
                    drop_last=True, pin_memory=(dev == "cuda"))
    va = DataLoader(va_ds, batch_size=1, shuffle=False, num_workers=max(1, a.workers // 2),
                    pin_memory=(dev == "cuda"))

    out_ch = 1 if a.classes == 2 else a.classes
    pw = a.pos_weight
    if pw is not None:
        if out_ch == 1:
            if len(pw) != 1:
                ap.error("이진(--classes 2)에는 --pos-weight 값 하나만 준다")
            pw = pw[0]
        elif len(pw) != a.classes:
            ap.error("--classes %d 인데 --pos-weight 를 %d개 줬다" % (a.classes, len(pw)))
    if out_ch > 1 and pw is None:
        pw = auto_class_weight(tr_f, a.classes)
        print("클래스 가중치(자동 · 중앙빈도 기준): "
              + " · ".join("%s %.2f" % (n, w) for n, w in
                           zip(["물", "녹조", "육지", "그림자"][:a.classes], pw)))
        print("  → 바꾸려면 --pos-weight %s" % " ".join("%.2f" % w for w in pw))
    model = get_model(a.arch, 5, a.base, out_ch=out_ch).to(dev)
    nparam = sum(p.numel() for p in model.parameters())
    print(f"model: {a.arch} base={a.base} out_ch={out_ch}  "
          f"파라미터 {nparam:,} (~{nparam/1e6:.1f}M)")
    if a.classes >= 3:
        names = ["0 물", "1 녹조", "2 육지", "3 그림자"][:a.classes]
        print("클래스 %d — %s (greenalgae/learn/codes.py)" % (a.classes, " · ".join(names)))

    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, mode="max", factor=0.5, patience=4)

    use_bf16 = (dev == "cuda") and torch.cuda.is_bf16_supported()
    amp_dtype = torch.bfloat16 if use_bf16 else torch.float16
    scaler = torch.amp.GradScaler(dev, enabled=(dev == "cuda" and not use_bf16))
    print("AMP:", "bf16" if use_bf16 else ("fp16" if dev == "cuda" else "off"))

    start_ep, best_iou, bad = 1, -1.0, 0
    if a.resume and os.path.exists(a.resume):
        ck = torch.load(a.resume, map_location=dev, weights_only=False)
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"])
        start_ep = ck["epoch"] + 1; best_iou = ck.get("best", -1.0)
        print(f"resumed from {a.resume} @ep{ck['epoch']}  best_iou={best_iou:.4f}")

    log_path = os.path.join(a.out, "metrics.csv")
    COLS = ["epoch", "train_loss", "l_bce", "l_dice", "tau",
            "val_iou", "val_dice", "val_precision", "val_recall", "lr", "sec"]
    if start_ep == 1:
        with open(log_path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(COLS)

    hard_pools = {}
    for ep in range(start_ep, a.epochs + 1):
        model.train()
        t0 = time.time()
        run = {"loss": 0.0, "l_bce": 0.0, "l_dice": 0.0}; n = 0
        for batch in tr:
            batch = to_dev(batch, dev)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(dev, dtype=amp_dtype, enabled=(dev == "cuda")):
                logit = model(batch["x"])
            loss, parts = total_loss(logit.float(), batch, pw)
            if use_bf16 or dev == "cpu":
                loss.backward(); opt.step()
            else:
                scaler.scale(loss).backward(); scaler.step(opt); scaler.update()
            for k in run:
                run[k] += parts[k]
            n += 1
        for k in run:
            run[k] /= max(n, 1)

        ev = evaluate(model, va, dev, amp_dtype)
        tau = ev.best_tau()
        m = ev.compute(tau)
        iou = m["iou"]
        sched.step(iou)
        lr = opt.param_groups[0]["lr"]
        dt = time.time() - t0

        print(f"\nep{ep:03d}  loss {run['loss']:.4f}  "
              f"[bce {run['l_bce']:.4f} | dice {run['l_dice']:.4f}]  ({dt:.1f}s)")
        print(format_report(m, f"val (τ={tau:.2f})"))

        with open(log_path, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([
                ep, f"{run['loss']:.5f}", f"{run['l_bce']:.5f}", f"{run['l_dice']:.5f}",
                f"{tau:.2f}", f"{iou:.5f}", f"{m['dice']:.5f}",
                f"{m['precision']:.5f}", f"{m['recall']:.5f}", f"{lr:.2e}", f"{dt:.1f}"])

        improved = iou > best_iou
        best_iou, bad = (iou, 0) if improved else (best_iou, bad + 1)

        ck = {"model": model.state_dict(), "opt": opt.state_dict(), "epoch": ep,
              "best": best_iou, "arch": a.arch, "base": a.base,
              "out_ch": out_ch, "classes": a.classes,
              "mean": mean, "std": std, "tau": float(tau),
              "val_dates": list(a.val_dates), "test_dates": list(a.test_dates)}
        torch.save(ck, os.path.join(a.out, "last.pt"))
        if improved:
            torch.save(ck, os.path.join(a.out, "best.pt"))
            with open(os.path.join(a.out, "best.json"), "w", encoding="utf-8") as f:
                json.dump({"epoch": ep, **m}, f, ensure_ascii=False, indent=2, default=float)
            print(f"  ★ best val IoU {best_iou:.4f}  (τ={tau:.2f}) → best.pt")

        if a.patience > 0 and bad >= a.patience:
            print(f"\n조기종료: val IoU 가 {a.patience}에폭 개선 없음")
            break

        if a.mine_every and ep % a.mine_every == 0:
            hard_pools = mine_hard_negatives(model, tr_f, stats, dev, amp_dtype, rng,
                                             a.mine_files, a.mine_per_file, a.mine_thr)
            tr_ds.set_hard_negatives(hard_pools)
            tot = sum(len(v) for v in hard_pools.values())
            print(f"  하드 네거티브 {tot:,}점 / {len(hard_pools)}파일 → 다음 에폭 풀")

    print(f"\nbest val IoU {best_iou:.4f} → {os.path.join(a.out, 'best.pt')}")
    print("※ test 날짜는 greenalgae/learn/infer.py --eval 에서 '마지막에 한 번만' 연다.")


if __name__ == "__main__":
    main()
