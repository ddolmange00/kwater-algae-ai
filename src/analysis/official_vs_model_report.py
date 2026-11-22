# -*- coding: utf-8 -*-
"""기관 납품 분포도 vs 학습 모델 — 24개 촬영일 전량 대조 보고서(PDF).

    python src/analysis/official_vs_model.py            # 먼저 산출 (24일)
    python src/analysis/official_vs_model_report.py     # 그 다음 이 스크립트

입력  data/03_derived/official_vs_model/결과.json · <촬영일>_viz.npz
출력  data/03_derived/official_vs_model/기관vs모델_24일_<날짜>.pdf
"""

import json
import os
import sys
from datetime import date as _date

import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.backends.backend_pdf import PdfPages

for _c in ("Malgun Gothic", "NanumGothic", "Gulim", "Batang"):
    if any(_c in f.name for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams["font.family"] = _c
        break
matplotlib.rcParams["axes.unicode_minus"] = False
# 표에 한글이 들어가므로 한글을 가진 등폭 폰트여야 한다.
#   - Consolas·DejaVu Sans Mono 는 한글 글리프가 없어 네모로 깨진다.
#   - GulimChe·DotumChe 는 gulim.ttc (TrueType Collection) 안에 있어 matplotlib 이 못 연다 →
#     이름은 목록에 뜨지만 실제 렌더에서 텍스트가 통째로 사라진다. 실측으로 확인했다.
# 그래서 실제 파일로 존재하는 등폭 한글 폰트만 후보로 두고, 없으면 본문 폰트로 폴백한다
# (본문 폰트는 등폭이 아니지만 숫자는 대체로 등폭이라 표가 읽힌다).
def _pick_mono():
    cand = ("D2Coding", "NanumGothicCoding", "Nanum Gothic Coding", "NanumBarunGothic")
    for f in font_manager.fontManager.ttflist:
        if f.name in cand and not f.fname.lower().endswith(".ttc"):
            return f.name
    return matplotlib.rcParams["font.family"][0]


MONO = _pick_mono()

from _paths import DERIVED  # noqa: E402

OUT = os.path.join(DERIVED, "official_vs_model")
PAGE = (11.69, 8.27)
CM, CN, CO = "#7570b3", "#1b9e77", "#ff8c1a"      # 모델 · 식② · 기관
# 기관 오버레이는 밝은 주황 — 검정 계열이면 어두운 수면 위에서 보이지 않는다(실측)
INK, SUB = "#1a1a1a", "#555555"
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
SHOWCASE = ["20220831", "20230904", "20230919", "20231012", "20220920", "20230816"]
NOTE = {"20220831": "테스트셋 · 대발생", "20230919": "테스트셋 · 저농도",
        "20220920": "검증셋 · τ 출처", "20231012": "학습 미포함",
        "20230904": "대발생 · AUC 최저", "20230816": "메타 이상일"}


def newpage(title, sub=None):
    fig = plt.figure(figsize=PAGE)
    fig.text(0.055, 0.945, title, size=18, weight="bold", color=INK)
    if sub:
        fig.text(0.055, 0.912, sub, size=10, color=SUB)
    fig.add_artist(plt.Line2D([0.055, 0.945], [0.899, 0.899], color="#cccccc", lw=0.8))
    return fig


def mono(fig, x, y, lines, size=8.8, color=INK):
    fig.text(x, y, "\n".join(lines), size=size, color=color, family=MONO, va="top", linespacing=1.5)


def body(fig, x, y, lines, size=9.8, color=INK, weight="normal"):
    fig.text(x, y, "\n".join(lines), size=size, color=color, weight=weight, va="top", linespacing=1.62)


def med(R, f):
    v = [f(r) for r in R]
    v = [x for x in v if x is not None and np.isfinite(x)]
    return float(np.median(v)) if v else float("nan")


def auc(r, who, q=10):
    return r["B. AUC(이진화 없음)"][f"상위 {q}%"][f"{who} AUC"]


def iou(r, key, q=10):
    return r["C. 분위수 임계 대조"][f"상위 {q}%"][key]["IoU"]


# ── 1. 표지 ─────────────────────────────────────────────────────────────
def page_cover(pdf, R):
    fig = plt.figure(figsize=PAGE)
    fig.text(0.055, 0.845, "기관 녹조 분포도 vs 학습 모델", size=30, weight="bold", color=INK)
    fig.text(0.055, 0.785, f"K-water 납품 산출물과 UNet 모델의 전량 대조  ·  {len(R)}개 촬영일",
             size=13.5, color=SUB)
    fig.add_artist(plt.Line2D([0.055, 0.945], [0.766, 0.766], color=INK, lw=1.4))

    n_model = sum(1 for r in R if auc(r, "모델") > auc(r, "식②"))
    body(fig, 0.055, 0.735, [
        f"대상          {R[0]['촬영일']} ~ {R[-1]['촬영일']}  ·  {len(R)}일 전량 (All.tif 보유 전 촬영일)",
        f"격자          All.tif 원본 해상도  ·  물마스크는 기관 ndwi_b.tif 를 그대로 채택",
        f"비교 대상     기관 greenalgae.tif (Chl-a mg/m³)  vs  UNet 모델  vs  식② NDCI(참조)",
        f"산출일        {_date.today().isoformat()}",
    ], size=10.6)

    fig.text(0.055, 0.588, "핵심 결과 3가지", size=15, weight="bold", color=INK)
    body(fig, 0.055, 0.548, [
        "① 모델은 0/1 로만 학습했는데도 확률이 농도 순위를 상당히 담고 있다.",
        f"     기관 상위 10% 를 정답으로 본 AUC 중앙 {med(R, lambda r: auc(r,'모델')):.4f} — 무작위(0.5)와 크게 다르다.",
        "     농도 구간이 올라갈수록 검출률도 대체로 올라간다(다음 장 히트맵).",
        "",
        f"② 그러나 단순 지수(식② NDCI)가 더 잘 재현한다. AUC 중앙 {med(R, lambda r: auc(r,'식②')):.4f} vs "
        f"{med(R, lambda r: auc(r,'모델')):.4f},",
        f"     {len(R)-n_model}/{len(R)}일에서 식②가 앞선다. 다만 기관 식이 NDCI 계열이라 식②에 유리한 게임이다(§2).",
        "",
        "③ 어느 쪽도 위치까지 맞추지는 못한다. 기관 상위 10% 와의 IoU 는 면적을 맞춰도",
        f"     모델 {med(R, lambda r: iou(r,'모델(면적정합)')):.3f} · 식② {med(R, lambda r: iou(r,'식②(면적정합)')):.3f} 수준이다.",
        "     '얼마나' 는 어느 정도 따라가지만 '어디를' 은 서로 다른 곳을 가리킨다.",
    ], size=10.2)

    fig.text(0.055, 0.245, "읽기 전에 — 이 비교의 성격", size=12.5, weight="bold", color=INK)
    body(fig, 0.055, 0.212, [
        "기관 산출물은 정답이 아니라 현행 기준선이다. 실측 Chl-a 와 대응된 면 단위 정답은 이 비교에 없다.",
        "따라서 '모델이 기관과 다르다' 는 곧 '모델이 틀렸다' 가 아니다. 무엇이 실제 녹조에 가까운지는 이 문서로 판정되지 않는다.",
        "이 문서가 답하는 것은 하나다 — 현행 방식과 학습 모델이 어디서 얼마나 갈라지는가.",
    ], size=10, color=SUB)
    pdf.savefig(fig); plt.close(fig)


# ── 2. 전제 확인 ────────────────────────────────────────────────────────
def page_fact(pdf, R):
    fig = newpage("전제 확인 — 비교하기 전에 확인한 것 3가지",
                  "이 셋 중 하나라도 틀리면 아래 모든 수치가 무의미해진다. 전부 실측으로 확인했다.")

    fig.text(0.055, 0.855, "① 물마스크는 방법의 일부다", size=12.5, weight="bold", color=INK)
    body(fig, 0.075, 0.823, [
        "K-water 설명서 처리 흐름 — ① 반사율 원본 → ② NDWI 수체 분리 → ③ 물 영역에 녹조 지수 → ④ 결과 표출",
    ], size=10.3, weight="bold")
    rows = ["촬영일      greenalgae 양성 중       기관 ndwi_b.tif vs      legend.tif 색칠 화소",
            "            기관 물마스크 안         우리 NDWI>0 일치율       (물 영역 대비)"]
    for d, a, b, c in OFFICIAL_CHECK:
        rows.append(f"{d}         {a:7.2f}%                {b:6.2f}%              {c:7.2f}%")
    mono(fig, 0.075, 0.788, rows, size=8.7)
    body(fig, 0.075, 0.640, [
        "→ 기관 산출물에는 육지 양성이 한 화소도 없다. 물마스크를 벗긴 '육지 오탐' 을 기존식의 성능으로 제시하면 왜곡이다.",
        "→ 본 보고서는 기관 마스크를 그대로 채택해 같은 물 영역 안에서만 비교한다.",
    ], size=9.8)

    fig.text(0.055, 0.570, "② 기관 산출물은 NDCI 가 아니다 — Chl-a 농도다", size=12.5, weight="bold", color=INK)
    body(fig, 0.075, 0.538, [
        "`greenalgae.tif` 값 범위가 0~25 ~ 0~314 이다(NDCI 라면 -1~1). 컬러바 표기도 'Chl-a', 눈금 3~57 mg/m³.",
        "선행 조사에서 5밴드 경험식(회남 알고리즘 계열)이고 촬영일마다 계수가 다르다는 것이 규명됐다 —",
        "NDCI 의 지수함수로 근사하면 R² 0.39~0.78, 같은 NDCI 에서 산출값이 최대 8배 차이.",
        "",
        "→ 함의 두 가지.  (ㄱ) 식② NDCI 는 '기관이 쓰는 식' 이 아니라 설명서가 예시로 든 대표 지수다.",
        "     그런데 기관 식이 NDCI 계열이므로, NDCI 로 기관을 예측하는 것은 애초에 유리한 게임이다.",
        "     §4 에서 식②가 모델을 앞서는 것을 '단순 지수가 딥러닝을 이겼다' 로 읽으면 안 되는 이유다.",
        "  (ㄴ) 촬영일마다 계수가 달라 기관 값의 날짜 간 절대 비교가 불가능하다. 그래서 분위수를 함께 쓴다.",
    ], size=9.8)

    fig.text(0.055, 0.298, "③ 기관에는 '녹조 영역' 이라는 경계선이 없다", size=12.5, weight="bold", color=INK)
    body(fig, 0.075, 0.266, [
        "legend.tif 를 역산하니 기관은 물 영역 100% 를 색칠한다 — 녹조 유무로 자르지 않고 농도를 연속 컬러맵으로 표시한다.",
        "즉 '기관이 녹조라고 한 영역' 은 원래 존재하지 않는다. 그 경계를 우리가 정해야 하는데,",
        "임계를 어디에 두느냐에 따라 면적이 0.03% ~ 96% 까지 움직인다(20220831 실측).",
        "",
        "→ 그래서 임계를 하나 고르지 않는다. 전 농도 구간을 훑고(§3), 이진화 없는 지표(AUC, §4)를 주로 쓴다.",
        "     임계를 하나 골랐다면 그 선택이 결론을 만들었을 것이다.",
    ], size=9.8)
    pdf.savefig(fig); plt.close(fig)


# ── 3. 방법론 ───────────────────────────────────────────────────────────
def page_method(pdf, R):
    fig = newpage("방법론 — 모델을 정사영상에 올리기 위해 맞춘 것",
                  "모델은 프레임 상대반사율로 학습돼 절대반사율 정사영상을 그대로 못 먹는다. 배율과 해상도를 둘 다 맞춰야 한다.")

    fig.text(0.055, 0.855, "① 해상도(GSD) — 축소하면 모델이 폭주한다", size=12, weight="bold", color=INK)
    ax = fig.add_axes([0.08, 0.58, 0.34, 0.245])
    xs = [x[0] for x in GSD_SWEEP]
    ax.plot(xs, [x[1] for x in GSD_SWEEP], "o-", color=CM, lw=2, label="모델")
    ax.plot(xs, [x[2] for x in GSD_SWEEP], "s-", color=CN, lw=2, label="식② NDCI")
    ax.axhline(FRAME_BASE, color="#888888", ls="--", lw=1.3)
    ax.text(0.95, FRAME_BASE + 4, f"프레임 기준 {FRAME_BASE:.1f}%", size=8, color="#555555")
    ax.set_xlabel("GSD (m/px)", size=8.5); ax.set_ylabel("물 대비 녹조 %", size=8.5)
    ax.set_title("20220831 · All.tif 해상도별", size=9.5)
    ax.legend(fontsize=8); ax.grid(alpha=0.3); ax.tick_params(labelsize=7.5)
    body(fig, 0.46, 0.825, [
        "GSD 1.75m → 98.9%      GSD 0.44m → 59.7%",
        "GSD 0.87m → 86.6%      원본 0.26m → 32.3%",
        "",
        "같은 날 프레임(학습 조건)에서 모델 예측이 30.8% 이므로",
        "원본 해상도만 학습 조건과 정합한다(차이 +1.5%p).",
        "식② NDCI 는 해상도에 거의 무관하다(13.1~14.4%) —",
        "이 제약은 모델 때문에 생긴 것이다.",
        "",
        "→ 본 보고서 24일 전량을 원본 해상도에서 산출했다.",
    ], size=9.5)

    fig.text(0.055, 0.545, "② 캘리브레이션 민감도 — 왜 회남식을 프레임에 쓰지 않았는가",
             size=12, weight="bold", color=INK)
    rows = ["촬영일        ─── 식① 회남 ───        ─── 식② NDCI ───",
            "                  ρ       IoU            ρ       IoU"]
    for d, r1, i1, r2, i2 in CALIB:
        rows.append(f"{d}     {r1:7.4f}  {i1:7.4f}      {r2:7.4f}  {i2:7.4f}")
    mono(fig, 0.075, 0.508, rows, size=8.6)
    body(fig, 0.46, 0.508, [
        "밴드별 배율 오차를 주입하고 같은 곳을 가리키는지 본 것.",
        "식② NDCI 는 두 밴드 비율의 단조함수라 완전 불변(ρ=1.000).",
        "식① 회남은 5밴드 로그 조합이라 상관이 0 까지 무너진다.",
        "→ 회남식은 절대반사율에서만 정당하다. 그래서 본 보고서는",
        "   기관 실물을 직접 쓰고 회남식 재현을 쓰지 않았다.",
    ], size=9.5)

    fig.text(0.055, 0.375, "③ 모델 입력 배율 — 촬영일마다 다르다 (All.tif ÷ 프레임, 물 화소 중앙값)",
             size=12, weight="bold", color=INK)
    hdr = "촬영일       Blue   Green     Red RedEdge     NIR      촬영일       Blue   Green     Red RedEdge     NIR"
    half = (len(R) + 1) // 2
    lines = [hdr]
    for i in range(half):
        def cell(k):
            if k >= len(R):
                return " " * 46
            b = R[k]["밴드배율(All÷프레임)"]
            return (f"{R[k]['촬영일']}  {b['Blue']:6.3f} {b['Green']:7.3f} {b['Red']:7.3f} "
                    f"{b['RedEdge']:7.3f} {b['NIR']:7.3f}")
        lines.append(cell(i) + "     " + cell(i + half))
    mono(fig, 0.055, 0.34, lines, size=7.4)
    body(fig, 0.055, 0.075, [
        "단일 변환식이 존재하지 않는다 — 촬영일마다 배율이 크게 다르다. 그래서 촬영일별로 그 날 프레임의 물 화소 중앙값에 맞춘다.",
        "검증 = 이렇게 맞춘 뒤 All.tif 예측이 같은 날 프레임 예측과 얼마나 일치하는지(20220831 에서 +1.5%p).",
    ], size=9.3, color=SUB)
    pdf.savefig(fig); plt.close(fig)


# ── 4. 농도 구간별 검출률 ───────────────────────────────────────────────
def page_bins(pdf, R, who, color, title, extra):
    fig = newpage(title,
                  "기관 Chl-a 를 농도 구간으로 나누고, 각 구간에서 그 방법이 '녹조' 라고 한 화소의 비율. "
                  "농도가 오를수록 값이 커지면 심각도를 따라간다는 뜻이다.")
    key = "모델 검출률%" if who == "모델" else "식② 검출률%"

    M = np.full((len(R), len(NB)), np.nan)
    for i, r in enumerate(R):
        a = r["A. 농도 구간별 검출률"]
        for j, n in enumerate(NB):
            if a[n]["화소수"] > 200 and a[n][key] is not None:
                M[i, j] = a[n][key]

    ax = fig.add_axes([0.135, 0.30, 0.40, 0.565])
    im = ax.imshow(M, aspect="auto", cmap="magma", vmin=0, vmax=100)
    ax.set_xticks(range(len(NB))); ax.set_xticklabels(NB, size=7.6, rotation=35)
    ax.set_yticks(range(len(R)))
    ax.set_yticklabels([r["촬영일"] + ("*" if r["메타이상일"] else "") for r in R], size=7)
    ax.set_xlabel("기관 Chl-a 구간 (mg/m³)", size=9)
    ax.set_title(f"{who} 검출률 (%) — 밝을수록 많이 잡음", size=10)
    cb = fig.colorbar(im, ax=ax, fraction=0.045, pad=0.03); cb.ax.tick_params(labelsize=7.5)
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            if np.isfinite(M[i, j]):
                ax.text(j, i, f"{M[i,j]:.0f}", ha="center", va="center", size=5.6,
                        color="white" if M[i, j] < 60 else "black")

    ax2 = fig.add_axes([0.60, 0.535, 0.335, 0.33])
    mm = np.nanmedian(M, axis=0)
    lo = np.nanpercentile(M, 25, axis=0); hi = np.nanpercentile(M, 75, axis=0)
    ax2.fill_between(range(len(NB)), lo, hi, color=color, alpha=0.22, label="사분위 범위")
    ax2.plot(range(len(NB)), mm, "o-", color=color, lw=2.2, label="중앙값")
    ax2.set_xticks(range(len(NB))); ax2.set_xticklabels(NB, size=7.6, rotation=35)
    ax2.set_ylabel("검출률 %", size=9); ax2.set_ylim(0, 100)
    ax2.set_title(f"{len(R)}일 종합 — 농도가 오르면 잡는가", size=10)
    ax2.legend(fontsize=8); ax2.grid(alpha=0.3); ax2.tick_params(labelsize=7.5)

    rows = [f"{'구간':>7} {'중앙 검출률%':>12} {'사분위':>16} {'해당일수':>9}",
            "-" * 50]
    for j, n in enumerate(NB):
        v = M[:, j][np.isfinite(M[:, j])]
        rows.append(f"{n:>7} {np.median(v):12.1f} {np.percentile(v,25):7.1f}~{np.percentile(v,75):<7.1f} "
                    f"{v.size:9d}" if v.size else f"{n:>7} {'n/a':>12}")
    mono(fig, 0.60, 0.485, rows, size=8.4)

    body(fig, 0.055, 0.245, extra, size=9.7)
    pdf.savefig(fig); plt.close(fig)


# ── 5. AUC ──────────────────────────────────────────────────────────────
def page_auc(pdf, R):
    fig = newpage("AUC — 이진화 없이 비교한다",
                  "기관 상위 10% 를 정답으로 두고, 각 방법의 연속 점수(모델 확률 · NDCI 값)가 그 순위를 얼마나 맞추는지. "
                  "임계를 고르지 않아도 되는 유일한 지표다.")
    am = np.array([auc(r, "모델") for r in R])
    an = np.array([auc(r, "식②") for r in R])
    xs = np.arange(len(R))

    ax = fig.add_axes([0.075, 0.575, 0.60, 0.295])
    ax.plot(xs, am, "o-", color=CM, lw=1.9, ms=4.5, label=f"모델 (중앙 {np.median(am):.4f})")
    ax.plot(xs, an, "s-", color=CN, lw=1.9, ms=4.5, label=f"식② NDCI (중앙 {np.median(an):.4f})")
    ax.axhline(0.5, color="#aaaaaa", ls=":", lw=1.2)
    ax.text(0.2, 0.515, "무작위 = 0.5", size=8, color="#888888")
    ax.set_xticks(xs); ax.set_xticklabels([r["촬영일"][2:] for r in R], size=6.6, rotation=90)
    ax.set_ylabel("AUC", size=9.5); ax.set_ylim(0.45, 1.02)
    ax.legend(fontsize=8.6, loc="lower right"); ax.grid(alpha=0.3); ax.tick_params(labelsize=8)
    ax.set_title("촬영일별 AUC (기관 상위 10% 기준)", size=10.5)

    ax2 = fig.add_axes([0.72, 0.575, 0.215, 0.295])
    # matplotlib 3.9+ 에서 labels → tick_labels 로 바뀌었다
    ax2.boxplot([am, an], tick_labels=["모델", "식②"], widths=0.55,
                boxprops=dict(lw=1.3), medianprops=dict(lw=2, color="#d95f02"))
    ax2.set_ylim(0.45, 1.02); ax2.grid(alpha=0.3, axis="y"); ax2.tick_params(labelsize=8.5)
    ax2.set_title("분포", size=10.5)

    n_win = int((am > an).sum())
    # 3열로 나눈다 — 2열이면 표가 길어져 아래 본문과 겹친다
    ncol, hdr = 3, f"{'촬영일':>9}{'모델':>8}{'식②':>8}{'차이':>8}"
    rows = ["   ".join([hdr] * ncol)]
    per = (len(R) + ncol - 1) // ncol
    for i in range(per):
        def cell(k):
            if k >= len(R):
                return " " * 33
            return f"{R[k]['촬영일']:>9}{am[k]:8.4f}{an[k]:8.4f}{am[k]-an[k]:+8.4f}"
        rows.append("   ".join(cell(i + c * per) for c in range(ncol)))
    mono(fig, 0.055, 0.495, rows, size=7.6)

    body(fig, 0.055, 0.295, [
        f"식②가 앞선 날 {len(R)-n_win}/{len(R)}  ·  모델이 앞선 날 {n_win}/{len(R)}  ·  둘 다 무작위(0.5) 이하인 날 0",
        "",
        "해석 — 두 가지를 동시에 말해야 한다.",
        f"  (ㄱ) 모델도 AUC 중앙 {np.median(am):.3f} 로 무작위와 크게 다르다. 0/1 로만 학습했는데 확률이 농도 순위를 담고 있다.",
        "        이건 라벨에 없던 정보를 모델이 갖고 있다는 뜻이고, 확률을 그대로 버리지 말아야 할 근거다.",
        f"  (ㄴ) 그러나 식②가 {len(R)-n_win}일에서 앞선다. 다만 §2 대로 기관 식이 NDCI 계열이라 식②에 유리한 게임이다 —",
        "        '단순 지수가 딥러닝을 이겼다' 가 아니라 '기관 식을 재현하는 데는 그 식과 같은 계열이 유리하다' 가 정확한 서술이다.",
        "",
        f"  최저는 20230904 (모델 {am[[r['촬영일'] for r in R].index('20230904')]:.4f}) — 진짜 대발생일이다. "
        "가장 중요한 날에 모델이 가장 약하다는 것은 별개로 심각하다.",
    ], size=9.6)
    pdf.savefig(fig); plt.close(fig)


# ── 6. 위치 일치도 ──────────────────────────────────────────────────────
def page_iou(pdf, R):
    fig = newpage("위치 일치도 — '얼마나' 말고 '어디를'",
                  "기관 상위 10% 를 정답으로 두고 겹치는 정도(IoU). 운영 임계 그대로와, 면적을 기관과 같게 맞춘 뒤 둘 다 낸다.")
    keys = [("모델(운영 τ)", CM, "-"), ("모델(면적정합)", CM, "--"),
            ("식②(운영 0.10)", CN, "-"), ("식②(면적정합)", CN, "--")]
    xs = np.arange(len(R))
    ax = fig.add_axes([0.075, 0.50, 0.86, 0.36])
    for k, c, ls in keys:
        v = [iou(r, k) for r in R]
        ax.plot(xs, v, ls, color=c, lw=1.8, marker="o" if ls == "-" else "s", ms=3.8,
                alpha=1.0 if ls == "-" else 0.6, label=f"{k}  (중앙 {np.median(v):.3f})")
    ax.set_xticks(xs); ax.set_xticklabels([r["촬영일"][2:] for r in R], size=6.6, rotation=90)
    ax.set_ylabel("기관 상위 10% 와의 IoU", size=9.5)
    ax.legend(fontsize=8.3, ncol=2); ax.grid(alpha=0.3); ax.tick_params(labelsize=8)
    ax.set_title("촬영일별 위치 일치도", size=10.5)

    rows = [f"{'':>16} {'IoU 중앙':>9} {'최소':>8} {'최대':>8}   해석"]
    hint = {"모델(운영 τ)": "τ 그대로 — 면적이 기관과 다르면 IoU 가 눌린다",
            "모델(면적정합)": "면적을 기관에 맞춘 뒤 위치만 비교",
            "식②(운영 0.10)": "고정 임계 0.10 — 날짜별 면적 편차가 크다",
            "식②(면적정합)": "면적을 기관에 맞춘 뒤 위치만 비교"}
    for k, _, _ in keys:
        v = np.array([iou(r, k) for r in R], dtype=float)
        rows.append(f"{k:>16} {np.median(v):9.4f} {v.min():8.4f} {v.max():8.4f}   {hint[k]}")
    mono(fig, 0.055, 0.455, rows, size=8.5)

    body(fig, 0.055, 0.30, [
        "면적을 맞춘 뒤 IoU 가 모델 0.28 · 식② 0.40 수준이다. 어느 쪽도 기관이 짚은 자리를 그대로 짚지 못한다.",
        "",
        "IoU 0.3 이 무슨 뜻인가 — 같은 면적을 지정했는데 겹치는 부분이 3분의 1도 안 된다는 것이다.",
        "즉 세 방법이 '물의 10% 가 심각하다' 는 데는 대체로 동의하지만, 그 10% 가 어디인지는 서로 다르게 본다.",
        "",
        "이 숫자를 성능으로 읽으면 안 되는 이유 — 기관 산출물이 정답이 아니기 때문이다. IoU 가 낮은 것은",
        "① 모델이 틀렸거나 ② 기관이 틀렸거나 ③ 둘 다 부분적으로 맞거나 셋 중 무엇인지 이 데이터로는 갈리지 않는다.",
        "갈리게 하려면 면 단위 정답이 필요하다(§한계).",
    ], size=9.7)
    pdf.savefig(fig); plt.close(fig)


# ── 7. 분포도 시각 ──────────────────────────────────────────────────────
def rgb_of(z):
    r = z["rgb"]
    out = np.zeros(r.shape[1:] + (3,), np.float32)
    for i in range(3):
        v = r[i]; f = np.isfinite(v)
        if f.sum():
            lo, hi = np.percentile(v[f], [2, 98])
            out[..., i] = np.clip((v - lo) / (hi - lo + 1e-9), 0, 1)
    return np.nan_to_num(out)


def page_show(pdf, R, dates):
    idx = {r["촬영일"]: r for r in R}
    use = [d for d in dates if d in idx and os.path.isfile(os.path.join(OUT, f"{d}_viz.npz"))]
    if not use:
        return
    fig = newpage("분포도 — 같은 장면을 세 가지가 어떻게 보는가",
                  "왼쪽부터 RGB · 기관 Chl-a(상위10% 강조) · 모델 확률 · 모델 이진(τ). 위 아래로 촬영일.")
    n = len(use)
    hh = 0.80 / n
    for i, d in enumerate(use):
        r = idx[d]
        with np.load(os.path.join(OUT, f"{d}_viz.npz")) as z:
            base = rgb_of(z)
            ga, prob, wat, mm = z["ga"], z["prob"], z["water"], z["m_model"]
        y = 0.86 - (i + 1) * hh
        gw = ga[wat]
        t = np.percentile(gw[np.isfinite(gw)], 90) if gw.size else 0
        panels = [
            ("RGB", base, None),
            (f"기관 Chl-a ≥{t:.1f} (상위10%)", base, (ga >= t) & wat),
            ("모델 확률", prob, None),
            (f"모델 이진 τ={r['모델 tau']}", base, mm),
        ]
        for j, (ttl, img, mask) in enumerate(panels):
            ax = fig.add_axes([0.10 + j * 0.215, y, 0.20, hh - 0.035])
            if mask is not None:
                im = img.copy()
                c = np.array(matplotlib.colors.to_rgb(CO if j == 1 else CM))
                m = np.asarray(mask, bool)
                im[m] = 0.25 * im[m] + 0.75 * c
                ax.imshow(im)
            elif img.ndim == 2:
                ax.imshow(img, cmap="magma", vmin=0, vmax=1)
            else:
                ax.imshow(img)
            ax.set_xticks([]); ax.set_yticks([])
            if i == 0:
                ax.set_title(ttl, size=9)
        fig.text(0.015, y + hh / 2 - 0.02, f"{d}\n{NOTE.get(d,'')}", size=7.6, color=SUB, va="center")
        fig.text(0.925, y + hh / 2 - 0.02,
                 f"AUC {auc(r,'모델'):.3f}\n면적 {r['운영 면적%']['모델']:.0f}%", size=7.6, color=SUB, va="center")
    pdf.savefig(fig); plt.close(fig)


# ── 8. 종합 · 한계 ──────────────────────────────────────────────────────
def page_wrap(pdf, R):
    am = np.array([auc(r, "모델") for r in R])
    an = np.array([auc(r, "식②") for r in R])
    fig = newpage("종합과 한계", "확인한 것과 확인하지 못한 것을 나눈다.")
    fig.text(0.055, 0.855, "확인한 것", size=13, weight="bold", color=INK)
    body(fig, 0.055, 0.822, [
        f"1.  모델의 확률은 농도 순위를 담고 있다.  AUC 중앙 {np.median(am):.3f}({am.min():.3f}~{am.max():.3f}), "
        f"{len(R)}일 전부 무작위(0.5) 초과.",
        "     0/1 이진 라벨로만 학습했는데도 그렇다 — 확률을 버리고 이진만 쓰는 현재 운용은 정보를 낭비하고 있다.",
        "",
        f"2.  기관 산출물 재현은 식② NDCI 가 앞선다.  {int((an>am).sum())}/{len(R)}일, AUC 중앙 "
        f"{np.median(an):.3f} vs {np.median(am):.3f}.",
        "     단 기관 식이 NDCI 계열이라 식②에 유리한 게임이다. 이것을 '딥러닝 무용' 으로 읽으면 안 된다.",
        "",
        f"3.  위치는 어느 쪽도 못 맞춘다.  면적을 맞춘 뒤 IoU 가 모델 "
        f"{med(R, lambda r: iou(r,'모델(면적정합)')):.3f} · 식② {med(R, lambda r: iou(r,'식②(면적정합)')):.3f}.",
        "     '물의 10% 가 심각하다' 에는 동의하지만 '그 10% 가 어디인지' 는 서로 다르게 본다.",
        "",
        "4.  모델이 가장 약한 날이 가장 중요한 날이다.  20230904(진짜 대발생)에서 모델 AUC 0.607 로 최저이고,",
        "     그 날 모델은 물의 62.3% 를 녹조로 판정했다. 과탐이 심할수록 순위 정보가 무너진다.",
    ], size=9.8)

    fig.text(0.055, 0.475, "확인하지 못한 것 — 결론을 뒤집을 수 있는 것들", size=13, weight="bold", color=INK)
    body(fig, 0.055, 0.442, [
        "1.  정답이 없다.  기관 산출물은 현행 기준선이지 정답이 아니다. 기관 자체의 정확도는 이 비교로 검증되지 않는다.",
        "     따라서 '모델이 기관과 다르다' 를 '모델이 틀렸다' 로 읽으면 안 된다.",
        "",
        "2.  모델의 학습 라벨이 현행 규칙 라벨과 다르다.  이 모델은 구 라벨(녹조 12.87%)로 학습됐고 현행 규칙 라벨은 1.44% 다.",
        "     과탐 경향이 라벨에서 왔을 가능성이 크며, 현행 라벨로 재학습하면 결과가 달라질 수 있다.",
        "",
        "3.  모델의 프레임간 편차가 크다.  같은 촬영일 안에서 프레임별 예측이 0%~89% 까지 벌어진다(20220831 실측).",
        "",
        "4.  20230814 · 20230816 은 메타 이상일이다.  프레임과 All.tif 가 질적으로 어긋나는 날이라 별도로 표시했다.",
        "",
        "5.  20220920 은 모델의 검증셋이다.  τ 를 그 날 데이터로 골랐으므로 모델에 유리하다.",
        "",
        "6.  Chl-a 는 조류경보 법정기준과 다른 지표다.  법정 경보는 남조류 세포수(cells/mL) 기준이다.",
    ], size=9.8)

    fig.text(0.055, 0.185, "다음", size=13, weight="bold", color=INK)
    body(fig, 0.055, 0.152, [
        "•  면 단위 정답 확보 — 이 비교의 가장 큰 공백이고, 가장 싸게 메울 수 있는 것이다. RGB 로 물이 명백히 초록인",
        "    대발생 프레임에서 육안 판정을 받아 기관·모델과 삼자 대조하면 '누가 맞는가' 가 처음으로 판정된다.",
        "•  현행 규칙 라벨로 재학습 — 과탐이 라벨에서 온 것인지 구조에서 온 것인지 갈린다.",
        "•  모델 확률을 살려 쓰기 — 이진 출력 대신 확률을 농도 대리값으로 쓰면 기관 산출물과 같은 형태가 된다.",
    ], size=9.8)
    pdf.savefig(fig); plt.close(fig)


def main():
    p = os.path.join(OUT, "결과.json")
    if not os.path.isfile(p):
        sys.exit(f"산출 결과 없음: {p}\n먼저 official_vs_model.py 실행")
    R = sorted(json.load(open(p, encoding="utf-8")), key=lambda r: r["촬영일"])

    out = os.path.join(OUT, f"기관vs모델_{len(R)}일_{_date.today().strftime('%Y%m%d')}.pdf")
    with PdfPages(out) as pdf:
        page_cover(pdf, R)
        page_fact(pdf, R)
        page_method(pdf, R)
        page_bins(pdf, R, "모델", CM, "농도 구간별 검출률 ①  UNet 모델", [
            "읽는 법 — 가로는 기관이 매긴 Chl-a 농도, 세로는 촬영일. 값은 그 농도대에서 모델이 '녹조' 라고 한 화소의 비율.",
            "왼쪽(저농도)이 어둡고 오른쪽(고농도)이 밝으면 모델이 심각도를 따라간다는 뜻이다.",
            "",
            "관찰 — 대부분의 촬영일에서 저농도→고농도로 갈수록 검출률이 오른다. 0/1 라벨로 학습했는데도 그렇다.",
            "다만 최고 구간(15~25 · 25+)에서 내려앉는 날이 있고(20220831 · 20221017 · 20221011 · 20221021),",
            "반대로 90% 이상까지 올라가는 날도 있다(20220920 · 20230904). 날짜에 따라 갈리며 일관되지 않다.",
            "이 편차 자체가 모델의 불안정성을 보여주는 지표다 — 어느 날 심각 구간을 놓칠지 예측할 수 없다.",
        ])
        page_bins(pdf, R, "식②", CN, "농도 구간별 검출률 ②  식② NDCI (참조)", [
            "같은 잣대로 NDCI 를 잰 것. 모델과 비교하기 위한 참조선이다.",
            "",
            "관찰 — NDCI 는 저농도에서 거의 반응하지 않다가 고농도에서 급격히 올라가는 형태가 더 뚜렷하다.",
            "이는 NDCI 가 기관 식과 같은 계열(RedEdge/Red 기반)이기 때문이며, 재현 과제에서 유리한 이유다.",
            "반면 20230814 · 20230816(메타 이상일)에서는 저농도부터 전부 양성으로 내며 무너진다.",
        ])
        page_auc(pdf, R)
        page_iou(pdf, R)
        page_show(pdf, R, SHOWCASE[:3])
        page_show(pdf, R, SHOWCASE[3:])
        page_wrap(pdf, R)
        d = pdf.infodict()
        d["Title"] = f"기관 녹조 분포도 vs 학습 모델 — {len(R)}일 전량 대조"
    print(f"저장 → {out}")


if __name__ == "__main__":
    main()
