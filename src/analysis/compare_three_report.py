# -*- coding: utf-8 -*-
"""녹조 분포도 산출 방법 비교 → PDF 보고서.

    python src/analysis/compare_three_methods.py     # 먼저 산출
    python src/analysis/compare_three_report.py      # 그 다음 이 스크립트

입력  data/03_derived/compare3/결과.json · <촬영일>_viz.npz
출력  data/03_derived/compare3/녹조분포도_방법비교_<날짜>.pdf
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
MONO = ("Consolas" if any("Consolas" in f.name for f in font_manager.fontManager.ttflist)
        else "DejaVu Sans Mono")

from _paths import DERIVED  # noqa: E402

OUT = os.path.join(DERIVED, "compare3")
PAGE = (11.69, 8.27)
C0, C1, C2, C3 = "#111111", "#d95f02", "#1b9e77", "#7570b3"   # 기관 · 식① · 식② · 모델
INK, SUB = "#1a1a1a", "#555555"

CALIB = [("20220831", -0.0067, 0.0045, 1.0000, 0.9994),
         ("20230919", 0.5204, 0.0916, 1.0000, 1.0000),
         ("20220920", 0.5843, 0.1694, 1.0000, 1.0000),
         ("20231012", 0.7539, 0.2363, 1.0000, 1.0000)]
GSD_SWEEP = [(1.75, 98.91, 13.05), (0.87, 86.59, 14.09), (0.58, 78.17, 14.39),
             (0.44, 59.73, 14.14), (0.29, 43.31, 14.13), (0.255, 32.32, 13.78)]
FRAME_BASE = 30.84
OFFICIAL_CHECK = [("20220831", 100.00, 96.76), ("20220920", 100.00, 98.26),
                  ("20230919", 100.00, 98.88), ("20231012", 100.00, 97.10)]
NOTE = {"20220831": "테스트셋(모델 미학습) · 대발생",
        "20230919": "테스트셋(모델 미학습) · 저농도",
        "20220920": "검증셋(τ 를 이 날 데이터로 골랐다 — 모델에 유리)",
        "20231012": "학습에 미포함 · 완전 미지"}


def newpage(title, sub=None):
    fig = plt.figure(figsize=PAGE)
    fig.text(0.06, 0.94, title, size=18.5, weight="bold", color=INK)
    if sub:
        fig.text(0.06, 0.906, sub, size=10.3, color=SUB)
    fig.add_artist(plt.Line2D([0.06, 0.94], [0.893, 0.893], color="#cccccc", lw=0.8))
    return fig


def mono(fig, x, y, lines, size=9.2, color=INK):
    fig.text(x, y, "\n".join(lines), size=size, color=color, family=MONO,
             va="top", linespacing=1.5)


def body(fig, x, y, lines, size=10, color=INK, weight="normal"):
    fig.text(x, y, "\n".join(lines), size=size, color=color, weight=weight,
             va="top", linespacing=1.62)


def g(r, k, *path, default=float("nan")):
    """중첩 dict 안전 접근."""
    v = r.get(k)
    for p in path:
        if not isinstance(v, dict):
            return default
        v = v.get(p)
    return default if v is None else v


# ── 1. 표지 ─────────────────────────────────────────────────────────────
def page_cover(pdf, R):
    fig = plt.figure(figsize=PAGE)
    fig.text(0.06, 0.83, "녹조 분포도 산출 방법 비교", size=31, weight="bold", color=INK)
    fig.text(0.06, 0.767, "K-water 납품 실물  ·  식① 회남  ·  식② NDCI  ·  UNet 학습 모델",
             size=13.5, color=SUB)
    fig.add_artist(plt.Line2D([0.06, 0.94], [0.748, 0.748], color=INK, lw=1.4))

    body(fig, 0.06, 0.715, [
        f"대상 촬영일   {' · '.join(r['촬영일'] for r in R)}",
        f"격자          All.tif 원본 해상도 (GSD {R[0]['GSD_cm']:.1f}cm/px 내외) = 실제 납품 분포도와 같은 격자",
        f"물마스크      {R[0].get('물마스크 출처', '-')}  — 기관 파이프라인의 일부이므로 재현하지 않고 그대로 채택",
        f"산출일        {_date.today().isoformat()}",
    ], size=10.8)

    fig.text(0.06, 0.60, "기준선은 우리가 만든 식이 아니라 기관이 납품한 실물이다", size=14.5,
             weight="bold", color=INK)
    body(fig, 0.06, 0.567, [
        "`Analysis/greenalgae.tif` — K-water 가 실제로 납품한 Chl-a 분포도(mg/m³, 컬러바 3~57).",
        "이것을 기준선으로 놓고 나머지 세 방법이 얼마나 재현하는지를 본다.",
        "면적이 다르면 위치를 비교할 수 없으므로, 위치 비교는 **전 방법을 같은 면적으로 맞춘 뒤** 수행한다.",
    ], size=10.3, color=SUB)

    rows = ["촬영일      물비율   기준면적q%   ─── 기관 실물 재현도(면적 정합) ───",
            "                                식① IoU    식② IoU    모델 IoU"]
    for r in R:
        rep = r.get("① 기관 실물 재현도(면적 q% 정합)") or {}
        f = lambda k: (f"{rep[k]['IoU']:.4f}" if rep.get(k, {}).get("IoU") is not None else "  n/a ")
        rows.append(f"{r['촬영일']}  {r['물 비율%']:7.1f}% {r.get('기준 면적 q%', float('nan')):9.2f}%   "
                    f"{f('식① 회남'):>9} {f('식② NDCI'):>10} {f('UNet 모델'):>10}")
    mono(fig, 0.06, 0.455, rows, size=9.0)

    fig.text(0.06, 0.29, "이 보고서가 답하는 것", size=13, weight="bold", color=INK)
    body(fig, 0.06, 0.257, [
        "①  각 방법이 기관 실물 분포도를 얼마나 재현하는가 (IoU · Recall · Precision)",
        "②  스컴(수면 집적)을 잡는가 — 물마스크가 구조적으로 놓치는 영역",
        "③  위험구역 판단이 방법 간에 일치하는가",
        "④  (보조) 물마스크가 없다면 각 지수가 육지를 얼마나 양성으로 낼 것인가",
        "",
        "그리고 그 전에 — 네 방법을 같은 격자에 올려도 되는지를 실측으로 먼저 검증했다(다음 장).",
    ], size=10.3)
    pdf.savefig(fig); plt.close(fig)


# ── 2. 팩트체크 ─────────────────────────────────────────────────────────
def page_fact(pdf, R):
    fig = newpage("전제 확인 — 물마스크는 방법의 일부다",
                  "2026-08-10 팩트체크. 초안에서 이 전제를 빠뜨려 기존식의 육지 오탐을 과장했고, 아래 실측으로 정정했다.")
    fig.text(0.06, 0.845, "K-water 설명서 처리 흐름 (원문)", size=12.5, weight="bold", color=INK)
    body(fig, 0.08, 0.812, [
        "① 반사율 원본  →  ② NDWI 수체 분리  →  ③ 물 영역에 녹조 지수  →  ④ 결과 표출",
    ], size=11.5, weight="bold")
    body(fig, 0.08, 0.775, [
        "녹조 지수는 처음부터 '물 영역에' 적용하도록 정의돼 있다. 물마스크는 후처리 편의가 아니라 방법의 구성요소다.",
    ], size=10, color=SUB)

    fig.text(0.06, 0.715, "실측 검증 — 납품 산출물이 실제로 물마스크 안에만 있는가", size=12.5,
             weight="bold", color=INK)
    rows = ["촬영일      greenalgae 양성 중        기관 ndwi_b.tif vs",
            "            기관 물마스크 안 비율      우리 NDWI>0 일치율"]
    for d, a, b in OFFICIAL_CHECK:
        rows.append(f"{d}          {a:8.2f}%                {b:7.2f}%")
    mono(fig, 0.08, 0.678, rows, size=9.4)
    body(fig, 0.08, 0.565, [
        "→ 4개 촬영일 전부에서 100.00%. 기관 산출물에는 육지 양성이 한 화소도 없다.",
        "→ 우리가 계산한 NDWI>0 은 기관 마스크와 96.8~98.9% 일치한다. 본 보고서는 기관 마스크를 그대로 쓴다.",
    ], size=10.2)

    fig.text(0.06, 0.495, "그래서 '육지 오탐' 은 이렇게 읽어야 한다", size=12.5, weight="bold", color=INK)
    body(fig, 0.08, 0.462, [
        "운영 산출물에서 기존식의 육지 오탐은 0% 다 — 마스크 밖으로 나가지 않기 때문이다. 이 값을 오탐률로 제시하면 안 된다.",
        "본 보고서의 ④번 지표는 '만약 마스크가 없다면 이 지수가 육지를 얼마나 양성으로 낼 것인가' 라는 **보조 진단**이고,",
        "실질적 의미는 하나뿐이다 — **물마스크가 틀리는 곳(수변 전이대·얕은 여울·스컴)에서 그만큼이 새어 나온다.**",
    ], size=10.2)

    fig.text(0.06, 0.375, "덧붙여 — 기관 실물은 NDCI 가 아니다", size=12.5, weight="bold", color=INK)
    body(fig, 0.08, 0.342, [
        "`greenalgae.tif` 의 값 범위는 0~25 ~ 0~56 이다. NDCI 라면 −1~1 이어야 한다. 컬러바도 'Chl-a' 로 표기돼 있다.",
        "선행 조사에서 5밴드 경험식(회남 알고리즘 계열) 산출물이며 촬영일마다 계수가 다르다는 것이 규명됐다",
        "(NDCI 의 지수함수로 근사하면 R² 0.39~0.78 · 같은 NDCI 에서 산출값이 최대 8배 차이).",
        "",
        "→ 따라서 식② NDCI 는 '기관이 쓰는 식' 이 아니라 **설명서가 예시로 든 대표 지수**다.",
        "   기관 운영 알고리즘에 가까운 것은 식① 회남 쪽이며, 가장 정확한 비교 대상은 납품 실물 그 자체다.",
        "→ 그리고 촬영일마다 계수가 다르므로 **기관 산출물은 촬영일 간 절대값 비교가 불가능하다.**",
        "   본 보고서가 위치(어디를)를 주로 비교하고 농도(얼마나)를 주 지표로 쓰지 않는 이유다.",
    ], size=10.2)
    pdf.savefig(fig); plt.close(fig)


# ── 3. 방법론 ───────────────────────────────────────────────────────────
def page_method(pdf, R):
    fig = newpage("방법론 — 네 방법을 같은 격자에 올릴 수 있는가",
                  "결론: 식②는 어디서든 같다 · 식①은 절대반사율에서만 정당 · 모델은 배율과 해상도를 둘 다 맞춰야 한다")

    fig.text(0.06, 0.845, "① 캘리브레이션 민감도 — 밴드 게인이 어긋나면 지표가 무너지는가",
             size=12, weight="bold", color=INK)
    body(fig, 0.06, 0.815, ["밴드별 배율 오차를 주입하고 원래와 같은 곳을 가리키는지 본다 (Spearman ρ · 상위10% IoU)."],
         size=9.4, color=SUB)
    rows = ["촬영일        ─── 식① 회남 ───        ─── 식② NDCI ───",
            "                  ρ       IoU            ρ       IoU"]
    for d, r1, i1, r2, i2 in CALIB:
        rows.append(f"{d}     {r1:7.4f}  {i1:7.4f}      {r2:7.4f}  {i2:7.4f}")
    mono(fig, 0.08, 0.778, rows, size=9.0)
    body(fig, 0.06, 0.662, [
        "→ 식② NDCI 는 두 밴드 비율의 단조함수라 배율에 완전 불변(ρ=1.000).",
        "→ 식① 회남은 5밴드 로그 조합이라 배율이 어긋나면 상관이 0 까지 무너진다(ρ=−0.007).",
        "    회남식은 절대반사율 캘리브레이션이 정확할 때만 의미가 있다 — 상대반사율 프레임에 쓰면 안 된다.",
        "    (전 밴드 공통 스케일에는 두 식 모두 불변 — 로그 계수 합이 −0.4502 라 순위가 보존된다)",
    ], size=9.9)

    fig.text(0.06, 0.555, "② 해상도(GSD) 정합 — 모델은 학습 때와 같은 픽셀 크기를 요구한다",
             size=12, weight="bold", color=INK)
    ax = fig.add_axes([0.09, 0.175, 0.36, 0.325])
    xs = [x[0] for x in GSD_SWEEP]
    ax.plot(xs, [x[1] for x in GSD_SWEEP], "o-", color=C3, lw=2, label="모델")
    ax.plot(xs, [x[2] for x in GSD_SWEEP], "s-", color=C2, lw=2, label="식② NDCI")
    ax.axhline(FRAME_BASE, color="#888888", ls="--", lw=1.3)
    ax.text(0.95, FRAME_BASE + 3.5, f"프레임 기준 {FRAME_BASE:.1f}%", size=8.4, color="#555555")
    ax.set_xlabel("GSD (m/px) — 오른쪽일수록 거칠다", size=9)
    ax.set_ylabel("물 대비 녹조 면적 %", size=9)
    ax.set_title("20220831 · All.tif 해상도를 바꿔가며", size=10)
    ax.legend(fontsize=8.4); ax.grid(alpha=0.3); ax.tick_params(labelsize=8)

    body(fig, 0.50, 0.515, [
        "All.tif 를 축소해 모델에 넣으면 예측이 폭주한다.",
        "",
        "    GSD 1.75m → 98.9%       GSD 0.44m → 59.7%",
        "    GSD 0.87m → 86.6%       원본 0.26m → 32.3%",
        "",
        "같은 날 프레임(학습 조건)에서의 모델 예측이 30.8% 이므로",
        "원본 해상도만 학습 조건과 정합한다(차이 +1.5%p).",
        "식② NDCI 는 해상도에 거의 무관하다(13.1~14.4%).",
        "→ 본 보고서는 전부 원본 해상도에서 산출했다.",
        "",
        "③ 모델 입력 정합 — 모델은 상대반사율로 학습돼 절대반사율을",
        "   그대로 못 먹는다. 그 촬영일 프레임의 물 화소 밴드 중앙값에",
        "   맞춰 스케일한다. 이 배율은 촬영일마다 크게 다르다(아래).",
    ], size=9.6)

    hdr = "촬영일        Blue    Green      Red  RedEdge      NIR"
    rr = [hdr]
    for r in R:
        b = r["밴드배율(All÷프레임)"]
        rr.append(f"{r['촬영일']}  {b['Blue']:7.3f} {b['Green']:8.3f} {b['Red']:8.3f} "
                  f"{b['RedEdge']:8.3f} {b['NIR']:8.3f}")
    mono(fig, 0.50, 0.155, rr, size=8.6)
    body(fig, 0.50, 0.075, ["단일 변환식이 존재하지 않는다는 뜻이다 — Red 배율이 0.42~4.19 로 10배 흔들린다."],
         size=9.2, color=SUB)
    pdf.savefig(fig); plt.close(fig)


# ── 4. 촬영일별 분포도 ──────────────────────────────────────────────────
def rgb_of(z):
    r = z["rgb"]
    out = np.zeros(r.shape[1:] + (3,), np.float32)
    for i in range(3):
        v = r[i]
        f = np.isfinite(v)
        if f.sum():
            lo, hi = np.percentile(v[f], [2, 98])
            out[..., i] = np.clip((v - lo) / (hi - lo + 1e-9), 0, 1)
    return np.nan_to_num(out)


def overlay(ax, base, mask, color, title, pct=None):
    im = base.copy()
    c = np.array(matplotlib.colors.to_rgb(color))
    m = np.asarray(mask, bool)
    im[m] = 0.28 * im[m] + 0.72 * c
    ax.imshow(im)
    ax.set_title(title, size=10, color=INK)
    if pct is not None and np.isfinite(pct):
        ax.text(0.02, 0.02, f"{pct:.2f}%", transform=ax.transAxes, size=10.5, weight="bold",
                color="white", bbox=dict(fc=color, ec="none", alpha=0.92, pad=2.2))
    ax.set_xticks([]); ax.set_yticks([])


def page_maps(pdf, r, z):
    d = r["촬영일"]
    q = r.get("기준 면적 q%", float("nan"))
    fig = newpage(f"{d} — 녹조 분포도",
                  f"{NOTE.get(d, '')}   |   물 {r['물 비율%']:.1f}%  ·  GSD {r['GSD_cm']:.1f}cm/px  ·  "
                  f"격자 {r['격자'][1]}×{r['격자'][0]}  ·  위치 비교는 면적 {q:.2f}% 로 맞춘 뒤")
    base = rgb_of(z)
    has0 = "m0" in z.files
    n = 5 if has0 else 4
    w = 0.885 / n
    axs = [fig.add_axes([0.055 + i * w, 0.435, w - 0.016, 0.415]) for i in range(n)]
    i = 0
    axs[i].imshow(base); axs[i].set_title("RGB (자연색)", size=10)
    axs[i].set_xticks([]); axs[i].set_yticks([]); i += 1
    if has0:
        overlay(axs[i], base, z["m0"], C0, "기관 실물 (greenalgae)", q); i += 1
    overlay(axs[i], base, z["m1"], C1, "식① 회남", q); i += 1
    overlay(axs[i], base, z["m2"], C2, f"식② NDCI (>{r['임계']['식② NDCI']})",
            g(r, "방법", "식② NDCI", "물 대비 녹조%(운영 임계)")); i += 1
    overlay(axs[i], base, z["m3"], C3, f"UNet 모델 (τ={r['임계']['모델 tau']})",
            g(r, "방법", "UNet 모델", "물 대비 녹조%(운영 임계)"))

    rep = r.get("① 기관 실물 재현도(면적 q% 정합)")
    if rep:
        rows = ["기관 실물 재현도 (면적을 맞춘 뒤 위치만 비교)",
                "                 IoU     Recall   Precision"]
        for k in ("식① 회남", "식② NDCI", "UNet 모델"):
            v = rep.get(k, {})
            fm = lambda x, s: (f"{x:{s}}" if isinstance(x, (int, float)) else "  n/a ")
            rows.append(f"  {k:<10} {fm(v.get('IoU'), '7.4f')} "
                        f"{fm(v.get('Recall(기관 양성 중 잡은 %)'), '9.2f')}% "
                        f"{fm(v.get('Precision(자기 양성 중 기관과 겹친 %)'), '9.2f')}%")
        mono(fig, 0.055, 0.385, rows, size=9.2)

    ch = r.get("기관 Chl-a 분포(물 영역, mg/m³)")
    if ch:
        mono(fig, 0.40, 0.385, [
            "기관 산출 Chl-a (물 영역, mg/m³)",
            f"  중앙 {ch['중앙']:.2f}  ·  p90 {ch['p90']:.2f}  ·  p99 {ch['p99']:.2f}  ·  최대 {ch['최대']:.2f}",
            f"  ≥10 {ch['≥10 면적%']:.2f}%  ·  ≥15 {ch['≥15 면적%']:.2f}%  ·  ≥25 {ch['≥25 면적%']:.2f}%",
            "  ⚠️ 촬영일마다 계수가 달라 날짜 간 절대값 비교는 불가",
        ], size=9.2)

    iou = r.get("교집합 IoU(물·면적정합)", {})
    rows2 = ["방법 간 일치도 (면적 정합 · 물 영역 IoU)"] + [
        f"  {k:<28} {('%.4f' % v) if v is not None else 'n/a'}" for k, v in iou.items()]
    mono(fig, 0.055, 0.245, rows2, size=8.9)

    ref = r.get("프레임 기준 대조")
    if ref:
        mono(fig, 0.52, 0.245, [
            "학습 조건(프레임)과의 정합 검증",
            f"  프레임 {ref['프레임 수']}장 평균 — 모델 {ref['모델 물대비%']:.2f}% · 식② {ref['식② 물대비%']:.2f}%",
            f"  All.tif − 프레임 차 : 모델 {ref['All.tif − 프레임 차(모델, %p)']:+.2f}%p · "
            f"식② {ref['All.tif − 프레임 차(식②, %p)']:+.2f}%p",
            f"  ⚠️ 모델의 프레임간 편차 : {ref['모델 프레임간 범위'][0]:.1f} ~ {ref['모델 프레임간 범위'][1]:.1f}%",
        ], size=8.9)
    pdf.savefig(fig); plt.close(fig)


# ── 5. 기관 재현도 종합 ─────────────────────────────────────────────────
def page_repro(pdf, R):
    fig = newpage("① 기관 실물 재현도 — 현행 산출물을 얼마나 되살리는가",
                  "면적을 같게 맞춘 뒤 위치만 비교했다. 면적이 다르면 IoU 가 면적 차이를 반영해버려 위치 비교가 되지 않는다.")
    names, cols = ["식① 회남", "식② NDCI", "UNet 모델"], [C1, C2, C3]
    xs, w = np.arange(len(R)), 0.26

    ax = fig.add_axes([0.075, 0.47, 0.40, 0.35])
    for i, (n, c) in enumerate(zip(names, cols)):
        ax.bar(xs + (i - 1) * w, [g(r, "① 기관 실물 재현도(면적 q% 정합)", n, "IoU", default=0) for r in R],
               w, color=c, label=n)
    ax.set_xticks(xs); ax.set_xticklabels([r["촬영일"] for r in R], size=8.4)
    ax.set_ylabel("기관 실물과의 IoU", size=9.4)
    ax.set_title("기관 분포도 재현도", size=10.4); ax.legend(fontsize=8.4)
    ax.grid(alpha=0.3, axis="y"); ax.tick_params(labelsize=8)

    ax2 = fig.add_axes([0.56, 0.47, 0.375, 0.35])
    for i, (n, c) in enumerate(zip(names, cols)):
        ax2.bar(xs + (i - 1) * w,
                [g(r, "① 기관 실물 재현도(면적 q% 정합)", n, "Recall(기관 양성 중 잡은 %)", default=0) for r in R],
                w, color=c)
    ax2.set_xticks(xs); ax2.set_xticklabels([r["촬영일"] for r in R], size=8.4)
    ax2.set_ylabel("기관 양성 중 잡아낸 %", size=9.4)
    ax2.set_title("Recall — 기관이 녹조라 한 곳을 놓치지 않는가", size=10.4)
    ax2.grid(alpha=0.3, axis="y"); ax2.tick_params(labelsize=8)

    rows = ["촬영일        ─ 식① 회남 ─      ─ 식② NDCI ─      ─ UNet 모델 ─",
            "             IoU  Recall Prec    IoU  Recall Prec    IoU  Recall Prec"]
    for r in R:
        c = []
        for n in names:
            v = (r.get("① 기관 실물 재현도(면적 q% 정합)") or {}).get(n, {})
            c += [v.get("IoU"), v.get("Recall(기관 양성 중 잡은 %)"),
                  v.get("Precision(자기 양성 중 기관과 겹친 %)")]
        s = " ".join((f"{x:6.3f}" if isinstance(x, (int, float)) else "   n/a") for x in c)
        rows.append(f"{r['촬영일']}  {s}")
    mono(fig, 0.06, 0.41, rows, size=8.8)

    body(fig, 0.06, 0.26, [
        "읽는 법 — 면적을 같게 맞췄으므로 Recall 과 Precision 이 거의 같은 값으로 나온다(양성 개수가 같기 때문).",
        "따라서 이 표에서 실질적인 정보는 IoU 한 축이다. IoU 가 낮다는 것은 '같은 양을 다른 곳에서 찾고 있다' 는 뜻이다.",
        "",
        "주의 — 기관 실물은 정답이 아니라 **현행 기준선**이다. 기관 산출물 자체의 정확도는 이 비교로 검증되지 않는다.",
        "따라서 IoU 가 낮은 것을 곧바로 '그 방법이 틀렸다' 로 읽으면 안 된다. 셋 중 무엇이 실제 녹조에 가까운지는",
        "면 단위 정답(실측 Chl-a 와 대응된 정답 마스크)이 있어야 판정할 수 있고, 그것이 이 비교에는 없다.",
    ], size=9.9, color=SUB)
    pdf.savefig(fig); plt.close(fig)


# ── 6. 스컴 · 위험구역 ──────────────────────────────────────────────────
def page_scum(pdf, R):
    fig = newpage("② 스컴 캐치  ·  ③ 위험구역 판단",
                  "스컴후보 = 물에 둘러싸인 NDWI≤0 구멍. 스컴은 NIR 이 급증해 물마스크를 벗어나므로, 마스크 기반 방법이 구조적으로 놓치는 영역이다.")
    names, cols = ["식① 회남", "식② NDCI", "UNet 모델"], [C1, C2, C3]
    xs, w = np.arange(len(R)), 0.26

    ax = fig.add_axes([0.075, 0.50, 0.37, 0.32])
    for i, (n, c) in enumerate(zip(names, cols)):
        ax.bar(xs + (i - 1) * w,
               [g(r, "방법", n, "② 스컴후보 검출%(운영)", default=0) for r in R], w, color=c, label=n)
    ax.set_xticks(xs); ax.set_xticklabels([r["촬영일"] for r in R], size=8.4)
    ax.set_ylabel("스컴후보 화소 중 녹조 판정 %", size=9.2)
    ax.set_title("스컴후보 검출률", size=10.4); ax.legend(fontsize=8.4)
    ax.grid(alpha=0.3, axis="y"); ax.tick_params(labelsize=8)

    rows = ["촬영일       스컴후보화소     식①      식②     모델"]
    for r in R:
        rows.append(f"{r['촬영일']}  {r.get('스컴후보 화소', 0):12,}  " + " ".join(
            f"{g(r, '방법', n, '② 스컴후보 검출%(운영)', default=float('nan')):7.2f}%" for n in names))
    mono(fig, 0.50, 0.79, rows, size=8.9)

    body(fig, 0.50, 0.695, [
        "⚠️ 이 수치는 단독으로 읽으면 안 된다.",
        "물마스크를 벗긴 상태에서 지수가 무차별로 양성을 내면",
        "스컴 검출률도 함께 올라간다 — '스컴을 알아본 것' 이 아니다.",
        "④ 육지 반응(다음 장)과 반드시 함께 봐야 한다.",
        "",
        "스컴후보 정의 자체도 대리지표다. 물에 둘러싸인 저NDWI 구멍은",
        "실제 스컴일 수도, 부유물·그림자·정합 오류일 수도 있다.",
        "육안 확인 전까지 이 값을 성능으로 읽지 않는다.",
    ], size=9.4, color=SUB)

    fig.text(0.06, 0.42, "③ 위험구역 — 방법 간에 같은 곳을 위험하다고 하는가", size=12,
             weight="bold", color=INK)
    rows2 = ["촬영일       " + "  ".join(f"{k.replace(' ∩ ', '∩'):>22}" for k in
                                       (list(R[0].get("교집합 IoU(물·면적정합)", {}).keys())[:3] or []))]
    for r in R:
        p = r.get("교집합 IoU(물·면적정합)", {})
        vals = list(p.values())[:3]
        rows2.append(f"{r['촬영일']}  " + "  ".join(
            (f"{v:22.4f}" if v is not None else f"{'n/a':>22}") for v in vals))
    mono(fig, 0.06, 0.385, rows2, size=8.6)

    ax3 = fig.add_axes([0.60, 0.10, 0.335, 0.26])
    for n, c in zip(["식② NDCI", "UNet 모델"], [C2, C3]):
        ax3.plot(xs, [g(r, "방법", n, "물 대비 녹조%(운영 임계)", default=np.nan) for r in R],
                 "o-", color=c, label=n, lw=2)
    ch = [(r.get("기관 Chl-a 분포(물 영역, mg/m³)") or {}).get("≥15 면적%", np.nan) for r in R]
    ax3.plot(xs, ch, "s--", color=C0, label="기관 Chl-a≥15", lw=2)
    ax3.set_xticks(xs); ax3.set_xticklabels([r["촬영일"] for r in R], size=8, rotation=18)
    ax3.set_ylabel("물 대비 면적 %", size=9)
    ax3.set_title("촬영일 간 심각도 (운영 임계)", size=10)
    ax3.legend(fontsize=8); ax3.grid(alpha=0.3); ax3.tick_params(labelsize=8)

    body(fig, 0.06, 0.31, [
        "위험구역 판단이 방법마다 갈리면 '어디가 심각한가' 라는 질문에 서로 다른 답이 나온다.",
        "IoU 는 그 답이 얼마나 겹치는지를 잰다 — 1.0 이면 완전 일치, 0 이면 완전히 다른 곳을 가리킨다.",
        "",
        "면적을 맞추는 것만으로는 부족하다. 같은 면적을 지정해도 겹치는 영역이 그보다 훨씬 적다면,",
        "그것은 **같은 양을 서로 다른 곳에서 찾고 있다**는 뜻이다.",
        "",
        "⚠️ 오른쪽 그래프의 촬영일 간 비교는 기관 산출물에 대해서는 성립하지 않는다",
        "   (촬영일마다 계수가 다르다). 참고선으로만 본다.",
    ], size=9.7, color=SUB)
    pdf.savefig(fig); plt.close(fig)


# ── 7. 육지 반응 (보조) ─────────────────────────────────────────────────
def page_land(pdf, R):
    fig = newpage("④ (보조 진단) 물마스크가 없다면 — 지수 자체의 육지 반응",
                  "운영에서는 나타나지 않는 값이다. 물마스크가 틀리는 경계에서 얼마가 새어 나올지를 가늠하는 용도다.")
    names, cols = ["식① 회남", "식② NDCI", "UNet 모델"], [C1, C2, C3]
    xs, w = np.arange(len(R)), 0.26

    ax = fig.add_axes([0.075, 0.47, 0.39, 0.35])
    for i, (n, c) in enumerate(zip(names, cols)):
        ax.bar(xs + (i - 1) * w,
               [g(r, "방법", n, "④ 육지 반응%(마스크 벗김·보조진단)", default=0) for r in R],
               w, color=c, label=n)
    ax.set_xticks(xs); ax.set_xticklabels([r["촬영일"] for r in R], size=8.4)
    ax.set_ylabel("육지 화소 중 양성 %", size=9.4)
    ax.set_title("마스크를 벗겼을 때 육지 반응", size=10.4); ax.legend(fontsize=8.4)
    ax.grid(alpha=0.3, axis="y"); ax.tick_params(labelsize=8)

    ax2 = fig.add_axes([0.56, 0.47, 0.375, 0.35])
    for i, (n, c) in enumerate(zip(names, cols)):
        ax2.bar(xs + (i - 1) * w, [g(r, "방법", n, "   └ 식생에서%", default=0) for r in R], w, color=c)
    ax2.set_xticks(xs); ax2.set_xticklabels([r["촬영일"] for r in R], size=8.4)
    ax2.set_ylabel("식생 화소 중 양성 %", size=9.4)
    ax2.set_title("식생(NDVI>0.2) — 가장 어려운 조건", size=10.4)
    ax2.grid(alpha=0.3, axis="y"); ax2.tick_params(labelsize=8)

    rows = ["촬영일        식① 회남              식② NDCI              UNet 모델",
            "            육지    식생   비식생    육지    식생   비식생    육지    식생   비식생"]
    for r in R:
        c = []
        for n in names:
            c += [g(r, "방법", n, "④ 육지 반응%(마스크 벗김·보조진단)", default=np.nan),
                  g(r, "방법", n, "   └ 식생에서%", default=np.nan),
                  g(r, "방법", n, "   └ 비식생 육지에서%", default=np.nan)]
        rows.append(f"{r['촬영일']}  " + " ".join(f"{x:6.2f}" for x in c))
    mono(fig, 0.06, 0.41, rows, size=8.8)

    body(fig, 0.06, 0.245, [
        "기관 실물은 이 표에 없다 — 물마스크 안에만 존재하므로 정의상 0% 다(실측 100.00%).",
        "",
        "NDCI 가 식생에서 크게 반응하는 것은 결함이 아니라 지수의 성질이다. 식생은 RedEdge 가 Red 보다 훨씬 높아",
        "NDCI 가 구조적으로 높다 — 그래서 K-water 파이프라인이 물마스크를 먼저 씌우도록 설계돼 있는 것이다.",
        "",
        "실질적 함의는 하나다 — **물마스크가 얼마나 정확한지가 곧 산출물의 신뢰도**다. 수변 전이대·얕은 여울·",
        "젖은 땅처럼 마스크가 흔들리는 곳에서 이 값이 그대로 새어 나온다. 모델은 마스크에 덜 의존한다는 점이",
        "구조적 차이지만, 그것이 실제로 더 정확하다는 뜻은 아니다 — 정답이 없는 상태에서는 판정할 수 없다.",
    ], size=9.8, color=SUB)
    pdf.savefig(fig); plt.close(fig)


# ── 8. 한계 ─────────────────────────────────────────────────────────────
def page_limits(pdf, R):
    fig = newpage("확인하지 못한 것 · 읽을 때 주의할 것", "정직하게 남긴다. 아래 항목은 결론을 뒤집을 수 있다.")
    body(fig, 0.06, 0.845, [
        "1.  정답이 없다.  네 방법 중 무엇이 실제 녹조에 가까운지 판정할 기준(실측 Chl-a 와 대응된 면 단위 정답)이",
        "     이 비교에 없다. 기관 실물은 **현행 기준선**이지 정답이 아니다. 이 문서는 '무엇이 옳은가' 가 아니라",
        "     '네 방법이 얼마나 다른가' 를 보인 것이다.",
        "",
        "2.  모델의 학습 라벨이 현행 규칙 라벨과 다르다.  이 모델은 팀 4명이 각자 임계를 조정해 만든 구 라벨",
        "     (녹조 12.87%)로 학습됐고, 현행 규칙 라벨은 1.44% 다 — 9배 차이. 모델의 과탐 경향은 라벨에서 왔을 수 있다.",
        "",
        "3.  모델의 프레임간 편차가 매우 크다.  같은 촬영일 안에서 프레임별 예측이 0% ~ 89% 까지 벌어진다.",
        "     평균값은 안정돼 보이지만 개별 프레임 단위의 신뢰 구간은 매우 넓다.",
        "",
        "4.  식① 회남의 임계는 면적 정합으로 정했다.  원 사업의 운영 임계가 아니다. 따라서 식①의 면적 수치는",
        "     비교를 위한 설정값이고, 의미가 있는 것은 위치(어디를 잡는가)뿐이다.",
        "",
        "5.  기관 실물의 이진화 임계도 우리가 정한 것이다.  기관이 어떤 Chl-a 값을 '녹조 구역' 으로 표시하는지는",
        "     확인하지 못했다. 컬러바가 3~57 mg/m³ 범위라는 것만 안다.  `미확인`",
        "",
        "6.  20220920 은 모델의 검증셋이다.  τ 를 그 날 데이터로 골랐으므로 모델에 유리하다.",
        "     공정한 비교는 테스트셋(20220831 · 20230919)과 미학습일(20231012) 이다.",
        "",
        "7.  스컴후보는 대리지표다.  '물에 둘러싸인 저NDWI 구멍' 은 스컴일 수도, 부유물·그림자·정합 오류일 수도 있다.",
        "",
        "8.  Chl-a 는 조류경보 법정기준과 다른 지표다.  법정 조류경보는 남조류 세포수(cells/mL) 기준이다.",
        "     본 보고서의 Chl-a 구간은 기관 산출물의 값 분포를 보여줄 뿐 경보 단계와 대응되지 않는다.",
    ], size=9.9)

    fig.text(0.06, 0.235, "다음에 해야 할 것", size=13, weight="bold", color=INK)
    body(fig, 0.06, 0.20, [
        "•  면 단위 정답 확보 —  RGB 로 물이 명백히 초록인 대발생 프레임에서 육안 판정을 받아 네 방법과 대조한다.",
        "    정답이 없다는 것이 이 비교의 가장 큰 공백이고, 가장 싸게 메울 수 있는 것도 이것이다.",
        "•  기관 등급 기준 확인 —  기관이 어떤 Chl-a 값부터 녹조로 표시하는지 K-water 에 확인한다(§5 미확인 항목).",
        "•  모델 재학습 —  현행 규칙 라벨(1.44%)로 다시 학습해 과탐 경향이 얼마나 바뀌는지 측정한다.",
        "•  확률 재보정 —  현재 모델은 확률이 0/1 로 포화돼 임계 조정이 사실상 무의미하다(93~98% 가 0.1 미만 또는 0.9 초과).",
    ], size=9.9)
    pdf.savefig(fig); plt.close(fig)


def main():
    path = os.path.join(OUT, "결과.json")
    if not os.path.isfile(path):
        sys.exit(f"산출 결과가 없다: {path}\n먼저 compare_three_methods.py 를 실행할 것")
    R = json.load(open(path, encoding="utf-8"))
    if not R:
        sys.exit("결과가 비어 있다")

    p = os.path.join(OUT, f"녹조분포도_방법비교_{_date.today().strftime('%Y%m%d')}.pdf")
    with PdfPages(p) as pdf:
        page_cover(pdf, R)
        page_fact(pdf, R)
        page_method(pdf, R)
        for r in R:
            zp = os.path.join(OUT, f"{r['촬영일']}_viz.npz")
            if os.path.isfile(zp):
                with np.load(zp) as z:
                    page_maps(pdf, r, z)
        page_repro(pdf, R)
        page_scum(pdf, R)
        page_land(pdf, R)
        page_limits(pdf, R)
        d = pdf.infodict()
        d["Title"] = "녹조 분포도 산출 방법 비교"
        d["Subject"] = "기관 납품 실물 · 식① 회남 · 식② NDCI · UNet 모델"
    print(f"저장 → {p}")


if __name__ == "__main__":
    main()
