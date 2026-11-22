# -*- coding: utf-8 -*-
"""기획서 보강 그림 8장 — 목차별 빈 자리를 채운다

    uv run python src/analysis/make_figures_plan.py

산출 = 자료/발표그림/기획/
대장 = 문서/기획/이미지_자산대장_20260811.md 의 "🤖 내가 만들 목록"

그림 안에 넣는 글자 = 데이터 값 · 데이터 이름 · 축/단위 · 범례 뿐이다 (PRINCIPLES §7-6-b).
해석·주장은 슬라이드 본문이 맡는다.
"""
from __future__ import annotations

import sys as _sys

if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import glob
import json
import os

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Rectangle

from _deckstyle import (AMBER, BLUE, BODY, FILL, GREEN_LIGHT, HILITE, LINE,
                        MUTE, NAVY, RED, clean, make_save, write_index)
from _paths import ROOT

OUT = os.path.join(ROOT, "자료", "발표그림", "기획")
os.makedirs(OUT, exist_ok=True)


INDEX = []
save = make_save(OUT, INDEX, "기획")




def _box(ax, x, y, w, h, txt, sub="", fc="#FFFFFF", ec=LINE, tc=NAVY, fs=10.5):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.6,rounding_size=1.2",
                                fc=fc, ec=ec, lw=1.3))
    ax.text(x + w / 2, y + h / 2 + (1.5 if sub else 0), txt, ha="center", va="center",
            fontsize=fs, color=tc, fontweight="bold")
    if sub:
        ax.text(x + w / 2, y + h / 2 - 2.3, sub, ha="center", va="center",
                fontsize=8.2, color=MUTE)


def _arrow(ax, x1, y1, x2, y2, c=MUTE, lw=1.4):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                                 mutation_scale=13, color=c, lw=lw))


META = sorted(glob.glob(os.path.join(ROOT, "data", "03_derived", "algae",
                                     "*", "meta.json")))


# ══════════════════════════════════════════════════════════════════════
# 1. 처리 소요 — 현행 vs 우리                              (§1-4 · §5-2)
# ══════════════════════════════════════════════════════════════════════
def fig_time():
    ours = [json.load(open(p, encoding="utf-8"))["sec"] / 60 for p in META]
    med = float(np.median(ours))
    labs = ["현행 K-water\n촬영 → 산출", "우리 파이프라인\n촬영 → 산출"]
    lo, hi = 3 * 24 * 60, 16 * 24 * 60          # 3~16일 (분)

    fig, ax = plt.subplots(figsize=(6.8, 3.6))
    ax.barh([0], [hi], color=FILL, height=0.5)
    ax.barh([0], [lo], color=MUTE, height=0.5)
    ax.barh([1], [med], color=HILITE, height=0.5)
    ax.set_yticks([0, 1]); ax.set_yticklabels(labs, fontsize=10, color=BODY)
    ax.set_xscale("log")
    ax.set_xlim(1, 40000)
    ax.set_xticks([1, 10, 60, 1440, 10080, 23040])
    ax.set_xticklabels(["1분", "10분", "1시간", "1일", "1주", "16일"],
                       fontsize=9, color=BODY)
    ax.text(hi * 1.15, 0, "3 ~ 16일", va="center", fontsize=11,
            color=NAVY, fontweight="bold")
    ax.text(med * 1.3, 1, f"{med:.1f}분", va="center", fontsize=11,
            color=NAVY, fontweight="bold")
    ax.set_xlabel("소요 시간 (로그 눈금)", fontsize=10, color=BODY)
    ax.set_title(f"촬영 → 녹조분포도 산출 소요 · 우리 {len(ours)}개 촬영일 중앙값",
                 fontsize=11.5, color=NAVY, pad=12)
    clean(ax, grid="x")
    save(fig, "01_처리소요_비교.png", "촬영→산출 소요 · 현행 3~16일 vs 우리 5.1분",
         "기획서_v2 §2-8 (납품 타임스탬프) · data/03_derived/algae/*/meta.json")


# ══════════════════════════════════════════════════════════════════════
# 2. 반사율 보정 전후 — 물 화소 밴드값                          (§2-3)
# ══════════════════════════════════════════════════════════════════════
def fig_reflect():
    sys_ = os.path.join(ROOT, "src")
    if sys_ not in _sys.path:
        _sys.path.insert(0, sys_)
    from algae_ortho.frames import BANDS, Frames

    date, shot = "20230914", "IMG_0100_2.tif"
    out = {}
    for src in ("frames", "raw"):
        a = Frames(date, src).read(shot)
        if a is None:
            continue
        g, n = a[BANDS.index("Green")], a[BANDS.index("NIR")]
        w = np.isfinite(a).all(0) & ((g - n) / (g + n + 1e-12) > 0)
        out[src] = [float(np.nanmedian(a[i][w])) for i in range(5)]
    if len(out) < 2:
        print("  건너뜀 — 두 소스가 모두 필요"); return

    x = np.arange(5)
    w = 0.38
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 3.7))

    # ① 절대값 — 보정 이전 Green 이 반사율 상한 1.0 을 넘는다
    ax = axes[0]
    for i, (src, lab, c) in enumerate((("frames", "보정 이전", MUTE),
                                       ("raw", "보정 후", HILITE))):
        ax.bar(x + (i - 0.5) * w, out[src], w, color=c, label=lab)
    ax.axhline(1.0, color=RED, lw=1.3, ls=(0, (5, 3)))
    ax.text(4.45, 1.35, "반사율 상한 1.0", ha="right", fontsize=8.6, color=RED)
    ax.set_yscale("log"); ax.set_ylim(2e-4, 6.0)
    # 로그 눈금을 **평문**으로 — mathtext(10⁻³)는 한글 폰트에 마이너스 글리프가 없어 깨진다
    ax.set_yticks([1e-3, 1e-2, 1e-1, 1.0])
    ax.set_yticklabels(["0.001", "0.01", "0.1", "1"], fontsize=9, color=BODY)
    ax.set_xticks(x); ax.set_xticklabels(BANDS, fontsize=8.8, color=BODY, rotation=20)
    ax.set_ylabel("반사율 (로그 눈금)", fontsize=9.5, color=BODY)
    ax.set_title("절대값", fontsize=11, color=NAVY, pad=8)
    ax.legend(frameon=False, fontsize=9, loc="lower left")
    clean(ax)

    # ② 밴드비 — NDCI·기존식이 실제로 쓰는 것
    ax = axes[1]
    for i, (src, lab, c) in enumerate((("frames", "보정 이전", MUTE),
                                       ("raw", "보정 후", HILITE))):
        v = np.array(out[src], float)
        r = v / v[BANDS.index("Green")]
        b = ax.bar(x + (i - 0.5) * w, r, w, color=c, label=lab)
        for rr, q in zip(b, r):
            ax.text(rr.get_x() + rr.get_width() / 2, q + 0.03,
                    f"{q:.2f}", ha="center", fontsize=8.2, color=NAVY)
    ax.set_xticks(x); ax.set_xticklabels(BANDS, fontsize=8.8, color=BODY, rotation=20)
    ax.set_ylabel("Green 대비 비율", fontsize=9.5, color=BODY)
    ax.set_title("밴드비 (Green = 1)", fontsize=11, color=NAVY, pad=8)
    ax.set_ylim(0, 1.25)
    ax.legend(frameon=False, fontsize=9)
    clean(ax)

    fig.suptitle(f"물 화소 밴드별 반사율 · {date} {shot.rsplit('_', 1)[0]}",
                 fontsize=11.5, color=NAVY, y=1.02)
    fig.tight_layout()
    save(fig, "02_반사율_보정전후.png",
         "보정 전후 물 화소 밴드값 — 절대값과 밴드비",
         "src/algae_ortho/reflect.py · data/02_interim")


# ══════════════════════════════════════════════════════════════════════
# 3. 스컴 — 물마스크에서 탈락한다                                (§1-5)
# ══════════════════════════════════════════════════════════════════════
def fig_scum():
    """03_급소_스컴.md 실측표 — 물 vs 스컴후보의 NIR·NDWI."""
    rows = [("20220831", 0.1136, 0.3974, +0.356, -0.039),
            ("20220920", 0.0658, 0.8660, +0.647, -0.407),
            ("20230919", 0.0950, 0.3837, +0.327, -0.453)]
    d = [r[0] for r in rows]
    x = np.arange(len(rows))
    w = 0.36
    fig, axes = plt.subplots(1, 2, figsize=(9.0, 3.6))

    ax = axes[0]
    ax.bar(x - w / 2, [r[1] for r in rows], w, color=FILL, label="물")
    ax.bar(x + w / 2, [r[2] for r in rows], w, color=HILITE, label="스컴 후보")
    for i, r in enumerate(rows):
        ax.text(i - w / 2, r[1] + .02, f"{r[1]:.3f}", ha="center", fontsize=8.4, color=NAVY)
        ax.text(i + w / 2, r[2] + .02, f"{r[2]:.3f}", ha="center", fontsize=8.4, color=NAVY)
    ax.set_xticks(x); ax.set_xticklabels(d, fontsize=9, color=BODY)
    ax.set_ylabel("NIR 반사율", fontsize=9.5, color=BODY)
    ax.set_title("NIR", fontsize=11, color=NAVY, pad=8)
    ax.legend(frameon=False, fontsize=9)
    clean(ax)

    ax = axes[1]
    ax.bar(x - w / 2, [r[3] for r in rows], w, color=FILL, label="물")
    ax.bar(x + w / 2, [r[4] for r in rows], w, color=HILITE, label="스컴 후보")
    ax.axhline(0, color=RED, lw=1.4)
    ax.text(2.45, 0.03, "물마스크 임계 (NDWI = 0)", ha="right", fontsize=8.6,
            color=RED, fontweight="bold")
    for i, r in enumerate(rows):
        ax.text(i - w / 2, r[3] + .03, f"{r[3]:+.3f}", ha="center", fontsize=8.4, color=NAVY)
        ax.text(i + w / 2, r[4] - .07, f"{r[4]:+.3f}", ha="center", fontsize=8.4, color=NAVY)
    ax.set_xticks(x); ax.set_xticklabels(d, fontsize=9, color=BODY)
    ax.set_ylabel("NDWI", fontsize=9.5, color=BODY)
    ax.set_title("NDWI", fontsize=11, color=NAVY, pad=8)
    ax.set_ylim(-0.62, 0.78)
    ax.legend(frameon=False, fontsize=9, loc="upper right")
    clean(ax)

    fig.suptitle("물 vs 스컴 후보 — 밴드값 비교", fontsize=11.5, color=NAVY, y=1.02)
    fig.tight_layout()
    save(fig, "03_스컴_물마스크탈락.png",
         "스컴 후보는 NIR 이 높아 NDWI 가 음수 — 물마스크에서 탈락",
         "문서/기획/01_문제상황/03_급소_스컴.md")


# ══════════════════════════════════════════════════════════════════════
# 4. 지표 대응 관계                                             (§1-7)
# ══════════════════════════════════════════════════════════════════════
def fig_index_map():
    fig, ax = plt.subplots(figsize=(9.0, 3.4))
    ax.set_xlim(0, 100); ax.set_ylim(0, 40); ax.axis("off")

    _box(ax, 1, 22, 21, 13, "유해남조류 세포수", "cells/mL · 조류경보 법정기준", fc=GREEN_LIGHT)
    _box(ax, 1, 4, 21, 13, "색소 농도", "Chl-a · 피코시아닌 (µg/L)", fc=GREEN_LIGHT)
    _box(ax, 39, 13, 22, 13, "분광 반사율", "5밴드 · 드론이 재는 것")
    _box(ax, 71, 22, 27, 13, "분광지수 · 학습모델", "NDCI · Chl-a 식 · U-Net")
    _box(ax, 71, 4, 27, 13, "심각 구역 등급", "상위 5·10·30%")

    _arrow(ax, 22.4, 28.5, 38.6, 22.5)
    _arrow(ax, 22.4, 10.5, 38.6, 16.5)
    _arrow(ax, 61.4, 21.5, 70.6, 28.5)
    _arrow(ax, 84.5, 21.6, 84.5, 17.4)

    ax.text(30.5, 31.0, "실험실 계수", fontsize=8.4, color=MUTE, ha="center")
    ax.text(30.5, 7.6, "흡수·반사", fontsize=8.4, color=MUTE, ha="center")
    ax.text(66, 26.5, "계산", fontsize=8.4, color=MUTE, ha="center")
    ax.text(11.5, 38.2, "현장에서 재는 것", fontsize=9.4, color=BODY, ha="center")
    ax.text(50, 38.2, "드론이 재는 것", fontsize=9.4, color=BODY, ha="center")
    ax.text(84.5, 38.2, "우리가 내는 것", fontsize=9.4, color=BODY, ha="center")
    save(fig, "04_지표_대응관계.png", "세포수 · 색소농도 · 분광지수 · 등급의 대응",
         "기획서_v2 §1-7")


# ══════════════════════════════════════════════════════════════════════
# 5. greenalgae.tif 값 분포                                     (§2-8)
# ══════════════════════════════════════════════════════════════════════
def fig_greenalgae():
    import rasterio
    dates = ["20220831", "20220920", "20230904"]
    fig, ax = plt.subplots(figsize=(7.0, 3.6))
    drawn = 0
    for i, d in enumerate(dates):
        p = os.path.join(ROOT, "data", "01_raw", d, "Analysis", "greenalgae.tif")
        w = os.path.join(ROOT, "data", "01_raw", d, "Analysis", "ndwi_b.tif")
        if not (os.path.isfile(p) and os.path.isfile(w)):
            continue
        with rasterio.open(p) as s:
            st = max(max(s.height, s.width) // 900, 1)
            v = np.array(s.read(1)[::st, ::st], np.float32)
        with rasterio.open(w) as s:
            m = np.array(s.read(1)[::st, ::st], np.float32) > 30000
        m &= np.isfinite(v) & (v > 0)
        if m.sum() < 500:
            continue
        ax.hist(v[m], bins=np.logspace(-2, 2.6, 60), histtype="step", lw=1.8,
                color=[HILITE, AMBER, MUTE][i], label=f"{d}  (중앙 {np.median(v[m]):.2f})")
        drawn += 1
    if not drawn:
        plt.close(fig); print("  건너뜀 — greenalgae.tif 없음"); return
    ax.set_xscale("log")
    ax.set_xticks([0.01, 0.1, 1, 10, 100])
    ax.set_xticklabels(["0.01", "0.1", "1", "10", "100"], fontsize=9, color=BODY)
    ax.set_xlabel("greenalgae.tif 값 (물 화소)", fontsize=10, color=BODY)
    ax.set_ylabel("화소 수", fontsize=10, color=BODY)
    ax.set_title("K-water 납품 산출물 `greenalgae.tif` 값 분포",
                 fontsize=11.5, color=NAVY, pad=12)
    ax.legend(frameon=False, fontsize=9)
    clean(ax)
    save(fig, "05_greenalgae_값분포.png", "납품 산출물 값 분포 (물 화소 · 로그)",
         "data/01_raw/*/Analysis/greenalgae.tif")


# ══════════════════════════════════════════════════════════════════════
# 6. 두 수식 비교                                              (§4-5)
# ══════════════════════════════════════════════════════════════════════
def fig_formula():
    fig, ax = plt.subplots(figsize=(9.0, 3.6))
    ax.set_xlim(0, 100); ax.set_ylim(0, 44); ax.axis("off")

    # 박스는 테두리만 그리고 글자는 직접 배치한다 — _box 의 제목/부제와 겹치기 때문
    for x0, ttl, l1, l2 in (
            (1, "Chl-a 기존식 (K-water 회남)",
             "로그 반사율 5항  +  밴드비 8항  =  13항",
             "exp( 102.9 - 24.5·lnB - 90.7·lnG + 57.8·lnR + ... )"),
            (55, "NDCI (분광지수)", "밴드 2개  =  1항",
             "(RedEdge - Red) / (RedEdge + Red)")):
        ax.add_patch(FancyBboxPatch((x0, 24), 44, 17,
                                    boxstyle="round,pad=0.6,rounding_size=1.2",
                                    fc=GREEN_LIGHT, ec=LINE, lw=1.3))
        cx = x0 + 22
        ax.text(cx, 37.0, ttl, ha="center", fontsize=10.4, color=NAVY, fontweight="bold")
        ax.text(cx, 32.0, l1, ha="center", fontsize=9.4, color=BODY)
        ax.text(cx, 27.5, l2, ha="center", fontsize=8.2, color=MUTE)

    rows = [("사용 밴드", "5", "2"),
            ("계수 개수", "13", "0"),
            ("절대 반사율 필요", "예", "아니오"),
            ("실측 AUC (피코시아닌)", "0.682", "0.765")]
    for i, (k, a, b) in enumerate(rows):
        y = 18 - i * 4.6
        ax.text(50, y, k, ha="center", fontsize=8.8, color=BODY)
        ax.text(23, y, a, ha="center", fontsize=9.6, color=NAVY, fontweight="bold")
        ax.text(77, y, b, ha="center", fontsize=9.6, color=NAVY, fontweight="bold")
        if i < len(rows) - 1:
            ax.plot([6, 94], [y - 2.3, y - 2.3], color=LINE, lw=0.9)
    save(fig, "06_두수식_비교.png", "Chl-a 기존식 vs NDCI — 구조와 실측 성능",
         "기획서_v2 §4-5 · data/03_derived/judge_compare/")


# ══════════════════════════════════════════════════════════════════════
# 7. 정사영상 산출 실적                                          (§8)
# ══════════════════════════════════════════════════════════════════════
def fig_ortho_stats():
    """촬영일별 처리 시간 — 1단.

    2단(처리시간 + 피복률)으로 그렸다가 1단으로 줄였다. 슬라이드 자리가 가로로 길어
    (8.8 × 1.85 inch) 2단을 넣으면 축 라벨이 서로 잘린다. 피복률은 발표의 요지가 아니다.
    """
    ms = [json.load(open(p, encoding="utf-8")) for p in META]
    ms.sort(key=lambda m: m["date"])
    d = [m["date"][2:] for m in ms]
    sec = [m["sec"] / 60 for m in ms]
    x = np.arange(len(ms))
    med = float(np.median(sec))

    fig, ax = plt.subplots(figsize=(9.4, 2.2))
    ax.bar(x, sec, color=FILL, width=0.66)
    ax.axhline(med, color=HILITE, lw=1.4, ls=(0, (5, 3)))
    ax.text(len(ms) - 0.4, med + 0.25, f"중앙 {med:.1f}분", ha="right",
            fontsize=10, color=HILITE, fontweight="bold")
    ax.set_ylabel("처리 시간 (분)", fontsize=9.5, color=BODY)
    ax.set_xticks(x)
    ax.set_xticklabels(d, fontsize=8, color=BODY, rotation=60)
    ax.set_ylim(0, max(sec) * 1.22)
    clean(ax)
    save(fig, "07_정사영상_산출실적.png",
         f"촬영일별 처리 시간 — {len(ms)}일 · 중앙 {med:.1f}분",
         "data/03_derived/algae/*/meta.json")


# ══════════════════════════════════════════════════════════════════════
# 8. 마일스톤                                                   (§10)
# ══════════════════════════════════════════════════════════════════════
def fig_milestone():
    ms = [("6/25", "OT"), ("7/16", "EDA 발표"), ("8/14", "중간발표"),
          ("8/29", "PoC 발표"), ("9월 초", "챌린지")]
    fig, ax = plt.subplots(figsize=(9.0, 2.2))
    ax.set_xlim(-0.6, len(ms) - 0.4); ax.set_ylim(-1.1, 1.2); ax.axis("off")
    ax.plot([-0.3, len(ms) - 0.7], [0, 0], color=LINE, lw=2.4, zorder=1)
    for i, (dt, nm) in enumerate(ms):
        cur = (dt == "8/14")
        ax.scatter([i], [0], s=230 if cur else 150, zorder=3,
                   color=HILITE if cur else FILL,
                   edgecolor=NAVY if cur else MUTE, lw=1.5)
        ax.text(i, 0.42, dt, ha="center", fontsize=10.5, color=NAVY,
                fontweight="bold" if cur else "normal")
        ax.text(i, -0.55, nm, ha="center", fontsize=9.4,
                color=NAVY if cur else BODY, fontweight="bold" if cur else "normal")
    save(fig, "08_마일스톤.png", "일정 — 8/14 중간발표 · 8/29 PoC · 9월 초 챌린지",
         "기획서_v2 §10-2")


# ══════════════════════════════════════════════════════════════════════
# 9·10. AI Hub 정답점 — 위치와 농도 분포                      (§15)
# ══════════════════════════════════════════════════════════════════════
# 구 그림 두 장(`aihub_정답점_지도.png` · `chla_히스토그램.png`)은 이 덱의 양식이 아니라
# 흰 배경 · 청록 팔레트로 남아 있었다. 같은 자료에서 덱 양식으로 다시 그린다.
_HUB = os.path.join(ROOT, "자료", "aihub_features.csv")


def _hub():
    import pandas as pd
    h = pd.read_csv(_HUB)
    h["date"] = h["date"].astype(str)
    ours = {os.path.basename(os.path.dirname(p)) for p in META}
    h["ours"] = h["date"].isin(ours)
    return h


def fig_hub_hist():
    h = _hub()
    o = h[h["ours"]]
    fig, ax = plt.subplots(figsize=(11.93, 2.4))
    ax.hist(o["chla"].dropna(), bins=45, color=FILL, edgecolor="#F7F7F7", lw=0.4)
    med = float(o["chla"].median())
    ax.axvline(med, color=AMBER, lw=1.6, ls=(0, (5, 3)))
    ax.text(med * 1.12, ax.get_ylim()[1] * 0.88, f"중앙 {med:.1f}",
            fontsize=9.5, color=AMBER, fontweight="bold")
    ax.set_xlabel("실측 Chl-a (mg/m³)", fontsize=9.5, color=BODY)
    ax.set_ylabel("점 수", fontsize=9.5, color=BODY)
    ax.tick_params(labelsize=8.5)
    clean(ax)
    save(fig, "10_정답점_농도분포.png",
         f"우리 촬영일 실측점의 Chl-a 분포 ({len(o):,}점)",
         "자료/aihub_features.csv")




# ══════════════════════════════════════════════════════════════════════
# 11. 반사판 사진의 정체 — 24일에 2019년 사진 2장을 복사해 넣었다
# ══════════════════════════════════════════════════════════════════════
# 근거 = IMG_0000_1.tif 의 md5(첫 1 MB) 가 24일 통틀어 2종뿐이고,
#        그 2종의 EXIF DateTime 이 2019-07-22 / 2019-08-26 이며
#        DLS 시리얼(DL03-1711030-SC / DL06-1829263-SC)이
#        촬영 장비 4종(DA05-2124663-MS · DA03-2002389-MS ·
#        DL03-1651126-SC · DA03-2002341-MS) 과 하나도 겹치지 않는다.


def fig_panel_forensic():
    """반사판 사진 24일분의 정체 — 실제 해시 매핑을 읽어 그린다."""
    src = os.path.join(ROOT, "data", "03_derived", "반사판_정체.json")
    j = json.load(open(src, encoding="utf-8"))
    rows = j["촬영일별"]
    order = sorted({r["md5_1MB"] for r in rows},
                   key=lambda h: -j["해시별 촬영일수"][h])
    meta = j["메타(해시별)"]

    fig, ax = plt.subplots(figsize=(7.6, 3.0))
    ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.axis("off")

    ax.text(2, 92, "촬영일별 반사판 사진 파일", fontsize=11.5, color=NAVY, fontweight="bold")
    ax.text(2, 84, f"{j['촬영일수']}일 · 서로 다른 파일 {j['해시 종류']}종", fontsize=9.5, color=BODY)

    n = len(rows)
    bw, gap, x0, y0, bh = 3.35, 0.55, 2, 62, 9
    for i, r in enumerate(rows):
        k = order.index(r["md5_1MB"])
        ax.add_patch(Rectangle((x0 + i * (bw + gap), y0), bw, bh,
                               facecolor=(NAVY if k == 0 else FILL),
                               edgecolor=LINE, lw=0.8))
    n22 = sum(1 for r in rows if r["촬영일"].startswith("2022"))
    ax.text(x0, y0 - 7.5, f"2022년 {n22}일", fontsize=8.5, color=MUTE)
    ax.text(x0 + n22 * (bw + gap), y0 - 7.5, f"2023년 {n - n22}일", fontsize=8.5, color=MUTE)

    for k, h in enumerate(order):
        y = 36 - k * 19
        m = meta.get(h, {})
        ax.add_patch(Rectangle((2, y), 5.5, 9,
                               facecolor=(NAVY if k == 0 else FILL),
                               edgecolor=LINE, lw=0.8))
        ax.text(10.5, y + 4.5, f"파일 {chr(65 + k)}", fontsize=10.5, color=NAVY,
                fontweight="bold", va="center")
        ax.text(23, y + 4.5, f"{j['해시별 촬영일수'][h]}일에 동일", fontsize=10,
                color=BODY, va="center")
        ax.text(42, y + 4.5, "EXIF " + m.get("EXIF DateTime", "")[:10].replace(":", "-"),
                fontsize=10, color=NAVY, fontweight="bold", va="center")
        ax.text(64, y + 4.5, m.get("Model", ""), fontsize=9.5, color=BODY, va="center")
        ax.text(78, y + 4.5, m.get("DLS:Serial", ""), fontsize=9.5, color=BODY, va="center")

    ax.text(2, 6, "촬영 장비", fontsize=9.5, color=MUTE)
    ax.text(16, 6, " · ".join(j["촬영 장비 DLS 시리얼(본 촬영분)"]),
            fontsize=9, color=BODY)

    save(fig, "11_반사판_정체.png",
         f"반사판 사진 {j['촬영일수']}일분이 파일 {j['해시 종류']}종의 복사본 — "
         "EXIF 촬영일시가 2019년이고 DLS 시리얼도 촬영 장비와 불일치",
         "data/03_derived/반사판_정체.json")



# ══════════════════════════════════════════════════════════════════════
# 12. 조기탐지 실패 시 확산 과정                                  (§01)
# ══════════════════════════════════════════════════════════════════════
def fig_spread():
    """며칠 방치되면 어떻게 번지는지 — 6단계 타임라인.

    문헌·현장 관측을 정리한 **모식도**이지 우리 실측이 아니다. 캡션에 그렇게 적는다.
    """
    stages = [
        ("DAY 1", "초기 발생", ["일부 수역에서 국지적 발생", "영양염류 유입"]),
        ("DAY 2", "농도 증가", ["수온·일조 조건이 맞으면 빠르게 증식", "표층에 얇은 띠로 출현"]),
        ("DAY 3", "이동 · 집적", ["바람·수류를 따라 이동", "만곡부·연안에 집적"]),
        ("DAY 4", "고농도 수역 확대", ["지속 증식으로 고농도 수역 형성", "부력 조절로 수면에 집적"]),
        ("DAY 5", "심화 · 2차 영향", ["용존산소 저하 · pH 상승", "독소(마이크로시스틴) 생성"]),
        ("DAY 6~", "광범위한 피해", ["정수장 운영 차질 · 취수 중단 가능", "생태계 교란 · 어류 폐사"]),
    ]
    fig, ax = plt.subplots(figsize=(11.8, 4.6))
    ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.axis("off")

    n = len(stages)
    bw, gap = 14.6, 2.4
    x0 = 1.0
    for i, (day, ttl, lines) in enumerate(stages):
        x = x0 + i * (bw + gap)
        # 진행될수록 짙어지는 막대 — 흑백에서 심각도를 명도로 준다
        tone = ["#EFEFEF", "#DCDCDC", "#C4C4C4", "#A6A6A6", "#7A7A7A", "#3C3C3C"][i]
        ax.add_patch(Rectangle((x, 58), bw, 16, facecolor=tone, edgecolor=LINE, lw=0.8))
        ax.text(x + bw / 2, 66, day, ha="center", va="center", fontsize=10.5,
                color=("#FFFFFF" if i >= 4 else NAVY), fontweight="bold")
        ax.text(x + bw / 2, 79, ttl, ha="center", fontsize=11, color=NAVY, fontweight="bold")
        # 칸 폭이 좁아 문구가 옆 칸을 침범한다 → 12자 단위로 강제 줄바꿈
        import textwrap
        wrapped = chr(10).join(chr(10).join(textwrap.wrap(t, 13)) for t in lines)
        ax.text(x + bw / 2, 53, wrapped, ha="center", va="top",
                fontsize=8.2, color=BODY, linespacing=1.55)
        if i < n - 1:
            ax.annotate("", xy=(x + bw + gap - 0.5, 66), xytext=(x + bw + 0.5, 66),
                        arrowprops=dict(arrowstyle="-|>", color=MUTE, lw=1.2))

    ax.plot([1, 99], [30, 30], color=LINE, lw=1)
    ax.text(1, 24, "확산 요인", fontsize=9.5, color=NAVY, fontweight="bold")
    why = ["바람 — 표면 흐름", "수체 흐름 — 유입수·방류", "와류·지형 — 만곡부 집적",
           "환경 지속 — 수온·일조", "부력 조절 — 남조류 부상"]
    for i, t in enumerate(why):
        ax.text(13 + i * 17.4, 24, t, fontsize=8.2, color=BODY)

    ax.plot([1, 99], [14, 14], color=LINE, lw=1)
    ax.text(1, 8, "주요 영향", fontsize=9.5, color=NAVY, fontweight="bold")
    eff = ["정수 처리 비용 증가", "취수 제한·중단", "어류 폐사·서식지 파괴",
           "악취 민원", "대응 비용·지역경제"]
    for i, t in enumerate(eff):
        ax.text(13 + i * 17.4, 8, t, fontsize=8.2, color=BODY)

    save(fig, "12_확산과정.png",
         "조기탐지가 안 될 때의 확산 과정 (모식도 — 문헌·현장 관측 정리, 우리 실측 아님)",
         "환경부 조류경보제 운영 자료 · 국립환경과학원 남조류 생태 문헌")


# ══════════════════════════════════════════════════════════════════════
# 13. 1차 학습 모델 구조도                                        (§04)
# ══════════════════════════════════════════════════════════════════════
def fig_arch():
    """U-Net 과 Attention U-Net 의 차이를 한 장으로."""
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 3.6))

    def unet(ax, att):
        ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.axis("off")
        # 인코더 4단 · 디코더 4단 · 가운데 병목
        enc = [(8, 74, 10, 18), (20, 66, 10, 14), (32, 60, 10, 10), (44, 56, 10, 7)]
        dec = [(56, 56, 10, 7), (68, 60, 10, 10), (80, 66, 10, 14), (90, 74, 8, 18)]
        for i, (x, y, w, h) in enumerate(enc):
            ax.add_patch(Rectangle((x, y - h), w, h, facecolor=FILL, edgecolor=NAVY, lw=1.1))
            ax.text(x + w / 2, y - h - 4, f"{32 * 2 ** i}", ha="center", fontsize=7.5, color=MUTE)
        for i, (x, y, w, h) in enumerate(dec):
            ax.add_patch(Rectangle((x, y - h), w, h, facecolor="#FFFFFF", edgecolor=NAVY, lw=1.1))
        # skip 연결
        for i in range(4):
            xe, ye, we, he = enc[i]
            xd, yd, wd, hd = dec[3 - i]
            ymid = ye - he / 2
            if att:
                # 게이트를 skip 선마다 다른 x 에 둔다 — 같은 자리에 겹치면 한 덩어리로 보인다
                gx = xe + we + (xd - xe - we) * (0.30 + 0.13 * i)
                ax.plot([xe + we, gx - 2.0], [ymid, ymid], color=MUTE, lw=1.0)
                ax.plot([gx + 2.0, xd], [ymid, yd - hd / 2], color=MUTE, lw=1.0)
                ax.add_patch(Rectangle((gx - 2.0, ymid - 1.6), 4.0, 3.2,
                                       facecolor=NAVY, edgecolor=NAVY, lw=0))
            else:
                ax.plot([xe + we, xd], [ymid, yd - hd / 2], color=MUTE, lw=1.0, ls=(0, (3, 2)))
        ax.text(8, 84, "입력 5채널", fontsize=9, color=NAVY, fontweight="bold")
        ax.text(90, 84, "출력 1채널", fontsize=9, color=NAVY, fontweight="bold", ha="right")
        ax.text(50, 30, "인코더 → 병목 → 디코더", ha="center", fontsize=8.5, color=MUTE)
        if att:
            ax.add_patch(Rectangle((12, 16.4), 4.0, 3.2, facecolor=NAVY, edgecolor=NAVY, lw=0))
            ax.text(20, 18, "Attention Gate — 넘겨줄 특징에 가중치를 매긴다",
                    fontsize=8.5, color=BODY, va="center")
        else:
            ax.plot([11, 17], [18, 18], color=MUTE, lw=1.0, ls=(0, (3, 2)))
            ax.text(20, 18, "skip 연결 — 인코더 특징을 그대로 넘긴다",
                    fontsize=8.5, color=BODY, va="center")
        ax.set_title("Attention U-Net" if att else "U-Net",
                     fontsize=12, color=NAVY, fontweight="bold", pad=6)

    unet(axes[0], False)
    unet(axes[1], True)
    save(fig, "13_모델구조도.png",
         "1차 학습 모델 두 종 — 차이는 skip 연결에 Attention Gate 가 붙는지",
         "data/05_models/1차_학습결과/ 체크포인트 구조")


def main():
    print(f"산출 → {os.path.relpath(OUT, ROOT)}")
    for f in (fig_time, fig_reflect, fig_scum, fig_index_map,
              fig_greenalgae, fig_formula, fig_ortho_stats, fig_milestone,
              fig_hub_hist, fig_panel_forensic,
              fig_spread, fig_arch):
        try:
            f()
        except Exception as ex:
            print(f"  실패 {f.__name__}: {type(ex).__name__}: {ex}")
    write_index(OUT, INDEX, "기획서 보강 그림 인덱스")

if __name__ == "__main__":
    main()
