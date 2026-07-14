# -*- coding: utf-8 -*-
"""학습 (docs/DESIGN.md §7).  ※ 이 파일에 수식은 없다 — 정답 .npy 만 읽는다.

    python scripts/train.py --data ./dataset --variant C \
        --val-dates 20221013 --test-dates 20221021 --out runs/C

절제 실험 (§9) — 라벨을 다시 만들지 않고 정답만 갈아끼운다:
    --variant A   수식 초안        (= 레거시. 수식 재현기)
    --variant B   제거만          (오인식은 지우지만 스컴을 못 찾는다)
    --variant C   제거 + 복원      (본 모델)

⚠️ 학습만 A/B/C 로 갈린다. **검증·평가는 항상 사람 정답(C)으로 한다.**
   "나무에 안 찍는가 / 스컴을 찾는가"는 무엇으로 학습했든 똑같이 물어야 하는 질문이다.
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from greenalgae.dataset import (VARIANTS, GreenAlgaeSet, compute_stats, date_of,
                                find_captures, split_by_date)
from greenalgae.losses import total_loss
from greenalgae.metrics import Evaluator, format_report
from greenalgae.model import get_model


def set_seed(s: int):
    np.random.seed(s)
    torch.manual_seed(s)
    torch.cuda.manual_seed_all(s)


def to_dev(batch, dev):
    return {k: (v.to(dev, non_blocking=True) if torch.is_tensor(v) else v)
            for k, v in batch.items()}


@torch.no_grad()
def evaluate(model, loader, dev, amp_dtype):
    """검증/테스트. 항상 사람 정답(C)으로 채점한다."""
    model.eval()
    ev = Evaluator()
    for batch in loader:
        batch = to_dev(batch, dev)
        with torch.autocast(dev, dtype=amp_dtype, enabled=(dev == "cuda")):
            out = model(batch["x"])
        out = {k: v.float() for k, v in out.items()}
        ev.update(out, batch)
    return ev


@torch.no_grad()
def mine_hard_negatives(model, files, stats, dev, amp_dtype, rng,
                        n_files: int, per_file: int, thr: float):
    """모델 자신의 오답에서 하드 네거티브를 뽑는다 (docs/DESIGN.md §7).

    확률이 높은데 정답이 '물 아님'인 지점 = 모델이 나무·정반사에 속은 곳.
    ⚠️ **학습셋에서만 채굴한다.** 검증셋에서 뽑으면 누수다.
    """
    model.eval()
    idxs = rng.choice(len(files), size=min(n_files, len(files)), replace=False)
    # 평가 모드(전체 이미지, 증강 없음)로 학습 파일을 훑는다. 정답은 사람 라벨(C).
    ds = GreenAlgaeSet([files[i] for i in idxs], stats, patch=None, train=False, variant="C")
    pools = {}
    for j in range(len(ds)):
        b = ds[j]
        x = b["x"][None].to(dev)
        with torch.autocast(dev, dtype=amp_dtype, enabled=(dev == "cuda")):
            prob = torch.sigmoid(model(x)["water"].float())[0, 0]
        wrong = (prob > thr).cpu().numpy() & (~b["y_water"][0].bool().numpy()) & b["valid"][0].numpy()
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
    ap.add_argument("--val-dates", nargs="+", required=True, help="검증 날짜 (τ 탐색·조기종료)")
    ap.add_argument("--test-dates", nargs="+", required=True, help="테스트 날짜 (마지막에 한 번만)")
    ap.add_argument("--variant", default="C", choices=list(VARIANTS), help="학습 정답 (§9)")
    ap.add_argument("--model", default="unet", choices=["unet", "attunet", "hrnet"])
    ap.add_argument("--base", type=int, default=32)
    ap.add_argument("--patch", type=int, default=512)
    ap.add_argument("--ppi", type=int, default=8, help="에폭당 이미지 하나에서 뽑을 패치 수")
    ap.add_argument("--bs", type=int, default=8)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--patience", type=int, default=12, help="조기종료 인내 (기준: val IoU)")
    ap.add_argument("--w-water", type=float, default=1.0)
    ap.add_argument("--w-index", type=float, default=1.0)
    ap.add_argument("--beta", type=float, default=0.05, help="Huber beta (NDCI 스케일)")
    ap.add_argument("--pos-weight", type=float, default=None)
    # 하드 네거티브 마이닝
    ap.add_argument("--mine-every", type=int, default=1, help="0 = 끔")
    ap.add_argument("--mine-files", type=int, default=24, help="에폭당 훑을 학습 파일 수")
    ap.add_argument("--mine-per-file", type=int, default=2048)
    ap.add_argument("--mine-thr", type=float, default=0.5)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="runs/exp")
    ap.add_argument("--resume", default="")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    set_seed(a.seed)
    rng = np.random.RandomState(a.seed)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    print("device:", dev, torch.cuda.get_device_name(0) if dev == "cuda" else "")

    # ── 날짜 단위 분할 (무작위 분할 금지 — 프레임 중첩 70~80%) ──
    files = find_captures(a.data)
    if not files:
        raise SystemExit(f"캡처를 못 찾았다: {a.data}/**/IMG_*_x.npy")
    tr_f, va_f, te_f = split_by_date(files, a.val_dates, a.test_dates)
    tr_dates = sorted({date_of(f) for f in tr_f})
    print(f"분할  train {len(tr_f)}캡처 / {len(tr_dates)}일  {tr_dates}")
    print(f"      val   {len(va_f)}캡처  {sorted(a.val_dates)}")
    print(f"      test  {len(te_f)}캡처  {sorted(a.test_dates)}  ← 마지막에 한 번만 연다")
    if not tr_f or not va_f:
        raise SystemExit("train 또는 val 이 비었다. 날짜 이름을 확인할 것.")

    # ── 표준화: 학습 날짜에서만 계산 → 체크포인트에 저장 ──
    t0 = time.time()
    mean, std = compute_stats(tr_f)
    print(f"표준화(학습 날짜에서만)  mean={np.round(mean, 4)}  std={np.round(std, 4)}"
          f"  ({time.time() - t0:.1f}s)")
    stats = (mean, std)

    tr_ds = GreenAlgaeSet(tr_f, stats, patch=a.patch, train=True, variant=a.variant,
                          patches_per_image=a.ppi, seed=a.seed)
    va_ds = GreenAlgaeSet(va_f, stats, patch=None, train=False, variant="C")   # ★ 평가는 항상 C
    tr = DataLoader(tr_ds, batch_size=a.bs, shuffle=True, num_workers=a.workers,
                    drop_last=True, pin_memory=(dev == "cuda"))
    va = DataLoader(va_ds, batch_size=1, shuffle=False, num_workers=max(1, a.workers // 2),
                    pin_memory=(dev == "cuda"))
    print(f"학습 정답 = variant {a.variant}   |   검증 정답 = variant C (사람 정답)")

    model = get_model(a.model, 5, a.base).to(dev)
    nparam = sum(p.numel() for p in model.parameters())
    print(f"model: {a.model} base={a.base}  파라미터 {nparam:,} (~{nparam/1e6:.1f}M)")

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
        start_ep = ck["epoch"] + 1
        best_iou = ck.get("best", -1.0)
        print(f"resumed from {a.resume} @ep{ck['epoch']}  best_iou={best_iou:.4f}")

    log_path = os.path.join(a.out, "metrics.csv")
    COLS = ["epoch", "train_loss", "l_water", "l_index", "tau", "val_iou", "val_dice",
            "val_precision", "val_recall", "erased_fp_rate", "restored_recall",
            "index_r2_all", "index_mae_all", "lr", "sec"]
    if start_ep == 1:
        with open(log_path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(COLS)

    hard_pools = {}
    for ep in range(start_ep, a.epochs + 1):
        model.train()
        t0 = time.time()
        run = {"loss": 0.0, "l_water": 0.0, "l_index": 0.0}
        n = 0
        for batch in tr:
            batch = to_dev(batch, dev)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(dev, dtype=amp_dtype, enabled=(dev == "cuda")):
                out = model(batch["x"])
            out = {k: v.float() for k, v in out.items()}     # 손실은 fp32 로 (회귀 안정성)
            loss, parts = total_loss(out, batch, a.w_water, a.w_index, a.pos_weight, a.beta)
            if use_bf16 or dev == "cpu":
                loss.backward(); opt.step()
            else:
                scaler.scale(loss).backward(); scaler.step(opt); scaler.update()
            for k in run:
                run[k] += parts[k]
            n += 1
        for k in run:
            run[k] /= max(n, 1)

        # ── 검증: τ 는 여기서 고른다. test 에서 고르면 누수다 ──
        ev = evaluate(model, va, dev, amp_dtype)
        tau = ev.best_tau()
        m = ev.compute(tau)
        iou = m["mask"]["iou"]
        sched.step(iou)
        lr = opt.param_groups[0]["lr"]
        dt = time.time() - t0

        print(f"\nep{ep:03d}  loss {run['loss']:.4f}  "
              f"[water {run['l_water']:.4f} | index {run['l_index']:.5f}]  ({dt:.1f}s)")
        print(format_report(m, f"val (τ={tau:.2f})"))

        if ep == start_ep:      # 수식 베이스라인은 한 번만. 무결성 점검도 겸한다.
            f = ev.formula()
            print(f"── 수식 초안 베이스라인:  IoU {f['mask']['iou']:.4f}  "
                  f"지운 곳 FP율 {f['erased_fp_rate']:.3f} (기대 1.0)  "
                  f"살린 곳 Recall {f['restored_recall']:.3f} (기대 0.0)")

        idx_all = m["index_all"]
        with open(log_path, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([
                ep, f"{run['loss']:.5f}", f"{run['l_water']:.5f}", f"{run['l_index']:.6f}",
                f"{tau:.2f}", f"{iou:.5f}", f"{m['mask']['dice']:.5f}",
                f"{m['mask']['precision']:.5f}", f"{m['mask']['recall']:.5f}",
                f"{m['erased_fp_rate']:.5f}", f"{m['restored_recall']:.5f}",
                f"{idx_all['r2']:.5f}", f"{idx_all['mae']:.5f}", f"{lr:.2e}", f"{dt:.1f}"])

        # ── 체크포인트 (best 를 갱신한 '뒤에' 딕셔너리를 만든다 — 레거시는 여기서 한 스텝 뒤처졌다) ──
        improved = iou > best_iou
        if improved:
            best_iou, bad = iou, 0
        else:
            bad += 1

        ck = {"model": model.state_dict(), "opt": opt.state_dict(), "epoch": ep,
              "best": best_iou, "arch": a.model, "base": a.base, "variant": a.variant,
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

        # ── 하드 네거티브 채굴: 모델 자신의 오답에서. 학습셋에서만. ──
        if a.mine_every and ep % a.mine_every == 0:
            hard_pools = mine_hard_negatives(model, tr_f, stats, dev, amp_dtype, rng,
                                             a.mine_files, a.mine_per_file, a.mine_thr)
            tr_ds.set_hard_negatives(hard_pools)
            tot = sum(len(v) for v in hard_pools.values())
            print(f"  하드 네거티브 {tot:,}점 / {len(hard_pools)}파일 → 다음 에폭 샘플링 풀")

    print(f"\nbest val IoU {best_iou:.4f} → {os.path.join(a.out, 'best.pt')}")
    print("※ test 날짜는 scripts/infer.py 또는 별도 평가에서 '마지막에 한 번만' 연다.")


if __name__ == "__main__":
    main()
