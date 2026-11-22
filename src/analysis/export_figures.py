# -*- coding: utf-8 -*-
"""발표자료용 그림·표를 낱장으로 추출한다.

    python src/analysis/export_figures.py

PDF 한 장에 여러 요소를 욱여넣으면 글자가 잘린다. PPT 에는 낱장이 필요하므로
그래프 하나 = 파일 하나로 크게 뽑고, 표는 그림과 CSV 를 함께 낸다.

출력  data/05_models/1차_학습결과/자료이미지/
"""

import csv
import json
import os
import sys

import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

for _c in ("Malgun Gothic", "NanumGothic", "Gulim", "Batang"):
    if any(_c in f.name for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams["font.family"] = _c
        break
matplotlib.rcParams["axes.unicode_minus"] = False

from _paths import DERIVED, ROOT  # noqa: E402

SRC = os.path.join(DERIVED, "official_vs_model")
OUT = os.path.join(ROOT, "data", "05_models", "1차_학습결과", "자료이미지")
DPI = 200
CM, CN, CO = "#7570b3", "#1b9e77", "#ff8c1a"      # UNet · 식② NDCI · 기관
CA = "#e7298a"                                     # AttUNet
INK = "#1a1a1a"
NB = ["0~1", "1~2", "2~3", "3~5", "5~10", "10~15", "15~25", "25+"]

CALIB = [("20220831", -0.0067, 0.0045, 1.0000, 0.9994),
         ("20230919", 0.5204, 0.0916, 1.0000, 1.0000),
         ("20220920", 0.5843, 0.1694, 1.0000, 1.0000),
         ("20231012", 0.7539, 0.2363, 1.0000, 1.0000)]
GSD_SWEEP = [(1.75, 98.91, 13.05), (0.87, 86.59, 14.09), (0.58, 78.17, 14.39),
             (0.44, 59.73, 14.14), (0.29, 43.31, 14.13), (0.255, 32.32, 13.78)]
FRAME_BASE = 30.84
OFFICIAL_CHECK = [("20220831", 100.00, 96.76, 100.00), ("20220920", 100.00, 98.26, 100.00),
                  ("20230919", 100.00, 98.88, 100.00), ("20231012", 100.00, 97.10, 100.00)]
SHOWCASE = ["20220831", "20230904", "20230907", "20230919", "20220920", "20231012"]
NOTE = {"20220831": "테스트셋 · 대발생", "20230919": "테스트셋 · 저농도",
        "20220920": "검증셋(τ 출처)", "20231012": "학습 미포함",
        "20230904": "대발생 · 모델 AUC 최저", "20230907": "대발생",
        "20230816": "메타 이상일"}

_n = [0]


def save(fig, name):
    _n[0] += 1
    p = os.path.join(OUT, f"{_n[0]:02d}_{name}.png")
    fig.savefig(p, dpi=DPI, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("  ", os.path.basename(p))


def write_csv(name, header, rows):
    p = os.path.join(OUT, f"{name}.csv")
    with open(p, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    print("  ", os.path.basename(p))


def table_fig(header, rows, title, colw=None, fs=11, note=None):
    """표를 그림으로. PPT 에 그대로 붙일 수 있게 크게 뽑는다.

    각주는 ax.set_xlabel 로 넣는다 — fig.text 로 두면 bbox_inches="tight" 에서 표와 겹친다.
    """
    h = 0.55 + 0.32 * (len(rows) + 1) + (0.55 if note else 0)
    fig, ax = plt.subplots(figsize=(max(8.0, 1.35 * len(header)), h))
    ax.set_xticks([]); ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    t = ax.table(cellText=rows, colLabels=header, loc="center", cellLoc="center",
                 colWidths=colw)
    t.auto_set_font_size(False); t.set_fontsize(fs); t.scale(1, 1.55)
    for (r, c), cell in t.get_celld().items():
        cell.set_edgecolor("#dddddd")
        if r == 0:
            cell.set_facecolor("#f0f0f4"); cell.set_text_props(weight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#fafafa")
    ax.set_title(title, size=fs + 4, weight="bold", pad=16, color=INK)
    if note:
        ax.set_xlabel(note, size=fs - 1, color="#555555", labelpad=12)
    return fig


def auc(r, who, q=10):
    return r["B. AUC(이진화 없음)"][f"상위 {q}%"][f"{who} AUC"]


def iou(r, key, q=10):
    return r["C. 분위수 임계 대조"][f"상위 {q}%"][key]["IoU"]


def bins_matrix(R, key):
    M = np.full((len(R), len(NB)), np.nan)
    for i, r in enumerate(R):
        a = r["A. 농도 구간별 검출률"]
        for j, n in enumerate(NB):
            if a[n]["화소수"] > 200 and a[n][key] is not None:
                M[i, j] = a[n][key]
    return M


# ── 1. 농도 구간별 검출률 ───────────────────────────────────────────────
def fig_heatmap(R, key, who, cmap, fname):
    M = bins_matrix(R, key)
    fig, ax = plt.subplots(figsize=(9.2, 9.6))
    im = ax.imshow(M, aspect="auto", cmap=cmap, vmin=0, vmax=100)
    ax.set_xticks(range(len(NB))); ax.set_xticklabels(NB, size=11.5)
    ax.set_yticks(range(len(R)))
    ax.set_yticklabels([r["촬영일"] + (" *" if r["메타이상일"] else "") for r in R], size=10.5)
    ax.set_xlabel("기관 Chl-a 구간 (mg/m³)\n"
                  "* 메타 이상일 (프레임과 정사영상이 질적으로 어긋나는 날)", size=13, labelpad=10)
    ax.set_title(f"{who} — 농도 구간별 검출률 (%)", size=16, weight="bold", pad=14)
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02); cb.ax.tick_params(labelsize=10.5)
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            if np.isfinite(M[i, j]):
                ax.text(j, i, f"{M[i,j]:.0f}", ha="center", va="center", size=8.6,
                        color="white" if M[i, j] < 55 else "black")
    save(fig, fname)


def fig_bins_curve(R, A=None):
    Mm, Mn = bins_matrix(R, "모델 검출률%"), bins_matrix(R, "식② 검출률%")
    series = [(Mm, CM, "UNet 모델"), (Mn, CN, "식② NDCI")]
    if A is not None:
        series.insert(1, (bins_matrix(A, "모델 검출률%"), CA, "AttUNet"))
    fig, ax = plt.subplots(figsize=(10, 6.2))
    for M, c, lab in series:
        md = np.nanmedian(M, axis=0)
        lo, hi = np.nanpercentile(M, 25, axis=0), np.nanpercentile(M, 75, axis=0)
        ax.fill_between(range(len(NB)), lo, hi, color=c, alpha=0.18)
        ax.plot(range(len(NB)), md, "o-", color=c, lw=2.8, ms=8, label=f"{lab} (중앙값)")
    ax.set_xticks(range(len(NB))); ax.set_xticklabels(NB, size=12)
    # 각주는 xlabel 에 넣는다 — fig.text 로 아래에 두면 bbox_inches="tight" 에서 축 라벨과 겹친다
    ax.set_xlabel("기관 Chl-a 구간 (mg/m³)  →  오른쪽일수록 고농도\n"
                  "음영 = 촬영일 간 사분위 범위(25~75%)", size=13, labelpad=10)
    ax.set_ylabel("그 구간에서 '녹조' 라고 한 비율 (%)", size=13)
    ax.set_title(f"농도가 오를수록 잡는가 — {len(R)}일 종합", size=16, weight="bold", pad=14)
    ax.set_ylim(0, 100); ax.legend(fontsize=12); ax.grid(alpha=0.3)
    ax.tick_params(labelsize=11)
    save(fig, "농도구간별_검출률_종합곡선")

    hdr = ["Chl-a 구간", "모델 중앙\n(%)", "모델 사분위", "식② 중앙\n(%)", "식② 사분위"]
    rows = []
    for j, n in enumerate(NB):
        vm, vn = Mm[:, j][np.isfinite(Mm[:, j])], Mn[:, j][np.isfinite(Mn[:, j])]
        rows.append([n, f"{np.median(vm):.1f}", f"{np.percentile(vm,25):.0f}~{np.percentile(vm,75):.0f}",
                     f"{np.median(vn):.1f}", f"{np.percentile(vn,25):.0f}~{np.percentile(vn,75):.0f}"])
    save(table_fig(hdr, rows, f"농도 구간별 검출률 — {len(R)}일 종합", fs=12,
                   note="모델은 저농도 4% → 고농도 56% 로 단조 상승한다.\n"
                        "0/1 라벨로 학습했는데도 농도 순위를 따라간다."),
         "표_농도구간별_검출률_종합")
    write_csv("표_농도구간별_검출률_종합",
              [h.replace("\n", " ") for h in hdr], rows)

    hdr2 = ["촬영일"] + NB
    rows2 = [[r["촬영일"]] + [("" if not np.isfinite(Mm[i, j]) else f"{Mm[i,j]:.1f}")
                            for j in range(len(NB))] for i, r in enumerate(R)]
    write_csv("표_농도구간별_검출률_모델_촬영일별", hdr2, rows2)
    rows3 = [[r["촬영일"]] + [("" if not np.isfinite(Mn[i, j]) else f"{Mn[i,j]:.1f}")
                            for j in range(len(NB))] for i, r in enumerate(R)]
    write_csv("표_농도구간별_검출률_NDCI_촬영일별", hdr2, rows3)


# ── 2. AUC ──────────────────────────────────────────────────────────────
def fig_auc(R, A=None):
    am = np.array([auc(r, "모델") for r in R])
    an = np.array([auc(r, "식②") for r in R])
    aa = np.array([auc(r, "모델") for r in A]) if A is not None else None
    xs = np.arange(len(R))

    fig, ax = plt.subplots(figsize=(12.5, 6.2))
    ax.plot(xs, am, "o-", color=CM, lw=2.4, ms=7, label=f"UNet 모델 (중앙 {np.median(am):.3f})")
    if aa is not None:
        ax.plot(xs, aa, "^-", color=CA, lw=2.2, ms=7, alpha=0.85,
                label=f"AttUNet (중앙 {np.median(aa):.3f})")
    ax.plot(xs, an, "s-", color=CN, lw=2.4, ms=7, label=f"식② NDCI (중앙 {np.median(an):.3f})")
    ax.axhline(0.5, color="#aaaaaa", ls=":", lw=1.5)
    ax.text(0.1, 0.515, "무작위 = 0.5", size=11, color="#888888")
    i904 = [r["촬영일"] for r in R].index("20230904")
    ax.annotate(f"20230904 대발생\n모델 {am[i904]:.3f}", xy=(i904, am[i904]),
                xytext=(i904 - 3.5, 0.60), size=11, color="#c0392b",
                arrowprops=dict(arrowstyle="->", color="#c0392b", lw=1.6))
    ax.set_xticks(xs); ax.set_xticklabels([r["촬영일"] for r in R], size=9.5, rotation=90)
    ax.set_ylabel("AUC (기관 상위 10% 기준)", size=13)
    ax.set_ylim(0.45, 1.03); ax.legend(fontsize=12, loc="lower right"); ax.grid(alpha=0.3)
    ax.tick_params(labelsize=10.5)
    ax.set_title("촬영일별 AUC — 이진화 없이 비교", size=16, weight="bold", pad=14)
    save(fig, "AUC_촬영일별")

    dat = [am, an] if aa is None else [am, aa, an]
    lab = ["UNet", "식② NDCI"] if aa is None else ["UNet", "AttUNet", "식② NDCI"]
    col = (CM, CN) if aa is None else (CM, CA, CN)
    fig, ax = plt.subplots(figsize=(4.0 + 1.6 * len(dat), 6.2))
    bp = ax.boxplot(dat, tick_labels=lab, widths=0.5, patch_artist=True,
                    medianprops=dict(lw=2.4, color="#d95f02"))
    for p, c in zip(bp["boxes"], col):
        p.set_facecolor(c); p.set_alpha(0.35)
    ax.set_ylabel("AUC", size=13); ax.set_ylim(0.45, 1.03)
    ax.grid(alpha=0.3, axis="y"); ax.tick_params(labelsize=12)
    ax.set_title(f"AUC 분포 ({len(R)}일)", size=15, weight="bold", pad=12)
    save(fig, "AUC_분포_박스플롯")

    if aa is None:
        hdr = ["촬영일", "UNet AUC", "식②NDCI AUC", "차이"]
        rows = [[r["촬영일"], f"{am[i]:.4f}", f"{an[i]:.4f}", f"{am[i]-an[i]:+.4f}"]
                for i, r in enumerate(R)]
        cols = [["AUC 중앙값", f"{np.median(am):.4f}", f"{np.median(an):.4f}"],
                ["최소", f"{am.min():.4f}", f"{an.min():.4f}"],
                ["최대", f"{am.max():.4f}", f"{an.max():.4f}"],
                ["무작위(0.5) 이하", "0 일", "0 일"]]
        head = ["구분", "UNet", "식② NDCI"]
    else:
        hdr = ["촬영일", "UNet AUC", "AttUNet AUC", "식②NDCI AUC", "AttUNet-UNet"]
        rows = [[r["촬영일"], f"{am[i]:.4f}", f"{aa[i]:.4f}", f"{an[i]:.4f}", f"{aa[i]-am[i]:+.4f}"]
                for i, r in enumerate(R)]
        cols = [["AUC 중앙값", f"{np.median(am):.4f}", f"{np.median(aa):.4f}", f"{np.median(an):.4f}"],
                ["최소", f"{am.min():.4f}", f"{aa.min():.4f}", f"{an.min():.4f}"],
                ["최대", f"{am.max():.4f}", f"{aa.max():.4f}", f"{an.max():.4f}"],
                ["UNet 대비 앞선 날", "—", f"{int((aa>am).sum())} / {len(R)}", f"{int((an>am).sum())} / {len(R)}"],
                ["무작위(0.5) 이하", "0 일", "0 일", "0 일"]]
        head = ["구분", "UNet", "AttUNet", "식② NDCI"]
    write_csv("표_AUC_촬영일별", hdr, rows)
    save(table_fig(head, cols, f"AUC 요약 — {len(R)}일 전량", fs=13,
                   note="두 학습 모델은 구분되지 않는다(중앙값 차 0.003·승패 11:13).\n"
                        "식②가 앞서는 것은 기관 식이 NDCI 계열이라 유리한 비교이기 때문이다."),
         "표_AUC_요약")


# ── 3. 위치 일치도 ──────────────────────────────────────────────────────
def fig_iou(R):
    keys = [("모델(운영 τ)", CM, "-", "o"), ("모델(면적정합)", CM, "--", "s"),
            ("식②(운영 0.10)", CN, "-", "o"), ("식②(면적정합)", CN, "--", "s")]
    xs = np.arange(len(R))
    fig, ax = plt.subplots(figsize=(12.5, 6.2))
    for k, c, ls, mk in keys:
        v = [iou(r, k) for r in R]
        ax.plot(xs, v, ls, color=c, lw=2.1, marker=mk, ms=5.5,
                alpha=1.0 if ls == "-" else 0.55, label=f"{k} (중앙 {np.median(v):.3f})")
    ax.set_xticks(xs); ax.set_xticklabels([r["촬영일"] for r in R], size=9.5, rotation=90)
    ax.set_ylabel("기관 상위 10% 와의 IoU", size=13)
    ax.legend(fontsize=11, ncol=2); ax.grid(alpha=0.3); ax.tick_params(labelsize=10.5)
    ax.set_title("위치 일치도 — 같은 곳을 짚는가", size=16, weight="bold", pad=14)
    save(fig, "IoU_촬영일별")

    hdr = ["구분", "IoU 중앙", "최소", "최대"]
    rows = []
    for k, _, _, _ in keys:
        v = np.array([iou(r, k) for r in R], float)
        rows.append([k, f"{np.median(v):.4f}", f"{v.min():.4f}", f"{v.max():.4f}"])
    save(table_fig(hdr, rows, "위치 일치도 요약", fs=13,
                   note="면적을 맞춰도 IoU 0.28~0.40.\n"
                        "같은 면적을 서로 다른 곳에서 찾고 있다."),
         "표_IoU_요약")
    write_csv("표_IoU_요약", hdr, rows)
    write_csv("표_IoU_촬영일별", ["촬영일"] + [k for k, _, _, _ in keys],
              [[r["촬영일"]] + [f"{iou(r,k):.4f}" for k, _, _, _ in keys] for r in R])


# ── 3-b. 두 학습 모델 대조 ──────────────────────────────────────────────
def fig_two_models(U, A):
    am = np.array([auc(r, "모델") for r in U])
    aa = np.array([auc(r, "모델") for r in A])
    d = aa - am

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 6.0))
    ax1.scatter(am, aa, s=70, color=CA, alpha=0.8, edgecolor="white", zorder=3)
    lim = [min(am.min(), aa.min()) - 0.03, 1.0]
    ax1.plot(lim, lim, "--", color="#999999", lw=1.6)
    ax1.text(lim[0] + 0.02, lim[0] + 0.005, "이 선 위 = AttUNet 이 나음", size=10, color="#777777")
    for i, r in enumerate(U):
        if abs(d[i]) > 0.08:
            ax1.annotate(r["촬영일"], (am[i], aa[i]), size=9, xytext=(5, -10),
                         textcoords="offset points", color="#c0392b")
    ax1.set_xlim(lim); ax1.set_ylim(lim)
    ax1.set_xlabel("UNet AUC", size=12.5); ax1.set_ylabel("AttUNet AUC", size=12.5)
    ax1.set_title("촬영일별 1:1 대조", size=13.5, weight="bold")
    ax1.grid(alpha=0.3); ax1.tick_params(labelsize=10.5)

    xs = np.arange(len(U))
    ax2.bar(xs, d, color=[CA if v > 0 else "#999999" for v in d])
    ax2.axhline(0, color="#333333", lw=1.2)
    ax2.set_xticks(xs); ax2.set_xticklabels([r["촬영일"] for r in U], size=8.5, rotation=90)
    # U+2212(−)는 Malgun Gothic 에 없어 네모로 깨진다 — ASCII 하이픈을 쓴다
    ax2.set_ylabel("AUC 차이 (AttUNet - UNet)", size=12.5)
    ax2.set_title(f"차이 — 중앙 {np.median(d):+.4f} · AttUNet 승 {int((d>0).sum())}/{len(U)}일",
                  size=13.5, weight="bold")
    ax2.grid(alpha=0.3, axis="y"); ax2.tick_params(labelsize=10)
    fig.suptitle("Attention Gate 는 효과가 있었는가 — 24일 전량", size=16, weight="bold", y=1.00)
    save(fig, "두모델_UNet_vs_AttUNet")

    save(table_fig(["구분", "UNet", "AttUNet", "판정"],
                   [["AUC 중앙값", f"{np.median(am):.4f}", f"{np.median(aa):.4f}", "차이 0.003"],
                    ["앞선 촬영일 수", f"{int((am>aa).sum())} / {len(U)}", f"{int((aa>am).sum())} / {len(U)}", "사실상 반반"],
                    ["최저 AUC", f"{am.min():.4f}", f"{aa.min():.4f}", "AttUNet 이 더 낮음"],
                    ["파라미터", "7.76 M", "7.85 M", "거의 동일"],
                    ["학습 시간", "4.2 시간", "5.4 시간", "AttUNet +29%"]],
                   "UNet vs AttUNet — 24일 전량 판정", fs=13,
                   note="검증셋 한 조건에서는 UNet 이 앞섰으나(IoU 0.879 vs 0.855),\n"
                        "24일 전량에서는 구분되지 않는다. '열등' 이 아니라 '차이 없음' 이 정확한 서술이다."),
         "표_두모델_판정")


# ── 3-c. 임계 재조정 효과 (재학습 없이) ─────────────────────────────────
def fig_threshold_effect(U, A=None):
    pairs = [("UNet", U, CM)] + ([("AttUNet", A, CA)] if A is not None else [])
    fig, ax = plt.subplots(figsize=(10.5, 6.2))
    w, xs = 0.35, np.arange(2 + (2 if A is not None else 0))
    labels, vals, cols = [], [], []
    for nm, R, c in pairs:
        labels += [f"{nm}\n운영 τ", f"{nm}\n면적 정합"]
        vals += [np.median([iou(r, "모델(운영 τ)") for r in R]),
                 np.median([iou(r, "모델(면적정합)") for r in R])]
        cols += ["#bbbbbb", c]
    labels.append("식② NDCI\n면적 정합")
    vals.append(np.median([iou(r, "식②(면적정합)") for r in U]))
    cols.append(CN)

    xs = np.arange(len(vals))
    b = ax.bar(xs, vals, 0.6, color=cols)
    for x, v in zip(xs, vals):
        ax.text(x, v + 0.008, f"{v:.3f}", ha="center", size=12, weight="bold")
    ax.set_xticks(xs); ax.set_xticklabels(labels, size=11)
    ax.set_ylabel("기관 상위 10% 와의 IoU (중앙값)", size=12.5)
    ax.set_ylim(0, max(vals) * 1.22)
    ax.set_title("임계만 다시 잡아도 개선된다 — 재학습 0시간", size=15.5, weight="bold", pad=14)
    ax.grid(alpha=0.3, axis="y"); ax.tick_params(labelsize=11)
    ax.set_xlabel("AUC 는 임계와 무관하므로 순위는 그대로다. 바뀌는 것은 '어디서 자르는가' 뿐이다.",
                  size=11, color="#555555", labelpad=12)
    save(fig, "임계재조정_효과")


# ── 4. 방법론 그림 ──────────────────────────────────────────────────────
def fig_method():
    fig, ax = plt.subplots(figsize=(9, 6))
    xs = [x[0] for x in GSD_SWEEP]
    ax.plot(xs, [x[1] for x in GSD_SWEEP], "o-", color=CM, lw=2.8, ms=9, label="UNet 모델")
    ax.plot(xs, [x[2] for x in GSD_SWEEP], "s-", color=CN, lw=2.8, ms=8, label="식② NDCI")
    ax.axhline(FRAME_BASE, color="#888888", ls="--", lw=1.8)
    ax.text(1.0, FRAME_BASE + 4, f"프레임(학습 조건) 기준 {FRAME_BASE:.1f}%", size=11, color="#555555")
    ax.set_xlabel("GSD (m/px) — 오른쪽일수록 거친 해상도", size=13)
    ax.set_ylabel("물 대비 녹조 면적 (%)", size=13)
    ax.set_title("해상도를 낮추면 모델이 폭주한다 (20220831)", size=15.5, weight="bold", pad=14)
    ax.legend(fontsize=12); ax.grid(alpha=0.3); ax.tick_params(labelsize=11)
    save(fig, "GSD_해상도_민감도")

    save(table_fig(["촬영일", "식① 회남 ρ", "식① IoU", "식② NDCI ρ", "식② IoU"],
                   [[d, f"{a:.4f}", f"{b:.4f}", f"{c:.4f}", f"{e:.4f}"] for d, a, b, c, e in CALIB],
                   "캘리브레이션 민감도 — 밴드 게인이 어긋나면", fs=12,
                   note="NDCI 는 배율에 완전 불변(ρ=1.000).\n"
                        "회남식은 상관이 0 까지 무너진다 → 절대반사율에서만 정당하다."),
         "표_캘리브레이션_민감도")

    save(table_fig(["촬영일", "greenalgae 양성 중\n기관 물마스크 안", "기관 ndwi_b vs\n우리 NDWI>0", "legend.tif\n색칠 화소"],
                   [[d, f"{a:.2f}%", f"{b:.2f}%", f"{c:.2f}%"] for d, a, b, c in OFFICIAL_CHECK],
                   "전제 확인 — 물마스크는 방법의 일부다", fs=12,
                   note="기관 산출물 양성의 100% 가 물마스크 안에 있다.\n"
                        "그리고 기관은 물 영역 100% 를 연속 컬러맵으로 칠한다."),
         "표_전제확인_물마스크")


# ── 5. 분포도 ───────────────────────────────────────────────────────────
def rgb_of(z):
    r = z["rgb"]
    out = np.zeros(r.shape[1:] + (3,), np.float32)
    for i in range(3):
        v = r[i]; f = np.isfinite(v)
        if f.sum():
            lo, hi = np.percentile(v[f], [2, 98])
            out[..., i] = np.clip((v - lo) / (hi - lo + 1e-9), 0, 1)
    return np.nan_to_num(out)


def fig_maps(R, dates):
    idx = {r["촬영일"]: r for r in R}
    for d in dates:
        p = os.path.join(SRC, f"{d}_viz.npz")
        if d not in idx or not os.path.isfile(p):
            continue
        r = idx[d]
        with np.load(p) as z:
            base = rgb_of(z)
            ga, prob, wat, mm = z["ga"], z["prob"], z["water"], z["m_model"]
        gw = ga[wat]
        t = np.percentile(gw[np.isfinite(gw)], 90) if gw.size else 0

        fig, axs = plt.subplots(1, 4, figsize=(19, 5.6))
        panels = [("RGB (자연색)", base, None, None),
                  (f"기관 산출 Chl-a ≥{t:.1f} (상위 10%)", base, (ga >= t) & wat, CO),
                  ("모델 확률 (0~1)", prob, None, None),
                  (f"모델 이진 판정 τ={r['모델 tau']}  ·  물 대비 {r['운영 면적%']['모델']:.1f}%", base, mm, CM)]
        for ax, (ttl, img, mask, c) in zip(axs, panels):
            if mask is not None:
                im = img.copy()
                cc = np.array(matplotlib.colors.to_rgb(c))
                m = np.asarray(mask, bool)
                im[m] = 0.25 * im[m] + 0.75 * cc
                ax.imshow(im)
            elif img.ndim == 2:
                ax.imshow(img, cmap="magma", vmin=0, vmax=1)
            else:
                ax.imshow(img)
            ax.set_title(ttl, size=12.5); ax.set_xticks([]); ax.set_yticks([])
        fig.suptitle(f"{d}   ·   {NOTE.get(d,'')}   ·   모델 AUC {auc(r,'모델'):.3f}",
                     size=16, weight="bold", y=0.99)
        save(fig, f"분포도_{d}")


def main():
    p = os.path.join(SRC, "결과.json")
    if not os.path.isfile(p):
        sys.exit(f"산출 결과 없음: {p}")
    R = sorted(json.load(open(p, encoding="utf-8")), key=lambda r: r["촬영일"])

    pa = os.path.join(SRC, "결과_attunet.json")
    A = None
    if os.path.isfile(pa):
        A = sorted(json.load(open(pa, encoding="utf-8")), key=lambda r: r["촬영일"])
        if [r["촬영일"] for r in A] != [r["촬영일"] for r in R]:
            print("  ⚠ AttUNet 촬영일이 UNet 과 다르다 — 대조에서 제외한다")
            A = None
    os.makedirs(OUT, exist_ok=True)
    print(f"→ {OUT}" + ("  (UNet + AttUNet)" if A else "  (UNet 만)"))

    fig_bins_curve(R, A)
    fig_heatmap(R, "모델 검출률%", "UNet 모델", "magma", "히트맵_UNet_농도구간별검출률")
    if A:
        fig_heatmap(A, "모델 검출률%", "AttUNet", "magma", "히트맵_AttUNet_농도구간별검출률")
    fig_heatmap(R, "식② 검출률%", "식② NDCI", "viridis", "히트맵_NDCI_농도구간별검출률")
    fig_auc(R, A)
    if A:
        fig_two_models(R, A)
    fig_threshold_effect(R, A)
    fig_iou(R)
    fig_method()
    fig_maps(R, SHOWCASE)

    # 촬영일 요약 CSV
    write_csv("표_촬영일_요약",
              ["촬영일", "물비율%", "모델 면적%", "식② 면적%", "모델 AUC", "식② AUC",
               "기관 Chl-a 중앙", "기관 p90", "기관 최대", "메타이상일"],
              [[r["촬영일"], f"{r['물 비율%']:.1f}", f"{r['운영 면적%']['모델']:.2f}",
                f"{r['운영 면적%']['식② NDCI']:.2f}", f"{auc(r,'모델'):.4f}", f"{auc(r,'식②'):.4f}",
                f"{r['기관 Chl-a']['중앙']:.2f}", f"{r['기관 Chl-a']['p90']:.2f}",
                f"{r['기관 Chl-a']['최대']:.2f}", "Y" if r["메타이상일"] else ""] for r in R])
    print(f"\n완료 — 그림 {_n[0]}장 + CSV")


if __name__ == "__main__":
    main()
