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

    def __init__(self, root, split, size=512, channels=6, pos_ratio=0.5, train=True,
                 labels="y.u8", photo_aug=0.0):
        self.idx = json.load(open(os.path.join(root, "index.json"), encoding="utf-8"))
        n, c, h, w = (self.idx["shape"][k] for k in ("n", "c", "h", "w"))
        self.root = root
        # 라벨 파일을 바꿔 끼울 수 있다 — 임계 4벌 비교(y_p95/p90/p85/p80.u8)용.
        # x.f16 은 그대로 공유하므로 55GB 를 다시 만들거나 보내지 않는다.
        self.labels = labels
        lp = os.path.join(root, labels)
        if not os.path.exists(lp):
            raise FileNotFoundError(f"라벨 파일이 없다: {lp}\n"
                                    f"  4벌 만들기 = python src/scripts/make_threshold_variants.py")
        # memmap 은 여기서 열지 않는다. Windows 의 DataLoader 는 워커를 spawn 으로 띄우면서
        # Dataset 을 pickle 하는데, 열린 memmap 은 pickle 이 안 돼 OSError(22) 로 죽는다.
        # (Linux 는 fork 라 문제가 안 드러난다 — 서버에서만 되고 로컬에서 안 되는 함정)
        self.x = self.y = None
        self.rows = [r for r in self.idx["frames"] if r["split"] == split]
        self.size, self.channels, self.pos_ratio, self.train = size, channels, pos_ratio, train
        self.photo_aug = float(photo_aug)
        self.hw = (h, w)
        self.c_store = c        # 파일에 실제로 저장된 채널 수 (프레임=5 / 타일=7)

        # 미리 잰 프레임별 밴드 평균·표준편차. 있으면 **크롭 영역만** 읽는다.
        #   프레임 전체 10.6MB 를 읽어 512 크롭(2.6MB)만 쓰는 게 병목이었다.
        #   만들기 =  python src/scripts/make_dataset.py --stats
        sp = os.path.join(root, "stats.f32")
        self.stats = np.load(sp) if os.path.exists(sp) else None
        if self.stats is None and self.idx.get("kind") == "tiles":
            # 타일 데이터셋은 make_tiles.py 가 이미 **장면별**로 정규화해 놨고,
            # stats.f32(평균0·표준편차1)로 여기서의 재표준화를 끄게 되어 있다.
            # 그게 없으면 아래 느린 경로가 **타일별**로 다시 표준화해 장면 상대 정보를
            # 조용히 지워버린다 — 오류 없이 틀린 학습이 되므로 여기서 막는다.
            raise FileNotFoundError(
                f"타일 데이터셋인데 stats.f32 가 없다: {sp}\n"
                f"  make_tiles.py 로 다시 만들 것 (타일별 재표준화는 장면 상대 라벨과 어긋난다)")
        if self.stats is not None and self.stats.shape[0] != n:
            msg = (f"stats.f32 행수({self.stats.shape[0]}) != 프레임 수({n}) — "
                   f"낡은 파일이다: {sp}")
            if self.idx.get("kind") == "tiles":
                # ★ 타일에서는 치명적이다. stats 를 버리고 넘어가면 느린 경로가
                #   **타일별로 다시 표준화**해 장면 상대 정보를 지운다.
                #   실제로 그렇게 학습된 모델이 추론에서 무너졌다(2026-08-10):
                #   저장값 p50 +0.45·표준 0.42 → 모델이 본 값 p50 −1.10·표준 4.64.
                #   경고만 찍고 통과시켰던 게 원인이라 여기서 **중단**한다.
                raise RuntimeError(
                    msg + "\n  타일 데이터셋은 장면별 정규화가 이미 끝나 있어 재표준화하면 안 된다.\n"
                          "  make_tiles.py 를 --force 로 다시 돌려 stats.f32 를 맞출 것.")
            print(f"[경고] {msg} — 무시하고 전체를 읽는다")
            self.stats = None

    def _open(self):
        """워커 프로세스 안에서 처음 쓸 때 연다."""
        if self.x is None:
            self.x = np.load(os.path.join(self.root, "x.f16"), mmap_mode="r")
            self.y = np.load(os.path.join(self.root, self.labels), mmap_mode="r")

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
        self._open()
        r = self.rows[i]
        j = r["i"]
        y = np.asarray(self.y[j])          # 라벨은 1MB 라 통째로 읽어도 싸다 (양성 위치 탐색에 필요)
        y0, x0 = self._box(y)
        s = self.size

        if self.stats is not None:
            # 빠른 길 — 크롭 영역만 디스크에서 읽는다 (10.6MB → 2.6MB)
            x = np.asarray(self.x[j, :, y0:y0 + s, x0:x0 + s], dtype=np.float32)
            mu = self.stats[j, :, 0][:, None, None]
            sd = self.stats[j, :, 1][:, None, None] + 1e-6
        else:
            # 느린 길 — stats.f32 가 없으면 예전처럼 전체를 읽어 그 자리에서 잰다
            xf = np.asarray(self.x[j], dtype=np.float32)
            v = y != IGNORE
            if not v.any():
                v = np.ones_like(y, bool)
            mu = xf[:, v].mean(1)[:, None, None]
            sd = xf[:, v].std(1)[:, None, None] + 1e-6
            x = xf[:, y0:y0 + s, x0:x0 + s]

        xs = (x - mu) / sd                 # 밴드만 프레임별 표준화 (촬영일 드리프트 흡수)

        if self.channels < self.c_store:
            # 저장 채널이 더 많으면 앞에서부터 쓴다 (타일 7ch → 6ch/5ch 비교군)
            xs = xs[:self.channels]
        elif self.channels > self.c_store:
            # 저장 채널이 모자라면 NDCI 를 즉석 계산해 채운다 (5밴드 프레임 데이터셋 경로).
            # ★ 여기 x 는 **원본 반사율**이어야 한다. 타일 데이터셋(이미 정규화됨)에서는
            #   c_store=7 이라 이 가지로 들어오지 않는다.
            # NDCI 는 표준화하지 않는다 (0 이 물리적 기준).
            red, rededge = x[2], x[3]
            den = rededge + red
            ndci = np.zeros_like(den)
            m = np.abs(den) > 1e-9
            ndci[m] = (rededge[m] - red[m]) / den[m]
            xs = np.concatenate([xs, np.clip(ndci, -1, 1)[None]], 0)

        xc, yc = xs, y[y0:y0 + s, x0:x0 + s]
        if xc.shape[1] != s or xc.shape[2] != s:
            ph, pw = s - xc.shape[1], s - xc.shape[2]
            xc = np.pad(xc, ((0, 0), (0, ph), (0, pw)))
            yc = np.pad(yc, ((0, ph), (0, pw)), constant_values=IGNORE)

        if self.train:                     # 기하 증강 — 뒤집기·회전
            if random.random() < 0.5:
                xc, yc = xc[:, :, ::-1], yc[:, ::-1]
            if random.random() < 0.5:
                xc, yc = xc[:, ::-1], yc[::-1]
            k = random.randrange(4)
            if k:
                xc, yc = np.rot90(xc, k, (1, 2)), np.rot90(yc, k)

        # ── 광도 증강 (--photo-aug, 기본 0 = 끔) ─────────────────────────────
        # 왜 필요한가 (2026-08-11 실측): 우리 ODM 정사영상은 **프레임마다 방사 보정이
        # 어긋나** 모자이크 이음매에서 밝기가 튄다(|∇NDCI| 꼬리비 7.8배 vs All.tif 4.4배).
        # 광도 증강이 없으면 모델이 그 **촬영일 고유의 프레임 색깔**을 외운다 —
        # 실제로 ODM 학습에서 학습손실은 내려가는데 val IoU 가 0.19→0.06 으로 무너졌다.
        # 밴드 채널에 타일마다 gain·offset 을 줘 절대 수준에 기대지 못하게 한다.
        #
        # ⚠ 지수 채널(NDCI·NDWI)은 절대 수준이 라벨의 절대 하한(>=10)과 결부돼 있으므로
        #   같은 세기로 흔들면 그 정보를 지운다 — 1/5 세기로만 흔든다.
        if self.train and self.photo_aug > 0:
            p, nb = self.photo_aug, min(5, xc.shape[0])
            xc = np.array(xc, np.float32, copy=True)
            xc[:nb] *= (1.0 + np.random.uniform(-p, p, (nb, 1, 1))).astype(np.float32)
            xc[:nb] += np.random.uniform(-p, p, (nb, 1, 1)).astype(np.float32)
            if xc.shape[0] > 5:
                q = p * 0.2
                xc[5:] = np.clip(
                    xc[5:] + np.random.uniform(-q, q, (xc.shape[0] - 5, 1, 1)).astype(np.float32),
                    -1.0, 1.0)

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
    ap.add_argument("--labels", default="y.u8",
                    help="라벨 파일 (임계 4벌 비교: y_p95.u8 / y_p90.u8 / y_p85.u8 / y_p80.u8)")
    ap.add_argument("--channels", type=int, default=6,
                    help="프레임 데이터셋(저장 5ch) = 5 또는 6(+NDCI) · "
                         "타일 데이터셋(저장 7ch) = 7(5밴드+NDCI+NDWI) / 6 / 5")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--bs", type=int, default=16, help="A10 24GB 기준 16~32")
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--size", type=int, default=512)
    ap.add_argument("--encoder", default="resnet34")
    ap.add_argument("--attention", default="", choices=["", "scse"],
                    help="scse = Attention U-Net (디코더 주의집중). 기본은 없음(=기존 재현)")
    ap.add_argument("--pretrained", default="imagenet", help="none 이면 scratch")
    ap.add_argument("--workers", type=int, default=8, help="UBAI 는 28코어 배정")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--photo-aug", dest="photo_aug", type=float, default=0.0,
                    help="광도 증강 세기 (0=끔 · 0.15 권장). 타일마다 밴드에 gain·offset 을 줘 "
                         "모자이크 이음매의 프레임별 밝기 차이를 외우지 못하게 한다. "
                         "우리 ODM 정사영상처럼 프레임 간 방사가 어긋난 소스에 쓴다")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--smoke", type=int, default=0,
                    help="배치 N개만 돌려 학습 경로를 검증한다 (서버 첫 실행 전 확인용)")
    a = ap.parse_args()

    torch.manual_seed(a.seed); np.random.seed(a.seed); random.seed(a.seed)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    tr = AlgaeSet(a.data, "train", a.size, a.channels, train=True, labels=a.labels,
                  photo_aug=a.photo_aug)
    va = AlgaeSet(a.data, "val", a.size, a.channels, train=False, labels=a.labels)
    sp = tr.idx["split_dates"]
    print(f"데이터  {a.data}")
    print(f"        train {len(tr):,} · val {len(va):,} 프레임")
    print(f"        train {len(sp['train'])}일 · val {sp['val']} · test {sp['test']} (test 는 열지 않는다)")
    names = tr.idx.get("channels")          # 타일 데이터셋은 채널 이름을 index.json 에 적어둔다
    print(f"입력    {a.channels}채널 " + (str(names[:a.channels]) if names else
          ("(5밴드 + NDCI)" if a.channels == 6 else "(5밴드만)")))
    print(f"장치    {dev} " + (torch.cuda.get_device_name(0) if dev.type == "cuda" else ""))

    import segmentation_models_pytorch as smp
    # decoder_attention_type="scse" = Attention U-Net (공간·채널 Squeeze-and-Excitation).
    #   디코더 각 단계에서 "어디를 볼지"를 학습한다. 녹조처럼 화면의 일부만 양성이고
    #   물가 혼합 화소가 오탐을 만드는 문제에서 도움이 될 수 있는 구조다.
    #   파라미터는 몇 % 만 늘고 학습 절차는 그대로다.
    model = smp.Unet(encoder_name=a.encoder,
                     encoder_weights=None if a.pretrained == "none" else a.pretrained,
                     decoder_attention_type=(a.attention or None),
                     in_channels=a.channels, classes=1).to(dev)
    print(f"모델    smp.Unet({a.encoder}, {a.pretrained}"
          f"{', attn=' + a.attention if a.attention else ''}) "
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
            tot += loss.detach().item() * xb.size(0); n += xb.size(0)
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
