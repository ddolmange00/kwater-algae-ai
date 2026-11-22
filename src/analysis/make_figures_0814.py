# -*- coding: utf-8 -*-
"""중간발표(8/14) 그림 — 판정 5종 전수 비교

    uv run python src/analysis/make_figures_0814.py

산출 = 자료/발표그림/0814/
근거 = data/03_derived/judge_compare/  (judge_compare_all.py 가 만든다)

그림 안에 넣는 글자 = **데이터 값 · 데이터 이름 · 축/단위 · 범례** 뿐이다.
    해석·주장·결론은 이미지에 넣지 않는다 — 발표자가 말하거나 슬라이드 본문이 맡는다.
    제목도 주장이 아니라 **무엇을 그린 것인지**만 쓴다.
    (근거 — 이미지 속 문장은 막대·점에 가려 안 읽히고, 재사용·번역이 막히며,
     해석이 데이터와 한 덩어리가 되어 근거와 주장이 분리되지 않는다)

색 규약
    · 2계열(피코시아닌 / Chl-a)만 색으로 구분한다 — #1971C2 · #C77A0A
      dataviz 팔레트 검증 전 항목 통과 (CVD·명도·채도·대비)
    · 판정 5종은 **색으로 구분하지 않는다.** 막대의 일은 identity 가 아니라 magnitude 라
      단일 색 + 1등 강조로 충분하고, 5색 categorical 은 CVD 를 통과시키기 어렵다.
"""
from __future__ import annotations

import sys as _sys

if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

from _deckstyle import (AMBER, BLUE, BODY, FILL, GREEN_LIGHT, HILITE, LINE,
                        MUTE, NAVY, RED, clean, make_save, write_index)
from _paths import ROOT

OUT = os.path.join(ROOT, "자료", "발표그림", "0814")
os.makedirs(OUT, exist_ok=True)



D = os.path.join(ROOT, "data", "03_derived", "judge_compare")
PER = pd.read_csv(os.path.join(D, "per_date.csv"))
PW = pd.read_csv(os.path.join(D, "pairwise.csv"))
PER["date"] = PER["date"].astype(str)
ORDER = ["ndci", "chla_kwater", "unet", "attunet", "local6"]
SHORT = {"ndci": "NDCI", "chla_kwater": "Chl-a\n기존식", "unet": "U-Net\n(1차)",
         "attunet": "Attention\n(1차)", "local6": "로컬 U-Net\n(6채널)"}
# 산점도 라벨 위치 (dx, dy, ha) — 점이 가까워 일괄 오프셋으로는 겹친다
OFF = {"ndci": (0, 16, "center"), "unet": (-11, 0, "right"),
       "attunet": (11, 0, "left"), "local6": (11, 0, "left"),
       "chla_kwater": (-11, 0, "right")}
INDEX = []
save = make_save(OUT, INDEX, "0814")




# ══════════════════════════════════════════════════════════════════════
def fig_pipeline():
    """[슬라이드 4] 판정 5종이 한 번의 합성에서 동시에 나오는 구조."""
    fig, ax = plt.subplots(figsize=(9.2, 3.9))
    ax.set_xlim(0, 100); ax.set_ylim(0, 46); ax.axis("off")

    def box(x, y, w, h, txt, sub="", fc="#FFFFFF", ec=LINE, tc=NAVY, fs=10.5):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.6,rounding_size=1.2",
                                    fc=fc, ec=ec, lw=1.3))
        ax.text(x + w / 2, y + h / 2 + (1.5 if sub else 0), txt, ha="center", va="center",
                fontsize=fs, color=tc, fontweight="bold")
        if sub:
            ax.text(x + w / 2, y + h / 2 - 2.2, sub, ha="center", va="center",
                    fontsize=8.2, color=MUTE)

    def arrow(x1, y1, x2, y2, c=MUTE):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                                     mutation_scale=13, color=c, lw=1.4))

    box(1, 17, 15, 12, "raw 사진", "5밴드 · 265장")
    arrow(16.4, 23, 19.6, 23)
    box(20, 17, 16, 12, "자세 · 평면", "SfM + 수면 높이")
    arrow(36.4, 23, 39.6, 23)

    # 판정 5종 — 박스 사이를 띄운다(붙으면 한 덩어리로 읽힌다)
    names = ["NDCI", "Chl-a 기존식", "U-Net (1차)", "Attention (1차)", "로컬 U-Net (6ch)"]
    subs = ["분광지수", "회남 13항", "5채널", "5채널", "6채널"]
    x0, w, y0, h, gap = 40, 27, 1.0, 6.6, 2.4
    for i, (n, s) in enumerate(zip(names, subs)):
        y = y0 + (4 - i) * (h + gap)
        cy = y + h / 2
        box(x0, y, w, h, n, s, fc=GREEN_LIGHT, ec=LINE, fs=9.4)
        arrow(38.4, 23, x0 - 0.6, cy)          # 갈라짐
        arrow(x0 + w + 0.6, cy, 81.4, 23)      # 다시 모임 — 격자 박스로
    ax.text(x0 + w / 2, 45.0, "판정 5종", ha="center", fontsize=9.6, color=BODY)

    box(82, 15, 17, 16, "9.2 m 격자", "판정별 등급 · 구역", fc=GREEN_LIGHT)

    save(fig, "01_구조_판정5종동시.png",
         "판정 5종 동시 산출 구조", "src/algae_ortho/pipeline.py make_registry_engine")


def fig_auc():
    """[슬라이드 5·6] 실측 채점 — 정답을 뭘로 두느냐."""
    g = PER.dropna(subset=["auc_phyco"]).groupby("layer")
    phy = g["auc_phyco"].median()
    chl = g["auc_chla"].median()
    ndates = int(PER.dropna(subset=["auc_phyco"])["date"].nunique())
    npts = int(PER.dropna(subset=["auc_phyco"]).groupby("date")["n_points"].first().sum())

    lab = [SHORT[k] for k in ORDER]
    x = np.arange(len(ORDER))
    w = 0.38
    fig, ax = plt.subplots(figsize=(8.6, 4.0))
    b1 = ax.bar(x - w / 2, [phy[k] for k in ORDER], w, color=BLUE, label="피코시아닌")
    b2 = ax.bar(x + w / 2, [chl[k] for k in ORDER], w, color=AMBER, label="Chl-a")
    ax.axhline(0.5, color=RED, lw=1.4, ls=(0, (5, 3)))
    ax.text(len(ORDER) - 0.62, 0.513, "0.5 = 우연", ha="right", fontsize=9,
            color=RED, fontweight="bold")

    for bars in (b1, b2):
        for r in bars:
            ax.text(r.get_x() + r.get_width() / 2, r.get_height() + 0.008,
                    f"{r.get_height():.3f}", ha="center", fontsize=9, color=NAVY)
    ax.set_xticks(x); ax.set_xticklabels(lab, fontsize=9.5, color=BODY)
    ax.set_ylim(0.40, 0.83)
    ax.set_ylabel("AUC", fontsize=10, color=BODY)
    ax.set_title(f"판정별 실측 AUC · AI Hub 현장 실측 "
                 f"{ndates}개 촬영일 · {npts:,}점",
                 fontsize=11.5, color=NAVY, pad=12)
    ax.legend(frameon=False, fontsize=9.5, loc="upper right", ncols=2)
    clean(ax)
    save(fig, "02_실측채점_AUC.png",
         "판정 5종 실측 AUC — 피코시아닌 vs Chl-a",
         "data/03_derived/judge_compare/per_date.csv")


def fig_shore():
    """[슬라이드 7] 물가 편중은 오탐 지표가 아니었다."""
    s = PER.dropna(subset=["auc_phyco", "shore_ratio"])
    g = s.groupby("layer")
    fig, ax = plt.subplots(figsize=(6.6, 4.2))
    for k in ORDER:
        xx = float(PER[PER["layer"] == k]["shore_ratio"].median())
        yy = float(g["auc_phyco"].median()[k])
        top = (k == "ndci")
        ax.scatter(xx, yy, s=190 if top else 130, zorder=3,
                   color=BLUE if top else FILL,
                   edgecolor=NAVY if top else MUTE, lw=1.4)
        # 라벨 위치는 점마다 지정한다 — 일괄 오프셋이면 가까운 두 점(U-Net·Attention)이 겹친다
        dx, dy, ha = OFF[k]
        ax.annotate(SHORT[k].replace("\n", " "), (xx, yy), fontsize=9.2,
                    color=NAVY if top else BODY, fontweight="bold" if top else "normal",
                    xytext=(dx, dy), textcoords="offset points", ha=ha, va="center")
    ax.set_xlabel("물가 편중 (1.0 = 편중 없음)", fontsize=10, color=BODY)
    ax.set_ylabel("실측 AUC (피코시아닌)", fontsize=10, color=BODY)
    ax.set_title("물가 편중 vs 실측 AUC (피코시아닌)",
                 fontsize=11.5, color=NAVY, pad=12)
    clean(ax, grid="both")
    ax.set_xlim(2.35, 4.55); ax.set_ylim(0.665, 0.788)
    save(fig, "03_물가편중_AUC.png",
         "물가 편중 vs 실측 AUC — 대리 지표의 함정",
         "data/03_derived/judge_compare/per_date.csv")


def fig_improve():
    """[슬라이드 8] 파이프라인 개선 — 같은 8일 같은 기준."""
    old8 = ["20220812", "20220831", "20220916", "20220920",
            "20221005", "20221011", "20221013", "20221015"]
    now = float(PER[(PER["layer"] == "ndci") & PER["date"].isin(old8)]["auc_phyco"].median())
    vals = [0.7099, now, 0.8623]
    labs = ["이전 우리 정사영상\n(8/10)", "현행 파이프라인\n(8/11)", "K-water 기관 산출\n(참고)"]
    cols = [FILL, HILITE, MUTE]

    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    b = ax.bar(labs, vals, color=cols, width=0.55)
    for r, v in zip(b, vals):
        ax.text(r.get_x() + r.get_width() / 2, v + 0.006, f"{v:.4f}",
                ha="center", fontsize=12, color=NAVY, fontweight="bold")
    ax.annotate("", xy=(1, now - 0.004), xytext=(0, 0.7099 + 0.004),
                arrowprops=dict(arrowstyle="->", color=BLUE, lw=2.0,
                                connectionstyle="arc3,rad=-0.28"))
    ax.text(0.5, now + 0.028, f"+{now - 0.7099:.3f}", ha="center", fontsize=12,
            color=BLUE, fontweight="bold")
    ax.set_ylim(0.66, 0.90)
    ax.set_ylabel("AUC (피코시아닌 상위 10%)", fontsize=10, color=BODY)
    ax.set_title("우리 파이프라인 NDCI · AUC(피코시아닌)\n"
                 "같은 8개 촬영일 · 2,435점",
                 fontsize=11.5, color=NAVY, pad=12)
    clean(ax)
    save(fig, "04_파이프라인_개선.png",
         "우리 파이프라인 AUC 0.7099 → 0.7866",
         "data/03_derived/model_scores/odm_vs_aihub.json · judge_compare/per_date.csv")


def fig_iou():
    """[슬라이드 4 보조] 판정 간 일치도 — 같은 상위 10% 인데 위치가 다르다."""
    p = PW.dropna(subset=["iou"]).groupby(["a", "b"])["iou"].median().reset_index()
    p["lab"] = p.apply(lambda r: f"{SHORT[r['a']].replace(chr(10), ' ')} ↔ "
                                 f"{SHORT[r['b']].replace(chr(10), ' ')}", axis=1)
    p = p.sort_values("iou")
    fig, ax = plt.subplots(figsize=(7.4, 4.4))
    cols = [HILITE if v >= 0.7 else FILL for v in p["iou"]]
    b = ax.barh(p["lab"], p["iou"], color=cols, height=0.62)
    for r, v in zip(b, p["iou"]):
        ax.text(v + 0.012, r.get_y() + r.get_height() / 2, f"{v:.3f}",
                va="center", fontsize=9.5, color=NAVY)
    ax.set_xlim(0, 0.92)
    ax.set_xlabel("IoU (상위 10% · 22개 촬영일 중앙값)", fontsize=10, color=BODY)
    ax.set_title("판정쌍별 상위 10% IoU · 22개 촬영일",
                 fontsize=11.5, color=NAVY, pad=12)
    clean(ax, grid="x")
    ax.tick_params(axis="y", labelsize=9)
    save(fig, "05_판정간_일치도.png",
         "판정쌍 10개의 상위 10% IoU",
         "data/03_derived/judge_compare/pairwise.csv")


def fig_align(date="20230914", shot="IMG_0100_2.tif", box=260):
    """[슬라이드 8 보조] 밴드 정합 전후 — 같은 프레임, 같은 구역.

    차이가 가장 큰 창을 자동으로 고른다. 손으로 고르면 유리한 자리를 고른 것처럼 보인다.
    """
    import sys
    sys.path.insert(0, os.path.join(ROOT, "src"))
    from algae_ortho import reflect as RF
    from algae_ortho.frames import BANDS

    R = RF.Reflectance(date)
    W_aff = R.warps
    W_tra = {k: np.array([[1, 0, M[0, 2]], [0, 1, M[1, 2]]], np.float32)
             for k, M in W_aff.items()}

    def rgb_of(warps):
        R._warps = warps
        RF._PARAMS.clear()
        a = R.read(shot.rsplit("_", 1)[0])
        v = np.stack([a[BANDS.index(b)] for b in ("Red", "Green", "Blue")])
        m = np.isfinite(v).all(0)
        lo, hi = np.percentile(v[:, m], [2, 98])
        return np.clip((np.moveaxis(v, 0, -1) - lo) / max(hi - lo, 1e-9), 0, 1), m

    tra, m1 = rgb_of(W_tra)
    aff, m2 = rgb_of(W_aff)
    ok = m1 & m2

    # 두 결과가 가장 다른 창 = 정합이 실제로 바꾼 자리
    d = np.where(ok, np.abs(tra - aff).sum(-1), 0.0)
    k = 32
    s = d[::k, ::k]
    win = np.lib.stride_tricks.sliding_window_view(s, (box // k, box // k))
    i, j = np.unravel_index(np.argmax(win.sum((-1, -2))), win.shape[:2])
    y, x = i * k, j * k

    fig, axes = plt.subplots(1, 2, figsize=(8.4, 4.3))
    for ax, img, ttl in ((axes[0], tra, "평행이동만"), (axes[1], aff, "어파인")):
        ax.imshow(np.nan_to_num(img[y:y + box, x:x + box]))
        ax.set_title(ttl, fontsize=11, color=NAVY, pad=8)
        ax.set_xticks([]); ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_color(LINE)
    save(fig, "06_밴드정합_전후.png",
         f"밴드 정합 전후 RGB — 차이가 가장 큰 {box}px 창 (자동 선택)",
         "src/algae_ortho/reflect.py estimate_warps")


def main():
    print(f"산출 → {os.path.relpath(OUT, ROOT)}")
    fig_pipeline()
    fig_auc()
    fig_shore()
    fig_improve()
    fig_iou()
    fig_align()
    write_index(OUT, INDEX, "중간발표(8/14) 그림 인덱스")

if __name__ == "__main__":
    main()
