# -*- coding: utf-8 -*-
"""근거 그림 — 위성 대비 · 오탐(glint). 발표용.

    python src/analysis/make_figures_satellite.py

출력  자료/발표그림/위성대비/
    11_수역폭_위성화소.png      회남수역이 위성 화소로 몇 개인가
    12_덩어리_화소미만.png      녹조 덩어리가 위성 1화소보다 작은 비율
    13_변화속도.png             촬영일 간격별 녹조 면적 변화
    14_위성vs드론_20221019.png  같은 날 실물 대조 4분할
    15_화소내부_산포.png        위성 1화소 안 드론 NDCI 산포 vs 화소간 산포

      자료/발표그림/오탐/
    16_glint_농도상관.png       녹조가 없는 날일수록 상위10%가 정반사로 채워진다
    17_glint_후보분해.png       촬영일별 수면이상 후보의 glint/스컴 분해
"""

import json
import os
import sys

import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

for _c in ("Malgun Gothic", "NanumGothic", "Gulim"):
    if any(_c in f.name for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams["font.family"] = _c
        break
matplotlib.rcParams["axes.unicode_minus"] = False
# 맑은 고딕에 U+2212(−)가 없어 제목·주석의 유니코드 마이너스가 □ 로 깨진다.
# 문자열 안에서는 반드시 ASCII 하이픈(-)을 쓴다.

from _paths import DERIVED, ROOT  # noqa: E402

OUT = os.path.join(ROOT, "자료", "발표그림", "위성대비")
OUT_FP = os.path.join(ROOT, "자료", "발표그림", "오탐")
C_DRONE, C_SAT, C_BAD, C_DIM = "#1f7a4d", "#0f6b8a", "#a52a2a", "#98a29c"


# PPT 는 그림 자리를 인치로 잡고 그 안에 비율대로 넣는다.
# dpi 160 으로 굽던 것을 슬라이드에서 8~12인치로 늘리면 실효 150 DPI 밑으로 떨어져 글자가 뭉갠다.
# 240 으로 올려도 전부 캐시된 JSON 에서 다시 그리는 것이라 비용이 거의 없다.
DPI = 240


def save(fig, name, out=None):
    out = out or OUT
    os.makedirs(out, exist_ok=True)
    p = os.path.join(out, name)
    fig.savefig(p, dpi=DPI, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("  ✔", p)


def fig_width():
    g = json.load(open(os.path.join(DERIVED, "satellite_gap", "수역폭_위성화소_실측.json"),
                       encoding="utf-8"))
    names = ["Sentinel-2 10m", "Sentinel-2 20m", "Landsat 8/9 30m", "GOCI-II 250m"]
    pure = [np.median([x["센서별"][n]["순수_비율%"] for x in g]) for n in names]
    npx = [np.median([x["센서별"][n]["물이_걸친_화소"] for x in g]) for n in names]
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    lab = ["S-2\n10 m", "S-2 20 m\n(NDCI 실제)", "Landsat\n30 m", "GOCI-II\n250 m"]
    col = [C_SAT, "#166b8a", C_DIM, C_BAD]
    b = ax[0].bar(lab, pure, color=col)
    ax[0].set_ylabel("물로만 채워진 화소 비율 (%)")
    ax[0].set_title("위성 화소가 '물만' 담는 비율 — 24일 중앙", fontweight="bold")
    ax[0].set_ylim(0, 100)
    for r, v in zip(b, pure):
        ax[0].text(r.get_x() + r.get_width() / 2, v + 2, f"{v:.1f}%", ha="center", fontweight="bold")
    ax[0].axhline(50, ls="--", lw=.8, color="#999")
    b2 = ax[1].bar(lab, npx, color=col)
    ax[1].set_yscale("log")
    ax[1].set_ylabel("수역을 덮는 화소 수 (로그)")
    ax[1].set_title("회남 촬영구역을 덮는 위성 화소 수", fontweight="bold")
    for r, v in zip(b2, npx):
        ax[1].text(r.get_x() + r.get_width() / 2, v * 1.2, f"{v:,.0f}", ha="center", fontweight="bold")
    fig.suptitle("회남수역은 위성 화소로 재면 좁다 — 수역 폭 중앙 86 m", fontsize=13, fontweight="bold")
    save(fig, "11_수역폭_위성화소.png")


def fig_patch():
    g = json.load(open(os.path.join(DERIVED, "satellite_gap", "수역폭_위성화소_실측.json"),
                       encoding="utf-8"))
    names = ["Sentinel-2 10m", "Sentinel-2 20m", "Landsat 8/9 30m", "GOCI-II 250m"]
    vals = [[x["녹조덩어리"][f"{n}_1화소미만_덩어리%"] for x in g if "녹조덩어리" in x]
            for n in names]
    med = [np.median(v) for v in vals]
    fig, ax = plt.subplots(figsize=(8.4, 4.6))
    lab = ["S-2 10 m\n(100 m²)", "S-2 20 m\n(400 m²)\nNDCI 실제", "Landsat 30 m\n(900 m²)",
           "GOCI-II 250 m\n(62,500 m²)"]
    bp = ax.boxplot(vals, tick_labels=lab, patch_artist=True, widths=.55,
                    medianprops=dict(color="black", lw=2))
    for p, c in zip(bp["boxes"], [C_SAT, "#166b8a", C_DIM, C_BAD]):
        p.set_facecolor(c)
        p.set_alpha(.75)
    for i, v in enumerate(med, 1):
        ax.text(i, v + 3, f"{v:.1f}%", ha="center", fontweight="bold")
    ax.set_ylabel("위성 1화소보다 작은 녹조 덩어리 비율 (%)")
    ax.set_title("잡아야 할 덩어리가 위성 화소보다 작다\n"
                 "덩어리 면적 중앙 74 m² · 최대폭 중앙 18 m (24일)",
                 fontweight="bold")
    ax.set_ylim(0, 108)
    ax.grid(axis="y", ls=":", alpha=.5)
    save(fig, "12_덩어리_화소미만.png")


def fig_change():
    idx = json.load(open(os.path.join(DERIVED, "baseline24", "index.json"), encoding="utf-8"))
    import datetime as dt
    rows = sorted((x["촬영일"], x["식② NDCI"]["물대비면적%"]) for x in idx)
    pairs = []
    for i in range(1, len(rows)):
        d0, a0 = rows[i - 1]
        d1, a1 = rows[i]
        g0 = dt.date(int(d0[:4]), int(d0[4:6]), int(d0[6:]))
        g1 = dt.date(int(d1[:4]), int(d1[4:6]), int(d1[6:]))
        gap = (g1 - g0).days
        if gap <= 7:
            pairs.append((f"{d0[4:]}→{d1[4:]}", gap, abs(a1 - a0) / max(a0, .01) * 100))
    pairs.sort(key=lambda x: -x[2])
    fig, ax = plt.subplots(figsize=(10, 5))
    lab = [p[0] for p in pairs]
    val = [min(p[2], 1600) for p in pairs]
    col = [C_BAD if p[2] >= 100 else C_DRONE for p in pairs]
    b = ax.barh(lab, val, color=col)
    for r, p in zip(b, pairs):
        ax.text(r.get_width() + 15, r.get_y() + r.get_height() / 2,
                f"{p[2]:,.0f}%  ({p[1]}일)", va="center", fontsize=9)
    ax.axvline(100, ls="--", color="#666", lw=1)
    ax.text(105, len(pairs) - .6, "2배 변화", fontsize=9, color="#666")
    ax.set_xlabel("녹조 판정 면적의 상대 변화율 (%)  · 1600 에서 절단")
    ax.set_title("2~7일 사이에 판이 바뀐다 — 중앙 77.3% · 17쌍 중 4쌍이 2배 이상\n"
                 "Sentinel-2 재방문 5일로는 따라갈 수 없다", fontweight="bold")
    ax.invert_yaxis()
    ax.grid(axis="x", ls=":", alpha=.5)
    save(fig, "13_변화속도.png")


def fig_compare():
    p = os.path.join(DERIVED, "sentinel2", "20221019_대조.npz")
    if not os.path.isfile(p):
        print("  (건너뜀) 위성 대조 npz 없음")
        return
    z = np.load(p)
    sat, dro, wat, sd = z["sat"], z["drone"], z["water"], z["inner_sd"]
    m = wat > 0.9
    sat = np.where(m, sat, np.nan)
    dro = np.where(m, dro, np.nan)
    sd = np.where(m, sd, np.nan)
    fig, ax = plt.subplots(1, 3, figsize=(14, 4.6))
    lo, hi = np.nanpercentile(np.concatenate([sat[m], dro[m]]), [2, 98])
    for a, img, t in zip(ax[:2], [sat, dro],
                         ["Sentinel-2 NDCI (B05/B04 · 20 m)", "드론 NDCI (같은 격자로 집계)"]):
        im = a.imshow(img, cmap="jet", vmin=lo, vmax=hi)
        a.set_title(t, fontweight="bold", fontsize=11)
        a.axis("off")
        plt.colorbar(im, ax=a, fraction=.045)
    im = ax[2].imshow(sd, cmap="magma")
    ax[2].set_title("위성 1화소 안 드론 NDCI 표준편차\n(밝을수록 화소 안이 뒤섞임)",
                    fontweight="bold", fontsize=11)
    ax[2].axis("off")
    plt.colorbar(im, ax=ax[2], fraction=.045)
    fig.suptitle("20221019 — 같은 날 위성 vs 드론 (구름 0.3% · 24일 중 유일하게 조건이 맞은 날)\n"
                 "위성은 거의 균일해 보이고, 드론에서만 구조가 드러난다   "
                 "(상관 r = -0.189 · 상위10% IoU = 0.036)",
                 fontsize=13, fontweight="bold")
    save(fig, "14_위성vs드론_20221019.png")


def fig_inner():
    p = os.path.join(DERIVED, "sentinel2", "결과.json")
    if not os.path.isfile(p):
        return
    r = json.load(open(p, encoding="utf-8"))[0]
    inner = r["★화소내부 드론 NDCI 표준편차"]["중앙"]
    outer = r["화소간 드론 NDCI 표준편차"]
    fig, ax = plt.subplots(figsize=(6.6, 4.4))
    b = ax.bar(["위성 1화소 **안**\n(드론이 본 값의 산포)", "위성 화소들 **사이**\n(화소값의 산포)"],
               [inner, outer], color=[C_BAD, C_SAT], width=.55)
    for rr, v in zip(b, [inner, outer]):
        ax.text(rr.get_x() + rr.get_width() / 2, v + .002, f"{v:.4f}", ha="center",
                fontweight="bold", fontsize=12)
    ax.set_ylabel("NDCI 표준편차")
    ax.set_title(f"위성 화소는 그 안을 대표하지 못한다\n"
                 f"내부 산포 ÷ 화소간 산포 = {r['내부산포 ÷ 화소간산포']}  "
                 f"(20221019 · 물 화소 {r['유효 위성화소']:,}개)", fontweight="bold")
    ax.grid(axis="y", ls=":", alpha=.5)
    save(fig, "15_화소내부_산포.png")


def _glint_rows():
    p = os.path.join(DERIVED, "glint", "결과.json")
    if not os.path.isfile(p):
        return None
    g = {x["촬영일"]: x for x in json.load(open(p, encoding="utf-8"))}
    idx = {x["촬영일"]: x for x in json.load(
        open(os.path.join(DERIVED, "baseline24", "index.json"), encoding="utf-8"))}
    K = "★기관 상위10% 중 glint 쪽 비율%"
    gk = "glint 쪽 (|NDCI|≤0.05)"
    rows = []
    for d in sorted(g):
        k = g[d].get("기관 상위10% 오탐", {}).get(K)
        if k is None:
            continue
        rows.append(dict(date=d, chla=idx[d]["기관 Chl-a"]["중앙"],
                         cont=k, cand=g[d]["수면이상 후보"]["물 대비 %"],
                         glint=g[d]["후보 분해"][gk],
                         scum=g[d]["후보 분해"]["스컴 쪽 (NDCI>0.10)"],
                         sun=g[d]["태양고도_deg"]))
    return rows


def fig_glint_corr():
    rows = _glint_rows()
    if not rows:
        print("  (건너뜀) glint 결과 없음")
        return
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.6))
    x = np.array([r["chla"] for r in rows])
    y = np.array([r["cont"] for r in rows])
    ax[0].scatter(x, y, s=70, c=C_BAD, alpha=.8, edgecolor="white", zorder=3)
    for r in rows:
        if r["cont"] > 1.5:
            ax[0].annotate(r["date"][2:], (r["chla"], r["cont"]),
                           textcoords="offset points", xytext=(7, 3), fontsize=9)
    ax[0].set_xscale("symlog", linthresh=1)
    ax[0].set_xlabel("기관 Chl-a 중앙값 (mg/m³) — 그날 녹조가 얼마나 있었나")
    ax[0].set_ylabel("기관 상위10% 중 glint 쪽 비율 (%)")
    ax[0].set_title("녹조가 없는 날일수록 상위10%가 정반사로 채워진다\n"
                    "Spearman = -0.862 (p<0.0001, n=24)",
                    fontweight="bold", fontsize=11, pad=10)
    ax[0].grid(ls=":", alpha=.5)

    s = np.array([r["sun"] for r in rows])
    ax[1].scatter(s, y, s=70, c=C_DIM, alpha=.85, edgecolor="white", zorder=3)
    ax[1].set_xlabel("촬영일 태양고도 (deg)")
    ax[1].set_ylabel("기관 상위10% 중 glint 쪽 비율 (%)")
    ax[1].set_title("반면 태양고도와는 관계가 잡히지 않는다\n"
                    "Spearman = -0.369 (p=0.076) · 면적과는 r = +0.000",
                    fontweight="bold", fontsize=11, pad=10)
    ax[1].grid(ls=":", alpha=.5)
    fig.suptitle("오탐은 태양 기하가 아니라 '녹조가 없을 때' 생긴다 — 분위수 판정의 구조적 결함",
                 fontsize=13, fontweight="bold", y=1.06)
    fig.tight_layout()
    save(fig, "16_glint_농도상관.png", OUT_FP)


def fig_glint_split():
    rows = _glint_rows()
    if not rows:
        return
    rows = sorted(rows, key=lambda r: -r["cand"])
    lab = [r["date"][2:] for r in rows]
    cand = np.array([r["cand"] for r in rows])
    gl = np.array([r["glint"] for r in rows]) / 100 * cand
    sc = np.array([r["scum"] for r in rows]) / 100 * cand
    mid = cand - gl - sc
    fig, ax = plt.subplots(figsize=(12, 4.8))
    ax.bar(lab, sc, color=C_DRONE, label="스컴 쪽 (NDCI>0.10) — 진짜 녹조로 보임")
    ax.bar(lab, mid, bottom=sc, color=C_DIM, label="그 사이")
    ax.bar(lab, gl, bottom=sc + mid, color=C_BAD, label="glint 쪽 (|NDCI|≤0.05) — 녹조 신호 없음")
    ax.set_ylabel("물 대비 면적 (%)")
    ax.set_title("수면이상 후보(밝고 NIR 이 뜬 물)의 분해 — 24 촬영일\n"
                 "기준: 밝기 상위 10% ∧ NIR/Green ≥ 0.60", fontweight="bold")
    ax.legend(fontsize=9.5)
    ax.grid(axis="y", ls=":", alpha=.5)
    plt.setp(ax.get_xticklabels(), rotation=60, ha="right", fontsize=8.5)
    save(fig, "17_glint_후보분해.png", OUT_FP)


def fig_scum():
    """급소 — 스컴 후보 검출률 24일 전량."""
    p = os.path.join(DERIVED, "compare3", "결과.json")
    if not os.path.isfile(p):
        print("  (건너뜀) compare3 결과 없음")
        return
    d = sorted(json.load(open(p, encoding="utf-8")), key=lambda r: r["촬영일"])
    SC = "② 스컴후보 검출%(운영)"
    M = ["식① 회남", "기관 실물", "UNet 모델", "식② NDCI"]
    if SC not in d[0]["방법"].get(M[0], {}):
        print("  (건너뜀) 스키마 불일치")
        return
    idx = {x["촬영일"]: x for x in json.load(
        open(os.path.join(DERIVED, "baseline24", "index.json"), encoding="utf-8"))}
    col = {"식① 회남": C_BAD, "기관 실물": "#c98a2e", "UNet 모델": C_DRONE, "식② NDCI": C_SAT}

    fig, ax = plt.subplots(2, 1, figsize=(13, 8.4),
                           gridspec_kw=dict(height_ratios=[1.35, 1]))
    dates = [x["촬영일"][2:] for x in d]
    w = 0.2
    xs = np.arange(len(d))
    for i, k in enumerate(M):
        v = [x["방법"][k][SC] for x in d]
        ax[0].bar(xs + (i - 1.5) * w, v, w, label=k, color=col[k])
    ax[0].axhline(0.5, ls="--", lw=1, color="#666")
    ax[0].text(len(d) - .5, 0.7, "0.5%", fontsize=9, color="#666", ha="right")
    ax[0].set_xticks(xs)
    ax[0].set_xticklabels(dates, rotation=60, ha="right", fontsize=8.5)
    ax[0].set_ylabel("스컴 후보 검출률 (%)")
    ax[0].set_yscale("symlog", linthresh=1)
    ax[0].legend(fontsize=9.5, ncol=4)
    ax[0].set_title("급소 — 스컴 후보를 각 방법이 얼마나 잡는가 (24 촬영일 · 운영 조건 + 면적정합)\n"
                    "식① 회남 중앙 0.03% · 24일 중 16일이 0.5% 미만",
                    fontweight="bold")
    ax[0].grid(axis="y", ls=":", alpha=.5)

    # 아래 — 농도와의 관계
    ch = np.array([idx[x["촬영일"]]["기관 Chl-a"]["중앙"] for x in d])
    for k in M:
        v = np.array([x["방법"][k][SC] for x in d])
        ax[1].scatter(ch, v, s=52, color=col[k], alpha=.85, edgecolor="white", label=k)
    ax[1].set_xscale("symlog", linthresh=1)
    ax[1].set_yscale("symlog", linthresh=1)
    ax[1].set_xlabel("그날 기관 Chl-a 중앙값 (mg/m³)")
    ax[1].set_ylabel("스컴 후보 검출률 (%)")
    ax[1].set_title("놓치는 것은 대발생일이 아니라 '그 전날들'이다  —  "
                    "Spearman  식② +0.685 · 식① +0.588 · 기관 +0.587 · 모델 +0.451",
                    fontweight="bold", fontsize=11)
    ax[1].legend(fontsize=9)
    ax[1].grid(ls=":", alpha=.5)
    fig.tight_layout()
    save(fig, "18_스컴_24일.png", OUT_FP)


if __name__ == "__main__":
    fig_width()
    fig_patch()
    fig_change()
    fig_compare()
    fig_inner()
    fig_glint_corr()
    fig_glint_split()
    print("→", OUT, "·", OUT_FP)
