# -*- coding: utf-8 -*-
"""
0810 기획서·발표용 그림 생성 — 전부 실측 산출물에서만 그린다.

출력 = 자료/발표그림/0810/*.png
근거 = data/03_derived/official_vs_model/결과.json · 결과_attunet.json
       data/03_derived/compare3/결과.json
       data/03_derived/label_stats.json
       문서/기획/01_문제상황/과거보고서/2019보고서 재계산값(코드 내 상수 — 출처 주석 명기)

실행 : python src/analysis/make_figures_0810.py
"""
import os
import json
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from _paths import ROOT
# 색·폰트는 발표 덱 공통 양식 하나만 쓴다 (2026-08-12 통일).
# 여기서 따로 정의하던 청록 계열 4색은 폐기 — 슬라이드 배경과 어긋나 그림이 흰 네모로 떴다.
from _deckstyle import (BG, NAVY, BODY, MUTE, LINE, RED, BLUE, AMBER,  # noqa: F401
                        save_fig)

OUT = os.path.join(ROOT, "자료", "발표그림", "0810")
os.makedirs(OUT, exist_ok=True)

# 이 파일의 옛 이름을 공통 양식 색으로 이어 붙인다 (호출부 68곳을 건드리지 않기 위함)
TEAL = BLUE       # 주 계열 — 짙은 보라
ALGAE = BLUE      # 라벨 녹조비율 막대

D = os.path.join(ROOT, "data", "03_derived")
# 1차 모델 = 팀 5,000장 라벨로 학습한 UNet(τ=0.3) · AttUNet(τ=0.1)
UNET = json.load(open(os.path.join(D, "official_vs_model", "결과.json"), encoding="utf-8"))
ATT = json.load(open(os.path.join(D, "official_vs_model", "결과_attunet.json"), encoding="utf-8"))

# 1차 모델의 촬영일 분할 (data/05_models/1차_학습결과/분석_1차학습결과_20260809.md §2)
V1_VAL = {"20220920", "20230910"}
V1_TEST = {"20220831", "20230919"}
C3 = json.load(open(os.path.join(D, "compare3", "결과.json"), encoding="utf-8"))

INDEX = []          # (파일명, 캡션, 근거)


def clean(ax, grid="y"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(LINE)
    ax.tick_params(colors=BODY, length=0)
    if grid:
        ax.grid(axis=grid, color=LINE, lw=0.8)
        ax.set_axisbelow(True)


def save(fig, name, caption, source):
    # 슬라이드 위 그림 자리(`자료/발표그림/슬롯규격.json`)가 있으면 그 크기 그대로 저장한다
    save_fig(fig, os.path.join(OUT, name), f"0810/{name}")
    INDEX.append((name, caption, source))
    print(f"  저장 {name}")


def auc(rec):
    return rec["B. AUC(이진화 없음)"]["상위 10%"]


# ── 01. 회남 유해남조류 1주 35% 증가 ────────────────────────────
def fig01():
    d, v = ["7/30", "8/3", "8/6"], [20000, 23000, 27000]
    fig, ax = plt.subplots(figsize=(5.0, 3.1))
    b = ax.bar(d, v, color=["#C9C9C9", "#8A8A8A", NAVY], width=0.55)
    for r, x in zip(b, v):
        ax.text(r.get_x() + r.get_width() / 2, x + 700, f"{x:,}",
                ha="center", fontsize=13, color=NAVY, fontweight="bold")
    ax.annotate("", xy=(2, 29200), xytext=(0, 22200),
                arrowprops=dict(arrowstyle="->", color=NAVY, lw=1.6,
                                connectionstyle="arc3,rad=-0.18"))
    ax.text(1.0, 30600, "+35%", ha="center", fontsize=13, color=NAVY, fontweight="bold")
    ax.set_ylim(0, 33500)
    ax.set_ylabel("유해남조류 (cells/mL)", fontsize=10, color=BODY)
    ax.set_title("대청호 회남수역 · 2026년 7~8월", fontsize=11, color=NAVY, pad=10)
    clean(ax)
    save(fig, "01_회남_남조류_1주35퍼_증가.png",
         "대청호 회남수역 유해남조류 3개 시점 — 1주일에 35% 증가",
         "자료/뉴스스크랩/2026-08_대청호_녹조_경계.md (KBS·연합뉴스TV 보도)")


# ── 02. 선행 회귀식 — 심각할수록 과소예측 ──────────────────────
def fig02():
    # 출처 = 2019 §5.3.3 검증표 400쌍 재계산 (src/analysis/parse_2019_validation.py)
    lab = ["~10", "10~25", "25~50", "50~100", "100+"]
    ratio = [1.212, 0.893, 0.797, 0.721, 0.214]
    n = [193, 146, 38, 15, 8]
    col = [MUTE, MUTE, MUTE, MUTE, RED]
    fig, ax = plt.subplots(figsize=(6.4, 3.2))
    b = ax.bar(lab, ratio, color=col, width=0.6)
    ax.axhline(1.0, color=NAVY, lw=1.4)
    ax.text(4.45, 1.03, "정확 = 1.0", ha="right", fontsize=9, color=NAVY)
    for r, x, c in zip(b, ratio, n):
        ax.text(r.get_x() + r.get_width() / 2, x + 0.04, f"{x:.3f}",
                ha="center", fontsize=11, color=NAVY, fontweight="bold")
        ax.text(r.get_x() + r.get_width() / 2, 0.055, f"n={c}",
                ha="center", fontsize=8.5, color="white")
    ax.set_ylim(0, 1.45)
    ax.set_ylabel("예측 ÷ 실측 (중앙)", fontsize=10, color=BODY)
    ax.set_xlabel("실측 Chl-a 구간 (mg/m³)", fontsize=10, color=BODY)
    clean(ax)
    save(fig, "02_선행_구간별_과소예측.png",
         "2019 사업 검증 400쌍 — 농도가 높을수록 예측/실측 비가 떨어진다 (100+ 구간 0.214)",
         "2019 「녹조 모니터링 및 분석기술 개발」 §5.3.3 검증표 재계산 · src/analysis/parse_2019_validation.py")


# ── 03. 촬영일별 AUC — 1차 UNet vs 식② ─────────────────────────
def fig03():
    dates = [r["촬영일"] for r in UNET]
    m = [auc(r)["모델 AUC"] for r in UNET]
    s = [auc(r)["식② AUC"] for r in UNET]
    x = np.arange(len(dates))
    fig, ax = plt.subplots(figsize=(9.6, 3.4))
    ax.axhline(0.5, color=RED, ls="--", lw=1.1)
    ax.text(len(dates) - 0.4, 0.515, "무작위 0.5", ha="right", fontsize=9, color=RED)
    ax.vlines(x, np.minimum(m, s), np.maximum(m, s), color=LINE, lw=2)
    ax.scatter(x, s, s=44, color=MUTE, zorder=3,
               label=f"식② NDCI (중앙 {np.median(s):.3f})")
    ax.scatter(x, m, s=52, color=TEAL, zorder=4,
               label=f"1차 UNet τ=0.3 (중앙 {np.median(m):.3f})")
    ti = [i for i, d in enumerate(dates) if d in V1_TEST]
    ax.scatter([x[i] for i in ti], [m[i] for i in ti], s=150, facecolor="none",
               edgecolor=NAVY, lw=1.8, zorder=5, label="1차 모델 테스트셋")
    w = int(np.argmin(m))
    ax.annotate(f"{dates[w]} 대발생일\n최저 {m[w]:.3f}", (w, m[w]),
                xytext=(w + 1.2, 0.60), fontsize=9.5, color=RED,
                arrowprops=dict(arrowstyle="-", color=RED, lw=1))
    ax.set_xticks(x)
    ax.set_xticklabels([d[2:] for d in dates], rotation=90, fontsize=7.5)
    ax.set_ylim(0.45, 1.02)
    ax.set_ylabel("AUC (기관 상위 10% 기준)", fontsize=10, color=BODY)
    ax.legend(frameon=False, fontsize=10, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 1.22))
    clean(ax)
    save(fig, "03_촬영일별_AUC_1차모델.png",
         "1차 UNet 의 촬영일별 AUC — 중앙 %.3f · 24일 전량 무작위(0.5) 초과 · 식② NDCI 중앙 %.3f"
         % (np.median(m), np.median(s)),
         "data/03_derived/official_vs_model/결과.json  B. AUC(이진화 없음)")


# ── 04. 농도 구간별 검출률 — 1차 UNet · AttUNet · 식② ──────────
def fig04():
    bins = ["0~1", "1~2", "2~3", "3~5", "5~10", "10~15", "15~25", "25+"]

    def med(dat, key):
        return [float(np.median([r["A. 농도 구간별 검출률"][b][key]
                                 for r in dat if b in r["A. 농도 구간별 검출률"]])) for b in bins]

    u, a, s2 = med(UNET, "모델 검출률%"), med(ATT, "모델 검출률%"), med(UNET, "식② 검출률%")
    x = np.arange(len(bins))
    fig, ax = plt.subplots(figsize=(6.6, 3.4))
    ax.plot(x, s2, "-o", color=MUTE, lw=2.0, ms=6, label="식② NDCI (임계 0.10)")
    ax.plot(x, a, "--o", color="#9BC4C8", lw=2.0, ms=6, label="1차 AttUNet (τ=0.1)")
    ax.plot(x, u, "-o", color=TEAL, lw=2.6, ms=7.5, label="1차 UNet (τ=0.3)")
    for i, v in enumerate(u):
        ax.text(i, v + 3.5, f"{v:.0f}", ha="center", fontsize=9, color=TEAL, fontweight="bold")
    ax.set_xticks(x); ax.set_xticklabels(bins, fontsize=9)
    ax.set_xlabel("기관 Chl-a 구간 (mg/m³)", fontsize=10, color=BODY)
    ax.set_ylabel("검출률 % (24일 중앙값)", fontsize=10, color=BODY)
    ax.set_ylim(0, 90)
    ax.legend(frameon=False, fontsize=9.5, loc="upper left")
    clean(ax)
    save(fig, "04_농도구간별_검출률_1차모델.png",
         "농도 구간별 검출률 24일 중앙값 — 1차 UNet 은 저농도 %.1f%% → 25+ %.1f%%, "
         "식② NDCI 는 %.1f%% → %.1f%% 로 고농도에서 더 가파르다" % (u[0], u[-1], s2[0], s2[-1]),
         "data/03_derived/official_vs_model/결과.json · 결과_attunet.json  A. 농도 구간별 검출률")


# ── 05. 위치 일치도 IoU ────────────────────────────────────────
def fig05():
    def med(dat, who, kind):
        return float(np.median([r["C. 분위수 임계 대조"]["상위 10%"][who][kind] for r in dat]))
    lab, val, col = [], [], []
    for who, name, c in [("식②(면적정합)", "식② NDCI\n(면적정합)", MUTE),
                         ("모델(면적정합)", "신모델\n(면적정합)", TEAL),
                         ("모델(운영 τ)", "신모델\n(운영 τ=0.5)", TEAL),
                         ("식②(운영 0.10)", "식② NDCI\n(운영 0.10)", MUTE)]:
        lab.append(name); val.append(med(UNET, who, "IoU")); col.append(c)
    fig, ax = plt.subplots(figsize=(5.8, 3.0))
    b = ax.barh(lab[::-1], val[::-1], color=col[::-1], height=0.58)
    for r, v in zip(b, val[::-1]):
        ax.text(v + 0.012, r.get_y() + r.get_height() / 2, f"{v:.3f}",
                va="center", fontsize=11, color=NAVY, fontweight="bold")
    ax.set_xlim(0, 0.52)
    ax.set_xlabel("기관 상위 10% 와의 IoU (24일 중앙)", fontsize=10, color=BODY)
    clean(ax, grid="x")
    ax.tick_params(axis="y", labelsize=9)
    save(fig, "05_위치일치도_IoU.png",
         "기관 상위 10% 와의 위치 일치도 — 면적을 맞춰도 IoU 0.3 안팎에 그친다",
         "data/03_derived/official_vs_model/결과.json  C. 분위수 임계 대조")


# ── 06. 라벨 규칙 재설계 전후 녹조 비율 ────────────────────────
def fig06():
    """현행 라벨 비율은 label_stats.json 에서 직접 집계한다(하드코딩 금지).
    구 라벨 12.87% 는 1차 학습 체크포인트 n_pos 역산값이라 재계산 불가 → 상수."""
    ls = json.load(open(os.path.join(D, "label_stats.json"), encoding="utf-8"))
    frames = sum(x["frames"] for x in ls)
    cur = sum(x["algae"] * x["frames"] for x in ls) / frames      # 프레임 가중 평균
    lo = min(x["algae"] for x in ls)
    hi = max(x["algae"] for x in ls)
    old = 12.87

    fig, ax = plt.subplots(figsize=(5.0, 3.0))
    lab, val = ["구 라벨\n(1차 학습)", "현행 규칙 라벨\n(재설계)"], [old, cur]
    b = ax.bar(lab, val, color=[RED, ALGAE], width=0.5)
    for r, v in zip(b, val):
        ax.text(r.get_x() + r.get_width() / 2, v + 0.4, f"{v:.2f}%",
                ha="center", fontsize=14, color=NAVY, fontweight="bold")
    ax.errorbar(1, cur, yerr=[[cur - lo], [hi - cur]], fmt="none",
                ecolor=NAVY, capsize=6, lw=1.4)
    ax.text(1.30, hi, f"촬영일별\n{lo:.2f} ~ {hi:.2f}%", fontsize=9,
            color=BODY, va="center")
    ax.set_ylim(0, 15.5)
    ax.set_ylabel("정답의 녹조 화소 비율 (전체 화소 기준)", fontsize=10, color=BODY)
    ax.tick_params(axis="x", labelsize=9.5)
    clean(ax)
    save(fig, "06_라벨_녹조비율_전후.png",
         "학습 정답의 녹조 화소 비율 — 구 라벨 %.2f%% → 현행 규칙 라벨 %.2f%% "
         "(촬영일별 %.2f ~ %.2f%%)" % (old, cur, lo, hi),
         "현행 = data/03_derived/label_stats.json (24일 · %d 프레임 · 프레임 가중) · "
         "구 라벨 = 1차 학습 체크포인트 n_pos 역산(재계산 불가) — 두 값의 산출 기준이 달라 배수는 참고치"
         % frames)


# ── 07. 스컴 후보 검출률 (24일 전량) ───────────────────────────
def fig07():
    """방법별 촬영일 24개를 점으로 흩고 중앙값을 굵게.

    구 버전은 4일치 세로 막대였는데 재산출로 24일이 되면서 막대가 읽히지 않게 됐다.
    검출률이 0.0% ~ 90%대까지 3자릿수 범위라 **로그 축**을 쓴다.
    """
    K = "② 스컴후보 검출%(운영)"
    rows = [("식① 회남 (현행 운영식)", "식① 회남", RED),
            ("기관 산출물", "기관 실물", MUTE),
            ("1차 UNet", "UNet 모델", AMBER),
            ("식② NDCI", "식② NDCI", BLUE)]
    FLOOR = 0.01                      # 로그 축에 0 을 놓을 수 없어 바닥으로 모은다

    fig, ax = plt.subplots(figsize=(6.9, 3.0))
    for i, (label, key, col) in enumerate(rows):
        v = np.array([r["방법"][key][K] for r in C3], dtype=float)
        y = len(rows) - 1 - i
        rng = np.random.default_rng(0)
        ax.scatter(np.clip(v, FLOOR, None), y + rng.uniform(-0.16, 0.16, v.size),
                   s=28, color=col, alpha=0.7, lw=0, zorder=3)
        med = float(np.median(v))
        ax.scatter([max(med, FLOOR)], [y], s=150, marker="|", color=col, lw=3, zorder=4)
        ax.text(max(med, FLOOR), y + 0.30, f"{med:.2f}", ha="center",
                fontsize=10, color=NAVY, fontweight="bold")

    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in reversed(rows)], fontsize=10, color=NAVY)
    ax.set_xscale("log")
    ax.set_xlim(FLOOR * 0.7, 200)
    ax.set_xticks([0.01, 0.1, 1, 10, 100])
    ax.set_xticklabels(["0(→0.01)", "0.1", "1", "10", "100"], fontsize=9)
    ax.set_xlabel("스컴 후보 검출률 % (촬영일 24개 · 굵은 눈금 = 중앙값)",
                  fontsize=10, color=BODY)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    clean(ax, grid="x")
    save(fig, "07_스컴후보_검출률_예비4일.png",
         "스컴 후보 검출률 (24개 촬영일 전량) — 현행 운영식 식① 은 중앙 0.03%, 24일 중 16일이 0.5% 미만",
         "data/03_derived/compare3/결과.json · 스컴 후보 = 물에 둘러싸인 NDWI≤0 구멍(≤200,000화소)")




# ── 08·09. 분포도 실물 4분할 (기관vs모델 PDF 8쪽에서 추출) ─────
def fig08_maps():
    try:
        import pymupdf
    except ImportError:
        print("  pymupdf 없음 — 분포도 추출 생략")
        return
    pdf = os.path.join(D, "official_vs_model", "기관vs모델_24일_20260810.pdf")
    if not os.path.exists(pdf):
        print("  분포도 PDF 없음 — 생략")
        return
    pg = pymupdf.open(pdf)[7]          # 8쪽 = 분포도 4분할 3행
    jobs = [
        ("08_분포도_20220831.png", (100, 60, 750, 246),
         "20220831 4분할 — RGB · 기관 Chl-a 상위10% · 모델 확률 · 모델 이진(τ=0.3)"),
        ("09_분포도_20230904.png", (80, 258, 762, 404),
         "20230904 대발생일 4분할 — 모델 확률이 물 전체를 양성으로 포화"),
    ]
    for name, rect, cap in jobs:
        pg.get_pixmap(dpi=300, clip=pymupdf.Rect(*rect)).save(os.path.join(OUT, name))
        INDEX.append((name, cap,
                      "data/03_derived/official_vs_model/기관vs모델_24일_20260810.pdf 8쪽"))
        print(f"  저장 {name}")


# ── 10. 촬영일 × AI Hub 실측일 나열 비교 ───────────────────────
def fig10_dates():
    import csv
    from datetime import datetime as dt

    # AI Hub 날짜·지역 (자료/aihub_features.csv)
    hoenam, seohwa = set(), set()
    with open(os.path.join(ROOT, "자료", "aihub_features.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            (hoenam if row["site"] == "회남" else seohwa).add(str(row["date"]))
    # 우리 촬영일 (data/01_raw)
    raw = os.path.join(ROOT, "data", "01_raw")
    ours = sorted(d for d in os.listdir(raw) if d.isdigit() and len(d) == 8)

    def d2(s):
        return dt.strptime(s, "%Y%m%d")

    fig, axes = plt.subplots(2, 1, figsize=(10.0, 3.6), sharex=False)
    for ax, year in zip(axes, ("2022", "2023")):
        o = [d for d in ours if d.startswith(year)]
        h = sorted(d for d in hoenam if d.startswith(year))
        s = sorted(d for d in seohwa if d.startswith(year))
        for k, d in enumerate(o):
            x = d2(d)
            hit = d in hoenam
            ax.vlines(x, 0.62, 1.0, color=TEAL if hit else MUTE, lw=5 if hit else 3)
            ax.annotate(d[4:6] + "/" + d[6:], (x, 1.04 + 0.13 * (k % 2)),
                        ha="center", fontsize=7,
                        color=NAVY if hit else MUTE)
        for d in h:
            ax.vlines(d2(d), 0.0, 0.38, color=ALGAE, lw=5)
        for d in s:
            ax.vlines(d2(d), 0.0, 0.38, color="#C9D2D8", lw=3)
        for d in o:
            if d in hoenam:
                ax.vlines(d2(d), 0.38, 0.62, color=TEAL, lw=1.2, ls=":")
        ax.set_ylim(-0.05, 1.34)
        ax.set_yticks([0.19, 0.81])
        ax.set_yticklabels(["AI Hub 실측", "드론 촬영일"], fontsize=9.5)
        ax.set_xlim(dt(int(year), 7, 25), dt(int(year), 10, 28))
        n_match = sum(1 for d in o if d in hoenam)
        ax.text(1.002, 0.80, year + chr(10) + "촬영 %d일" % len(o), transform=ax.transAxes,
                fontsize=10, color=NAVY, fontweight="bold", va="center")
        ax.text(1.002, 0.19,
                "회남 %d일" % len(h) + chr(10) + "서화천 %d일" % len(s) + chr(10) + "당일일치 %d" % n_match,
                transform=ax.transAxes, fontsize=8.5, color=BODY, va="center")
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.tick_params(axis="x", colors=BODY, labelsize=8.5, length=0)
        ax.grid(axis="x", color=LINE, lw=0.6)
    import matplotlib.dates as mdates
    for ax in axes:
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))
    from matplotlib.lines import Line2D
    axes[0].legend(handles=[
        Line2D([], [], color=TEAL, lw=5, label="촬영일 (실측 당일 일치)"),
        Line2D([], [], color=MUTE, lw=3, label="촬영일 (실측 없음)"),
        Line2D([], [], color=ALGAE, lw=5, label="AI Hub 회남 (사용 가능)"),
        Line2D([], [], color="#C9D2D8", lw=3, label="AI Hub 서화천 (영상 밖)"),
    ], frameon=False, fontsize=8.5, ncol=4, loc="upper center",
        bbox_to_anchor=(0.5, 1.42))
    plt.subplots_adjust(hspace=0.75, right=0.86)
    save(fig, "10_촬영일_실측일_나열비교.png",
         "드론 촬영일 24일 × AI Hub 실측일 17일 나열 — 회남 9일 전량 당일 일치 · 2023년 실측 전무",
         "data/01_raw 디렉터리 · 자료/aihub_features.csv")


if __name__ == "__main__":
    print("그림 생성 →", OUT)
    for fn in (fig01, fig02, fig03, fig04, fig05, fig06, fig07, fig08_maps, fig10_dates):
        fn()
    # 인덱스는 콘솔 인코딩(cp949)에 걸리므로 파일로 남긴다
    idx = os.path.join(OUT, "INDEX.md")
    with open(idx, "w", encoding="utf-8") as f:
        f.write("# 0810 발표그림 인덱스\n\n")
        f.write("> `python src/analysis/make_figures_0810.py` 로 재생성. 전부 실측 산출물 기반.\n\n")
        f.write("| 파일 | 캡션 | 근거 |\n|---|---|---|\n")
        for name, cap, src in INDEX:
            f.write(f"| `{name}` | {cap} | {src} |\n")
    print("인덱스 저장:", idx)
