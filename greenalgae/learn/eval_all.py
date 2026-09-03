# -*- coding: utf-8 -*-
"""전수 평가: 모든 캡처에 두 모델을 돌려 캡처별 지표 + 분포 그림 + 리포트 이미지 생성.

    python greenalgae/learn/eval_all.py --data ./dataset --runs runs --out report
    python greenalgae/learn/eval_all.py ... --splits val test train     # train 까지 전수
    python greenalgae/learn/eval_all.py ... --no-images                 # CSV·그림만 (이미지 생략)

산출 (out/):
    metrics_per_capture.csv   캡처×모델별 IoU·정밀도·재현율·FP/FN
    tau_sweep.csv             val 에서 τ 0.05~0.95 스윕 (모델별)
    figs/iou_hist.png         IoU 분포 히스토그램
    figs/iou_by_date.png      날짜별 박스플롯
    figs/pr_scatter.png       정밀도-재현율 산점도 (캡처당 점 1개)
    figs/model_scatter.png    캡처별 UNet vs AttUNet IoU 산점도
    figs/tau_sweep.png        τ 스윕 곡선
    full/<date>_<cap>.jpg     6패널 합성 (RGB·GT·예측2·오차2)
    thumb/<date>_<cap>.jpg    3패널 썸네일 (리포트 그리드용)

val/test 날짜는 체크포인트에 기록된 것을 쓴다. 그림 글자는 영문(폰트 문제 회피).
"""
import argparse
import csv
import glob
import os
import sys
import time

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from greenalgae.detect.model import get_model

IGNORE = 255
SURFACE, INK, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e8e7e3"
COLOR = {"unet": "#2a78d6", "attunet": "#eb6834"}       # 검증된 카테고리 1·2 슬롯
NAME = {"unet": "UNet", "attunet": "Attention UNet"}
FP_C, FN_C, TP_C = "#eb6834", "#2a78d6", "#d9d8d4"
TIE_C = "#6e6e69"        # 모델 대결 산점도의 무승부 (무채색, 대비 4.99:1)
MASK_C = "#e87ba4"                                       # 자연색에 없는 마젠타
EDGE_C = "#d55181"       # 예측 경계 윤곽선 (진한 마젠타)
LAND_DIM = 0.35          # 예측 패널에서 육지를 어둡게 (물 위만 밝게 남긴다)
N_BINS = 512                                             # τ 스윕용 확률 히스토그램


def hex2rgb(h):
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255.0


def load_run(runs, arch, dev):
    ck = torch.load(os.path.join(runs, arch, "best.pt"), map_location=dev, weights_only=False)
    m = get_model(ck.get("arch", arch), 5, ck.get("base", 32)).to(dev).eval()
    m.load_state_dict(ck["model"])
    mean = np.asarray(ck["mean"], np.float32).reshape(5, 1, 1)
    std = np.maximum(np.asarray(ck["std"], np.float32), 1e-6).reshape(5, 1, 1)
    return dict(model=m, mean=mean, std=std, tau=float(ck.get("tau", 0.5)),
                val=list(ck.get("val_dates", [])), test=list(ck.get("test_dates", [])))


@torch.no_grad()
def predict(run, x, dev):
    t = torch.from_numpy(np.ascontiguousarray((x - run["mean"]) / run["std"])).float()[None].to(dev)
    # fp16 은 일부 캡처에서 오버플로로 NaN 을 낸다 → 학습과 같은 bf16 (Ampere 이상)
    amp = torch.bfloat16 if (dev == "cuda" and torch.cuda.is_bf16_supported()) else torch.float32
    with torch.autocast(dev, dtype=amp, enabled=(dev == "cuda")):
        logit = run["model"](t)
    prob = torch.sigmoid(logit.float())[0, 0].cpu().numpy()
    return np.nan_to_num(prob, nan=0.0, posinf=1.0, neginf=0.0)


def rgb_of(x, lo=2, hi=98):
    out = []
    for c in (x[2], x[1], x[0]):                 # 채널별 스트레치 (한꺼번에 하면 온통 초록)
        a, b = np.percentile(c, lo), np.percentile(c, hi)
        out.append(np.clip((c - a) / max(b - a, 1e-6), 0, 1))
    return np.stack(out, -1)


def overlay(rgb, mask, color, alpha=0.55):
    img = rgb.copy()
    img[mask] = (1 - alpha) * img[mask] + alpha * hex2rgb(color)
    return img


def land_of(x):
    """NDWI(G−NIR)/(G+NIR) ≤ 0 → 육지. 전처리·라벨링과 같은 규칙."""
    g, nir = x[1].astype(np.float32), x[4].astype(np.float32)
    den = g + nir
    ndwi = np.where(np.abs(den) > 1e-9, (g - nir) / den, 0.0)
    return ndwi <= 0.0


def mask_panel(rgb, land, mask):
    """육지는 어둡게, 물은 밝게 깐 위에 마스크를 채움+윤곽선으로 표시.
    어두운(육지) 영역 위의 마젠타 = 육지를 녹조로 오인한 곳 — 즉시 눈에 띈다."""
    img = rgb.copy()
    img[land] *= LAND_DIM
    img[mask] = (1 - 0.45) * img[mask] + 0.45 * hex2rgb(MASK_C)
    edge = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_GRADIENT,
                            np.ones((3, 3), np.uint8)).astype(bool)
    img[edge] = hex2rgb(EDGE_C)
    return img


def error_img(rgb, pred, gt, m):
    g = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    img = np.stack([g, g, g], -1) * 0.45 + 0.55
    img[(pred & gt) & m] = hex2rgb(TP_C)
    img[(pred & ~gt) & m] = hex2rgb(FP_C)
    img[(~pred & gt) & m] = hex2rgb(FN_C)
    return img


def label_panel(img8, text):
    cv2.rectangle(img8, (0, 0), (8 + 11 * len(text), 26), (252, 252, 251), -1)
    cv2.putText(img8, text, (5, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (11, 11, 11), 1, cv2.LINE_AA)
    return img8


def to8(img, w):
    h = int(img.shape[0] * w / img.shape[1])
    out = cv2.resize((np.clip(img, 0, 1) * 255).astype(np.uint8), (w, h))
    return cv2.cvtColor(out, cv2.COLOR_RGB2BGR)


def save_jpgs(out, date, cap, rgb, land, gt, m, preds, stats):
    panels = [label_panel(to8(rgb, 600), "RGB"),
              label_panel(to8(mask_panel(rgb, land, gt), 600),
                          "ground truth (land dimmed)")]
    errs = []
    for a in preds:
        panels.append(label_panel(
            to8(mask_panel(rgb, land, preds[a]), 600),
            "%s IoU %.3f | on-land %.1f%%"
            % (NAME[a], stats[a]["iou"], 100 * stats[a]["pred_on_land"])))
        errs.append(label_panel(to8(error_img(rgb, preds[a], gt, m), 600),
                                "%s err (FP orange / FN blue)" % NAME[a]))
    row1 = cv2.hconcat(panels[:2] + [panels[2]])
    row2 = cv2.hconcat([panels[3]] + errs)
    full = cv2.vconcat([row1, row2])
    cv2.imwrite(os.path.join(out, "full", f"{date}_{cap}.jpg"), full,
                [cv2.IMWRITE_JPEG_QUALITY, 85])
    thumb = cv2.hconcat([to8(mask_panel(rgb, land, preds[a]), 220) for a in preds] +
                        [to8(error_img(rgb, preds[list(preds)[-1]], gt, m), 220)])
    cv2.imwrite(os.path.join(out, "thumb", f"{date}_{cap}.jpg"), thumb,
                [cv2.IMWRITE_JPEG_QUALITY, 70])


def style(ax):
    ax.grid(True, color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#d9d8d4")
    ax.tick_params(colors=MUTED, labelsize=9)


def new_fig(w=8, h=4.5):
    fig, ax = plt.subplots(figsize=(w, h), facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    return fig, ax


def make_figs(rows, sweep, out, archs):
    fg = os.path.join(out, "figs")
    os.makedirs(fg, exist_ok=True)

    # IoU 히스토그램
    fig, ax = new_fig()
    for a in archs:
        v = [r["iou"] for r in rows if r["arch"] == a]
        ax.hist(v, bins=40, range=(0, 1), histtype="step", lw=2,
                color=COLOR[a], label="%s  (median %.3f)" % (NAME[a], np.median(v)))
    ax.set_xlabel("per-capture IoU", color=MUTED)
    ax.set_ylabel("captures", color=MUTED)
    ax.set_title("IoU distribution over all captures", color=INK, loc="left", pad=10)
    ax.legend(frameon=False, labelcolor=MUTED, fontsize=9)
    style(ax)
    fig.tight_layout(); fig.savefig(os.path.join(fg, "iou_hist.png"), dpi=150, facecolor=SURFACE)
    plt.close(fig)

    # 날짜별 박스플롯 (split 라벨 포함)
    dates = sorted({r["date"] for r in rows})
    fig, ax = new_fig(max(8, 0.9 * len(dates) * len(archs)), 4.5)
    pos, ticks, labels = 0, [], []
    for d in dates:
        for j, a in enumerate(archs):
            v = [r["iou"] for r in rows if r["date"] == d and r["arch"] == a]
            if not v:
                continue
            bp = ax.boxplot([v], positions=[pos + j * 0.38], widths=0.32,
                            patch_artist=True, showfliers=False)
            for el in ("boxes",):
                bp[el][0].set(facecolor=COLOR[a] + "55", edgecolor=COLOR[a], lw=1.5)
            for el in ("medians", "whiskers", "caps"):
                for it in bp[el]:
                    it.set(color=COLOR[a], lw=1.5)
        sp = next(r["split"] for r in rows if r["date"] == d)
        ticks.append(pos + 0.19)
        labels.append("%s\n(%s)" % (d, sp))
        pos += 1.2
    ax.set_xticks(ticks); ax.set_xticklabels(labels, fontsize=8, color=MUTED)
    ax.set_ylabel("IoU", color=MUTED)
    ax.set_title("Per-date IoU  (left blue: UNet · right orange: Attention UNet)",
                 color=INK, loc="left", pad=10)
    style(ax)
    fig.tight_layout(); fig.savefig(os.path.join(fg, "iou_by_date.png"), dpi=150, facecolor=SURFACE)
    plt.close(fig)

    # 정밀도-재현율 산점도
    fig, ax = new_fig(6.5, 6)
    for a in archs:
        rr = [r for r in rows if r["arch"] == a]
        ax.scatter([r["recall"] for r in rr], [r["precision"] for r in rr],
                   s=12, alpha=0.45, color=COLOR[a], label=NAME[a], edgecolors="none")
    ax.set_xlabel("recall", color=MUTED); ax.set_ylabel("precision", color=MUTED)
    ax.set_xlim(0, 1.02); ax.set_ylim(0, 1.02)
    ax.set_title("Precision vs recall (one dot per capture)", color=INK, loc="left", pad=10)
    ax.legend(frameon=False, labelcolor=MUTED, fontsize=9, loc="lower left")
    style(ax)
    fig.tight_layout(); fig.savefig(os.path.join(fg, "pr_scatter.png"), dpi=150, facecolor=SURFACE)
    plt.close(fig)

    # UNet vs AttUNet 캡처별 산점도 — 승자별로 색을 나눠 어느 모델이 이겼는지 보이게 한다
    if len(archs) == 2:
        a0, a1 = archs
        by_cap = {}
        for r in rows:
            by_cap.setdefault((r["date"], r["capture"]), {})[r["arch"]] = r["iou"]
        pairs = [(v[a0], v[a1]) for v in by_cap.values() if len(v) == 2]
        xs = np.array([p[0] for p in pairs])
        ys = np.array([p[1] for p in pairs])
        d = ys - xs
        TIE = 0.01                                  # 이 이하 차이는 무승부로 본다
        grp = [(np.abs(d) <= TIE, TIE_C, "tie (diff <= %.2f)" % TIE),
               (d < -TIE, COLOR[a0], "%s wins" % NAME[a0]),
               (d > TIE, COLOR[a1], "%s wins" % NAME[a1])]
        fig, ax = new_fig(6.8, 6.3)
        ax.fill_between([0, 1], [0, 1], [1, 1], color=COLOR[a1], alpha=0.045, lw=0)
        ax.fill_between([0, 1], [0, 0], [0, 1], color=COLOR[a0], alpha=0.045, lw=0)
        ax.plot([0, 1], [0, 1], color="#b9b8b4", lw=1.2, zorder=2)
        for m, c, lab in grp:
            ax.scatter(xs[m], ys[m], s=16, alpha=0.6, color=c, edgecolors="none",
                       zorder=3, label="%s  (n=%d)" % (lab, int(m.sum())))
        ax.text(0.04, 0.93, "%s better" % NAME[a1], color=COLOR[a1], fontsize=11.5,
                weight="bold", ha="left")
        ax.text(0.62, 0.05, "%s better" % NAME[a0], color=COLOR[a0], fontsize=11.5,
                weight="bold", ha="right")
        ax.set_xlabel("%s IoU" % NAME[a0], color=MUTED)
        ax.set_ylabel("%s IoU" % NAME[a1], color=MUTED)
        ax.set_xlim(0, 1.02); ax.set_ylim(0, 1.02)
        ax.set_title("Per-capture IoU — colour marks the winner", color=INK, loc="left", pad=10)
        lg = ax.legend(frameon=True, labelcolor=MUTED, fontsize=9.5, loc="lower right",
                       markerscale=1.6, handletextpad=0.5, borderpad=0.7,
                       bbox_to_anchor=(1.0, 0.10))
        lg.get_frame().set(facecolor=SURFACE, edgecolor=GRID, linewidth=1)
        style(ax)
        fig.tight_layout()
        fig.savefig(os.path.join(fg, "model_scatter.png"), dpi=150, facecolor=SURFACE)
        plt.close(fig)

    # τ 스윕
    fig, ax = new_fig()
    for a in archs:
        sw = sweep[a]
        ax.plot(sw["tau"], sw["iou"], lw=2, color=COLOR[a], label="%s IoU" % NAME[a])
        ax.plot(sw["tau"], sw["precision"], lw=1.2, ls="--", color=COLOR[a], alpha=0.7)
        ax.plot(sw["tau"], sw["recall"], lw=1.2, ls=":", color=COLOR[a], alpha=0.7)
        bi = int(np.argmax(sw["iou"]))
        ax.plot(sw["tau"][bi], sw["iou"][bi], "o", ms=7, color=COLOR[a],
                mec=SURFACE, mew=1.5)
        ax.annotate("best tau %.2f" % sw["tau"][bi], (sw["tau"][bi], sw["iou"][bi]),
                    textcoords="offset points", xytext=(6, 5), color=COLOR[a], fontsize=8)
    ax.set_xlabel("decision threshold tau", color=MUTED)
    ax.set_ylabel("metric on val", color=MUTED)
    ax.set_title("tau sweep on val  (solid IoU · dashed precision · dotted recall)",
                 color=INK, loc="left", pad=10)
    ax.legend(frameon=False, labelcolor=MUTED, fontsize=9)
    style(ax)
    fig.tight_layout(); fig.savefig(os.path.join(fg, "tau_sweep.png"), dpi=150, facecolor=SURFACE)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--out", default="report")
    ap.add_argument("--archs", nargs="+", default=["unet", "attunet"])
    ap.add_argument("--splits", nargs="+", default=["val", "test"],
                    choices=["val", "test", "train"])
    ap.add_argument("--val-dates", nargs="*", default=None, help="체크포인트 기록 덮어쓰기")
    ap.add_argument("--test-dates", nargs="*", default=None)
    ap.add_argument("--no-images", action="store_true")
    a = ap.parse_args()

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    runs = {x: load_run(a.runs, x, dev) for x in a.archs}
    val = a.val_dates if a.val_dates is not None else runs[a.archs[0]]["val"]
    test = a.test_dates if a.test_dates is not None else runs[a.archs[0]]["test"]
    assert val, "val 날짜를 알 수 없다 (--val-dates 로 지정)"
    all_dates = sorted(d for d in os.listdir(a.data)
                       if os.path.isdir(os.path.join(a.data, d))
                       and glob.glob(os.path.join(a.data, d, "IMG_*_label.npy")))
    split_of = {d: ("val" if d in val else "test" if d in test else "train")
                for d in all_dates}
    dates = [d for d in all_dates if split_of[d] in a.splits]
    print("device:", dev, "| dates:", {s: [d for d in dates if split_of[d] == s]
                                       for s in a.splits})

    for sub in ["figs", "full", "thumb"]:
        os.makedirs(os.path.join(a.out, sub), exist_ok=True)

    rows = []
    # τ 스윕용: val 픽셀 확률 히스토그램 (gt별) — 추론 한 번으로 전 τ 를 정확 계산
    hist = {x: {"pos": np.zeros(N_BINS, np.int64), "neg": np.zeros(N_BINS, np.int64)}
            for x in a.archs}
    t0, n_done = time.time(), 0
    for d in dates:
        files = sorted(glob.glob(os.path.join(a.data, d, "IMG_*_x.npy")))
        for f in files:
            stem = f[:-len("_x.npy")]
            cap = os.path.basename(stem)
            x = np.load(f).astype(np.float32)
            lab = np.load(stem + "_label.npy")
            m = np.load(stem + "_valid.npy").astype(bool) & (lab != IGNORE)
            gt = (lab == 1)
            land = land_of(x)
            preds, stats = {}, {}
            for arch in a.archs:
                prob = predict(runs[arch], x, dev)
                if split_of[d] == "val":
                    pm = prob[m]
                    gm = gt[m]
                    idx = np.clip((pm * N_BINS).astype(np.int32), 0, N_BINS - 1)
                    hist[arch]["pos"] += np.bincount(idx[gm], minlength=N_BINS)
                    hist[arch]["neg"] += np.bincount(idx[~gm], minlength=N_BINS)
                pred = prob > runs[arch]["tau"]
                tp = int((pred & gt & m).sum()); fp = int((pred & ~gt & m).sum())
                fn = int((~pred & gt & m).sum())
                st = dict(iou=tp / max(tp + fp + fn, 1),
                          precision=tp / max(tp + fp, 1), recall=tp / max(tp + fn, 1),
                          tp=tp, fp=fp, fn=fn,
                          # 예측 픽셀 중 육지(NDWI≤0) 비율 — 라벨 제외(255) 영역까지 포함해
                          # '육지를 녹조로 찍었나'를 지표 사각지대 없이 잰다
                          pred_on_land=float((pred & land).sum()) / max(int(pred.sum()), 1))
                preds[arch], stats[arch] = pred, st
                rows.append(dict(date=d, split=split_of[d], capture=cap, arch=arch,
                                 algae_frac=float(gt[m].mean()) if m.any() else 0.0, **st))
            if not a.no_images:
                save_jpgs(a.out, d, cap, rgb_of(x), land, gt, m, preds, stats)
            n_done += 1
            if n_done % 50 == 0:
                print("  %d captures  (%.1fs/capture)" % (n_done, (time.time() - t0) / n_done),
                      flush=True)

    # CSV
    cols = ["date", "split", "capture", "arch", "iou", "precision", "recall",
            "tp", "fp", "fn", "algae_frac", "pred_on_land"]
    with open(os.path.join(a.out, "metrics_per_capture.csv"), "w",
              newline="", encoding="utf-8") as fp:
        w = csv.DictWriter(fp, fieldnames=cols)
        w.writeheader(); w.writerows(rows)

    # τ 스윕 계산: 히스토그램 누적합 → 각 τ 에서 정확한 TP/FP/FN
    sweep = {}
    taus = np.arange(0.05, 0.951, 0.05)
    for arch in a.archs:
        pos, neg = hist[arch]["pos"], hist[arch]["neg"]
        cpos = np.concatenate([[0], np.cumsum(pos)])   # cpos[k] = prob < k/N 인 양성 수
        cneg = np.concatenate([[0], np.cumsum(neg)])
        P, N = int(cpos[-1]), int(cneg[-1])
        sw = dict(tau=[], iou=[], precision=[], recall=[])
        for t in taus:
            k = int(t * N_BINS)
            tp = P - int(cpos[k]); fp = N - int(cneg[k]); fn = int(cpos[k])
            sw["tau"].append(float(t))
            sw["iou"].append(tp / max(tp + fp + fn, 1))
            sw["precision"].append(tp / max(tp + fp, 1))
            sw["recall"].append(tp / max(tp + fn, 1))
        sweep[arch] = sw
    with open(os.path.join(a.out, "tau_sweep.csv"), "w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["arch", "tau", "iou", "precision", "recall"])
        for arch in a.archs:
            sw = sweep[arch]
            for i in range(len(sw["tau"])):
                w.writerow([arch, "%.2f" % sw["tau"][i], "%.5f" % sw["iou"][i],
                            "%.5f" % sw["precision"][i], "%.5f" % sw["recall"][i]])

    make_figs(rows, sweep, a.out, a.archs)

    print("\n=== 요약 (캡처 중앙값 IoU) ===")
    for arch in a.archs:
        for sp in a.splits:
            v = [r["iou"] for r in rows if r["arch"] == arch and r["split"] == sp]
            if v:
                print("  %-8s %-5s median %.4f  mean %.4f  (n=%d)"
                      % (arch, sp, np.median(v), np.mean(v), len(v)))
    for arch in a.archs:
        sw = sweep[arch]
        bi = int(np.argmax(sw["iou"]))
        print("  %-8s best tau %.2f (val IoU %.4f, 학습 시 τ=%.2f)"
              % (arch, sw["tau"][bi], sw["iou"][bi], runs[arch]["tau"]))
    print("\n=== 육지 오인 (예측 픽셀 중 NDWI 육지 비율) ===")
    for arch in a.archs:
        v = [r["pred_on_land"] for r in rows if r["arch"] == arch]
        n_bad = sum(1 for r in rows if r["arch"] == arch and r["pred_on_land"] > 0.05)
        print("  %-8s 평균 %.2f%%  중앙값 %.2f%%  최대 %.1f%%  (5%% 초과 캡처 %d개)"
              % (arch, 100 * np.mean(v), 100 * np.median(v), 100 * np.max(v), n_bad))
    print("\n산출: %s  (%d캡처 · %.1f분)" % (a.out, n_done, (time.time() - t0) / 60))


if __name__ == "__main__":
    main()
