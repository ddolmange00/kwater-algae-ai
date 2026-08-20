# -*- coding: utf-8 -*-
"""학습 결과 그림 생성 (docs/DESIGN.md §5·§11).

    python v3/learn/result_figs.py --data <DATA> --runs runs --out figs \
        --val-dates 20220920 20230910

만드는 것 (figs/):
    curves.png        에폭별 val IoU · 학습 손실
    per_date.csv      모델 × 날짜 성능 표
    predictions.png   RGB | 정답 | UNet | AttUNet   (캡처별 행)
    errors.png        RGB | UNet 오차 | AttUNet 오차 (과검출/미검출 색분리)

그림 안 글자는 영문 — 클러스터에 한글 폰트가 없으면 네모로 깨진다.
"""
import argparse
import csv
import glob
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
from matplotlib.patches import Patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from v3.learn.model import get_model

IGNORE = 255
SURFACE, INK, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e8e7e3"
COLOR = {"unet": "#2a78d6", "attunet": "#eb6834"}      # 검증된 카테고리 1·2 슬롯
FP_C, FN_C = "#eb6834", "#2a78d6"                       # 과검출 / 미검출
TP_C = "#d9d8d4"                                        # 맞춘 곳은 무채색 (색각이상 대비)
# 마스크 오버레이는 자연색에 없는 마젠타로. 녹조를 초록으로 칠하면 육상 식생과 구분이 안 된다.
MASK_C = "#e87ba4"
NAME = {"unet": "UNet", "attunet": "Attention UNet"}


def hex2rgb(h):
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255.0


# ─────────────────────────── 모델 ───────────────────────────
def load_run(runs, arch, dev):
    ck = torch.load(os.path.join(runs, arch, "best.pt"), map_location=dev, weights_only=False)
    m = get_model(ck.get("arch", arch), 5, ck.get("base", 32)).to(dev).eval()
    m.load_state_dict(ck["model"])
    mean = np.asarray(ck["mean"], np.float32).reshape(5, 1, 1)
    std = np.maximum(np.asarray(ck["std"], np.float32), 1e-6).reshape(5, 1, 1)
    return m, mean, std, float(ck.get("tau", 0.5)), ck


@torch.no_grad()
def predict(model, x, mean, std, dev):
    t = torch.from_numpy(np.ascontiguousarray((x - mean) / std)).float()[None].to(dev)
    with torch.autocast(dev, dtype=torch.bfloat16, enabled=(dev == "cuda")):
        logit = model(t)
    return torch.sigmoid(logit.float())[0, 0].cpu().numpy()


def load_capture(stem):
    x = np.load(stem + "_x.npy").astype(np.float32)
    lab = np.load(stem + "_label.npy")
    val = np.load(stem + "_valid.npy").astype(bool)
    return x, lab, val & (lab != IGNORE)


def rgb_of(x, lo=2, hi=98):
    # 밴드별 반사율 크기가 크게 다르다(Green ≈ 0.73, Red ≈ 0.07). 한 번에 스트레치하면
    # Green 이 전부 먹어 화면이 온통 초록이 된다 → 채널마다 따로 스트레치한다.
    out = []
    for c in (x[2], x[1], x[0]):                    # Red, Green, Blue
        a, b = np.percentile(c, lo), np.percentile(c, hi)
        out.append(np.clip((c - a) / max(b - a, 1e-6), 0, 1))
    return np.stack(out, -1)


def stats(pred, gt, m):
    tp = int((pred & gt & m).sum()); fp = int((pred & ~gt & m).sum())
    fn = int((~pred & gt & m).sum())
    iou = tp / max(tp + fp + fn, 1)
    return dict(tp=tp, fp=fp, fn=fn, iou=iou,
                precision=tp / max(tp + fp, 1), recall=tp / max(tp + fn, 1))


# ─────────────────────────── 그림 ───────────────────────────
def style(ax):
    ax.grid(True, color=GRID, lw=0.8); ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#d9d8d4")
    ax.tick_params(colors=MUTED, labelsize=9)


def fig_curves(runs, archs, out):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), facecolor=SURFACE)
    for ax in axes:
        ax.set_facecolor(SURFACE)
    for a in archs:
        p = os.path.join(runs, a, "metrics.csv")
        if not os.path.exists(p):
            continue
        rows = list(csv.DictReader(open(p, encoding="utf-8")))
        ep = [int(r["epoch"]) for r in rows]
        iou = [float(r["val_iou"]) for r in rows]
        loss = [float(r["train_loss"]) for r in rows]
        bi = int(np.argmax(iou))
        axes[0].plot(ep, iou, lw=2, color=COLOR[a], label=NAME[a], solid_capstyle="round")
        axes[0].plot(ep[bi], iou[bi], "o", ms=8, color=COLOR[a], mec=SURFACE, mew=2)
        axes[0].annotate("%s  %.3f" % (NAME[a], iou[bi]), (ep[bi], iou[bi]),
                         textcoords="offset points", xytext=(6, 4), color=COLOR[a], fontsize=9)
        axes[1].plot(ep, loss, lw=2, color=COLOR[a], label=NAME[a], solid_capstyle="round")
    axes[0].set_title("Validation IoU", color=INK, fontsize=12, pad=10, loc="left")
    axes[1].set_title("Training loss", color=INK, fontsize=12, pad=10, loc="left")
    for ax, yl in zip(axes, ["val IoU", "loss"]):
        ax.set_xlabel("epoch", color=MUTED, fontsize=10)
        ax.set_ylabel(yl, color=MUTED, fontsize=10)
        ax.legend(frameon=False, labelcolor=MUTED, fontsize=9)
        style(ax)
    fig.tight_layout()
    p = os.path.join(out, "curves.png")
    fig.savefig(p, dpi=150, facecolor=SURFACE); plt.close(fig)
    return p


def overlay(rgb, mask, color, alpha=0.55):
    img = rgb.copy()
    img[mask] = (1 - alpha) * img[mask] + alpha * hex2rgb(color)
    return img


def error_img(rgb, pred, gt, m):
    # 배경은 흑백으로 깔아 색이 오차만 뜻하도록 한다.
    g = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    img = np.stack([g, g, g], -1) * 0.45 + 0.55
    img[(pred & gt) & m] = hex2rgb(TP_C)
    img[(pred & ~gt) & m] = hex2rgb(FP_C)
    img[(~pred & gt) & m] = hex2rgb(FN_C)
    return img


def panels(fig, axes, row, images, titles, first_row):
    for j, (im, t) in enumerate(zip(images, titles)):
        ax = axes[row, j]
        ax.imshow(im); ax.set_xticks([]); ax.set_yticks([])
        for s in ax.spines.values():
            s.set_color("#d9d8d4")
        if first_row:
            ax.set_title(t, color=INK, fontsize=11, pad=8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--out", default="figs")
    ap.add_argument("--val-dates", nargs="+", required=True)
    ap.add_argument("--archs", nargs="+", default=["unet", "attunet"])
    ap.add_argument("--scan", type=int, default=20, help="날짜당 훑어볼 캡처 수")
    ap.add_argument("--show", type=int, default=2, help="날짜당 그릴 캡처 수(대표+최악)")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    archs = [x for x in a.archs if os.path.exists(os.path.join(a.runs, x, "best.pt"))]
    if not archs:
        raise SystemExit("best.pt 를 찾을 수 없다: %s" % a.runs)
    print("device:", dev, "| archs:", archs)

    print("→ curves.png")
    print("  ", fig_curves(a.runs, archs, a.out))

    models = {x: load_run(a.runs, x, dev) for x in archs}
    for x in archs:
        _, _, _, tau, ck = models[x]
        print("  %-8s best ep%d  IoU %.4f  tau %.2f" % (x, ck["epoch"], ck["best"], tau))

    # ── 날짜별 성능 + 그릴 캡처 고르기 ────────────────────────
    rows, picks = [], []
    for d in a.val_dates:
        files = sorted(glob.glob(os.path.join(a.data, d, "IMG_*_x.npy")))
        sel = files[:: max(1, len(files) // a.scan)][:a.scan]
        acc = {x: dict(tp=0, fp=0, fn=0) for x in archs}
        per_cap = []
        for f in sel:
            stem = f[:-6]
            x, lab, m = load_capture(stem)
            gt = (lab == 1)
            s = {}
            for arch in archs:
                mod, mean, std, tau, _ = models[arch]
                pred = predict(mod, x, mean, std, dev) > tau
                st = stats(pred, gt, m)
                s[arch] = st
                for k in ("tp", "fp", "fn"):
                    acc[arch][k] += st[k]
            per_cap.append((stem, gt[m].mean() if m.any() else 0.0, s))
        for arch in archs:
            t, fp, fn = acc[arch]["tp"], acc[arch]["fp"], acc[arch]["fn"]
            rows.append(dict(date=d, arch=arch, captures=len(sel),
                             iou=t / max(t + fp + fn, 1),
                             precision=t / max(t + fp, 1), recall=t / max(t + fn, 1),
                             fp_px=fp, fn_px=fn))
        ref = archs[0]
        by_algae = sorted(per_cap, key=lambda r: r[1])
        typical = by_algae[len(by_algae) // 2][0]                       # 녹조량 중앙값
        worst = min(per_cap, key=lambda r: r[2][ref]["iou"])[0]         # 첫 모델 기준 최악
        picks += [(d, "typical", typical), (d, "worst", worst)][:a.show]

    with open(os.path.join(a.out, "per_date.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print("→ per_date.csv")
    print("  %-10s %-9s %7s %9s %7s" % ("date", "arch", "IoU", "precision", "recall"))
    for r in rows:
        print("  %-10s %-9s %7.4f %9.4f %7.4f" % (r["date"], r["arch"], r["iou"],
                                                  r["precision"], r["recall"]))

    # ── 예측 비교 그림 ────────────────────────────────────────
    ncol = 2 + len(archs)
    fig, axes = plt.subplots(len(picks), ncol, figsize=(3.6 * ncol, 3.0 * len(picks)),
                             facecolor=SURFACE, squeeze=False)
    fig2, axes2 = plt.subplots(len(picks), 1 + len(archs),
                               figsize=(3.6 * (1 + len(archs)), 3.0 * len(picks)),
                               facecolor=SURFACE, squeeze=False)
    for i, (d, kind, stem) in enumerate(picks):
        x, lab, m = load_capture(stem)
        gt = (lab == 1)
        rgb = rgb_of(x)
        ims, tts = [rgb, overlay(rgb, gt, MASK_C)], ["RGB", "ground truth"]
        ims2, tts2 = [rgb], ["RGB"]
        for arch in archs:
            mod, mean, std, tau, _ = models[arch]
            pred = predict(mod, x, mean, std, dev) > tau
            st = stats(pred, gt, m)
            ims.append(overlay(rgb, pred, MASK_C))
            tts.append("%s  IoU %.3f" % (NAME[arch], st["iou"]))
            ims2.append(error_img(rgb, pred, gt, m))
            tts2.append("%s  FP %.2f%% / FN %.2f%%"
                        % (NAME[arch], 100 * st["fp"] / max(m.sum(), 1),
                           100 * st["fn"] / max(m.sum(), 1)))
        panels(fig, axes, i, ims, tts, i == 0)
        panels(fig2, axes2, i, ims2, tts2, i == 0)
        axes[i, 0].set_ylabel("%s\n(%s)" % (d, kind), color=MUTED, fontsize=10)
        axes2[i, 0].set_ylabel("%s\n(%s)" % (d, kind), color=MUTED, fontsize=10)

    fig.suptitle("Predictions — algae overlay", color=INK, fontsize=13, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    p1 = os.path.join(a.out, "predictions.png")
    fig.savefig(p1, dpi=140, facecolor=SURFACE); plt.close(fig)

    fig2.legend(handles=[Patch(facecolor=TP_C, label="correct"),
                         Patch(facecolor=FP_C, label="false positive (over-detect)"),
                         Patch(facecolor=FN_C, label="false negative (missed)")],
                loc="upper right", frameon=False, fontsize=9, labelcolor=MUTED, ncol=3)
    fig2.suptitle("Error maps", color=INK, fontsize=13, x=0.01, ha="left")
    fig2.tight_layout(rect=(0, 0, 1, 0.95))
    p2 = os.path.join(a.out, "errors.png")
    fig2.savefig(p2, dpi=140, facecolor=SURFACE); plt.close(fig2)
    print("→ %s\n→ %s" % (p1, p2))


if __name__ == "__main__":
    main()
