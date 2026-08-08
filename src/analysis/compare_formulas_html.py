# -*- coding: utf-8 -*-
"""두 베이스라인 수식 비교 시각화 → 자체 문서화 HTML 생성.

    python src/analysis/compare_formulas_html.py [촬영일 ...] [--out <경로>]

왜 HTML 인가
------------
회의 요청 — *"수식1에서는 이렇게 나오고 2에서는 이렇게 나오기에 GT를 이렇게 잡았다,
우리 모델 결과는 이렇다 하고 사진 4개를 비교 분석시켜주며 기관에서도 이해할 수 있게"*

**그림이 신뢰받으려면 어떤 규칙으로 만들었는지가 그림과 함께 있어야 한다.**
그래서 산출 규칙·파라미터·정량 수치를 이미지와 같은 페이지에 싣는다.

산출 규칙 (SPEC 상수로 고정 — 바꾸면 페이지에도 자동 반영된다)
--------------------------------------------------------------
입력      All.tif (5밴드 절대반사율 0~1)
물마스크  NDWI = (G−N)/(G+N) > 0  ∧  nodata 아님        ← K-water 설명서 §2
식②      NDCI = (RE−R)/(RE+R) · 색상 고정 −0.10~+0.30 · 임계 0.10
식①      회남 알고리즘(자연로그) · 색상 = 그날 물화소 5~95 분위수
          임계 = **식②와 같은 면적이 되는 분위수** (면적 정합)
후처리    두 식 모두 algae_rule.clean() 동일 적용
"""

import argparse
import base64
import io
import json
import os
import sys
import warnings

import numpy as np
import rasterio
from rasterio.enums import Resampling

warnings.filterwarnings("ignore")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import colors as mcolors, font_manager

# 그림 제목에 한글이 들어가므로 폰트를 명시한다 (없으면 네모로 깨진다)
for _cand in ("Malgun Gothic", "NanumGothic", "Gulim", "Batang"):
    if any(_cand in f.name for f in font_manager.fontManager.ttflist):
        matplotlib.rcParams["font.family"] = _cand
        break
matplotlib.rcParams["axes.unicode_minus"] = False

from _paths import DERIVED, RAW, ROOT  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "apps", "algae_labeler", "tools"))
import algae_rule  # noqa: E402

# ── 산출 규칙 (SPEC) ──────────────────────────────────────────────
SPEC = {
    "입력": "All.tif — 5밴드 절대반사율(0~1), K-water 납품 정사영상",
    "표시 해상도": "긴 변 1400px 로 축소 (rasterio 오버뷰, 평균 리샘플)",
    "물 마스크": "NDWI = (Green−NIR)/(Green+NIR) > 0 ∧ nodata 아님  [K-water 설명서 §2]",
    "식② NDCI": "(RedEdge−Red)/(RedEdge+Red) · 색상 고정 −0.10~+0.30 · 이진화 임계 0.10",
    "식① 회남": "자연로그 14항 식 · 색상 = 그날 물화소 5~95 분위수 (촬영일 간 절대비교 불가)",
    "식① 임계": "식②와 동일 면적이 되도록 분위수로 결정 — '얼마나'가 아니라 '어디를' 비교",
    "후처리": "두 식 모두 algae_rule.clean() : 7px 박스평균 → 열기(r=2) → 400px 미만 제거 → 400px 미만 구멍 메움",
}
NDCI_VMIN, NDCI_VMAX, NDCI_THR = -0.10, 0.30, 0.10
LONG_SIDE = 1400


def honam(b, g, r, re_, n):
    with np.errstate(all="ignore"):
        s = b + r + g + n
        return 2.7182818284 ** (
            102.948
            - 24.4753 * np.log(b) - 90.6903 * np.log(g) + 57.8104 * np.log(r)
            + 2.722 * np.log(re_) + 54.183 * np.log(n)
            + 49.9631 * ((n - r) / (n + r)) + 4.8174 * ((n - re_) / (n + re_))
            - 116.6939 * ((n - g) / (n + g)) - 4.8862 * (n / g)
            - 76.5456 * ((n - b) / (n + b))
            - 139.2102 * (b / s) - 299.3518 * (r / s) + 28.6047 * (g / s))


def load(date):
    ana = os.path.join(RAW, date, "Analysis")
    pa = os.path.join(ana, "All.tif")
    with rasterio.open(pa) as s:
        sc = LONG_SIDE / max(s.width, s.height)
        h, w = max(1, int(s.height * sc)), max(1, int(s.width * sc))
        a = s.read(out_shape=(s.count, h, w), resampling=Resampling.average).astype("float64")
        a[a == s.nodata] = np.nan
    ga = None
    pg = os.path.join(ana, "greenalgae.tif")
    if os.path.isfile(pg):
        with rasterio.open(pg) as s:
            # 단일 밴드는 out_shape 를 (h, w) 로 준다 — All.tif 와 같은 격자에 맞춘다
            ga = s.read(1, out_shape=(h, w), resampling=Resampling.average).astype("float64")
            if s.nodata is not None:
                ga[ga == s.nodata] = np.nan
    return a, ga


def stretch(x, lo=2, hi=98):
    v = x[np.isfinite(x)]
    if v.size == 0:
        return np.zeros_like(x)
    p, q = np.percentile(v, [lo, hi])
    return np.clip((x - p) / (q - p + 1e-12), 0, 1)


def png_b64(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=96, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def panel(img, title, cmap=None, vmin=None, vmax=None, cbar=None, rgb=None):
    ref = rgb if rgb is not None else img
    fig, ax = plt.subplots(figsize=(5.2, 5.2 * ref.shape[0] / max(ref.shape[1], 1)))
    if rgb is not None:
        ax.imshow(rgb)
    if img is not None and rgb is None:
        im = ax.imshow(img, cmap=cmap, vmin=vmin, vmax=vmax, interpolation="nearest")
        if cbar:
            plt.colorbar(im, ax=ax, fraction=0.035, pad=0.01).set_label(cbar, fontsize=8)
    ax.set_title(title, fontsize=10)
    ax.axis("off")
    return png_b64(fig)


def overlay(rgb, masks, colors, title):
    fig, ax = plt.subplots(figsize=(5.2, 5.2 * rgb.shape[0] / rgb.shape[1]))
    ax.imshow(rgb)
    for m, c in zip(masks, colors):
        rgba = np.zeros((*m.shape, 4))
        rgba[..., :3] = mcolors.to_rgb(c)
        rgba[..., 3] = np.where(m, 0.65, 0)
        ax.imshow(rgba)
    ax.set_title(title, fontsize=10)
    ax.axis("off")
    return png_b64(fig)


def process(date):
    a, ga = load(date)
    b, g, r, re_, n = a
    with np.errstate(all="ignore"):
        ndwi = (g - n) / (g + n)
        ndci = (re_ - r) / (re_ + r)
    valid = np.isfinite(a).all(0)
    water = (ndwi > 0) & valid

    h1 = np.where(water, honam(b, g, r, re_, n), np.nan)
    h1 = np.where(np.isfinite(h1) & (h1 > 0), h1, np.nan)

    # 식② 이진화 (팀 기본 임계) → 면적 산출
    m2 = algae_rule.algae_mask(np.nan_to_num(np.where(water, ndci, -1.0), nan=-1.0),
                               water, NDCI_THR)
    frac2 = m2.sum() / max(water.sum(), 1)

    # 식① — 같은 면적이 되는 분위수를 임계로 (면적 정합)
    hv = h1[np.isfinite(h1)]
    if hv.size and frac2 > 0:
        thr1 = float(np.quantile(hv, max(0.0, 1 - frac2)))
    else:
        thr1 = float("inf")
    m1 = algae_rule.clean(np.nan_to_num(h1, nan=-np.inf) > thr1, water)

    inter = m1 & m2
    only1, only2 = m1 & ~m2, m2 & ~m1
    union = m1 | m2
    iou = inter.sum() / max(union.sum(), 1)

    rgb = np.dstack([stretch(r), stretch(g), stretch(b)])
    lo, hi = (np.percentile(hv, [5, 95]) if hv.size else (0, 1))

    imgs = {
        "rgb": panel(None, "① RGB 자연색 (밴드 3·2·1)", rgb=rgb),
        "kwater": (panel(np.where(water, ga, np.nan), "② K-water 납품 greenalgae.tif",
                         cmap="YlGn", vmin=0,
                         vmax=float(np.nanpercentile(ga[water], 95)) if ga is not None and water.any() else 1,
                         cbar="산출값") if ga is not None else None),
        "f1": panel(h1, f"③ 식① 회남 알고리즘  (색상 {lo:.2g}~{hi:.2g})",
                    cmap="YlGn", vmin=lo, vmax=hi, cbar="Chl-a 추정"),
        "f2": panel(np.where(water, ndci, np.nan),
                    f"④ 식② NDCI  (색상 고정 {NDCI_VMIN}~{NDCI_VMAX})",
                    cmap="RdYlGn", vmin=NDCI_VMIN, vmax=NDCI_VMAX, cbar="NDCI"),
        "cmp": overlay(rgb, [inter, only1, only2], ["#1a9850", "#2166ac", "#d73027"],
                       "⑤ 합의 지도  초록=교집합 · 파랑=식①만 · 빨강=식②만"),
    }
    stats = {
        "물 화소 비율": f"{water.mean():.1%}",
        "식② 임계": f"NDCI > {NDCI_THR}",
        "식② 녹조 면적(물 대비)": f"{frac2:.2%}",
        "식① 임계(면적 정합)": f"{thr1:.4g}",
        "식① 녹조 면적(물 대비)": f"{m1.sum()/max(water.sum(),1):.2%}",
        "교집합 IoU": f"{iou:.3f}",
        "교집합 / 합집합 화소": f"{int(inter.sum()):,} / {int(union.sum()):,}",
        "식①만": f"{int(only1.sum()):,}",
        "식②만": f"{int(only2.sum()):,}",
    }
    return imgs, stats, float(iou)


HTML_HEAD = """<meta charset="utf-8">
<title>베이스라인 두 수식 비교 — K-water 녹조탐지</title>
<style>
 :root{--bg:#fff;--fg:#1a1a1a;--mut:#666;--line:#e3e3e3;--accent:#1a6b3c;--card:#fafafa}
 @media (prefers-color-scheme:dark){:root{--bg:#141414;--fg:#e8e8e8;--mut:#9a9a9a;--line:#2e2e2e;--accent:#6fcf97;--card:#1c1c1c}}
 :root[data-theme=dark]{--bg:#141414;--fg:#e8e8e8;--mut:#9a9a9a;--line:#2e2e2e;--accent:#6fcf97;--card:#1c1c1c}
 :root[data-theme=light]{--bg:#fff;--fg:#1a1a1a;--mut:#666;--line:#e3e3e3;--accent:#1a6b3c;--card:#fafafa}
 body{background:var(--bg);color:var(--fg);font-family:-apple-system,'Malgun Gothic',sans-serif;
      line-height:1.6;max-width:1180px;margin:0 auto;padding:28px 20px 80px}
 h1{font-size:1.6rem;margin:0 0 6px;letter-spacing:-.3px}
 h2{font-size:1.15rem;margin:36px 0 10px;padding-bottom:6px;border-bottom:2px solid var(--accent)}
 h3{font-size:1rem;margin:22px 0 8px;color:var(--accent)}
 .sub{color:var(--mut);font-size:.9rem;margin-bottom:22px}
 table{border-collapse:collapse;width:100%;font-size:.86rem;margin:10px 0}
 th,td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}
 th{background:var(--card);font-weight:600;white-space:nowrap}
 code{background:var(--card);padding:1px 5px;border-radius:3px;font-size:.85em}
 .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:14px;margin:12px 0}
 .grid img{width:100%;height:auto;border:1px solid var(--line);border-radius:6px;background:#fff}
 .spec{background:var(--card);border-left:4px solid var(--accent);padding:12px 16px;border-radius:0 6px 6px 0;margin:14px 0}
 .spec table{margin:0}
 .note{color:var(--mut);font-size:.85rem;margin:8px 0}
 .scroll{overflow-x:auto}
</style>
"""


def build_html(results, spec):
    p = [HTML_HEAD]
    p.append("<h1>베이스라인 두 수식 비교</h1>")
    p.append('<div class="sub">K-water 제공 식① 회남 알고리즘 · 식② NDCI 를 '
             '동일 규칙으로 산출해 비교한다. 아래 규칙 그대로 생성됐다.</div>')

    p.append("<h2>산출 규칙</h2>")
    p.append('<div class="spec"><table>')
    for k, v in spec.items():
        p.append(f"<tr><th>{k}</th><td>{v}</td></tr>")
    p.append("</table></div>")
    p.append('<p class="note">※ 식①(농도)과 식②(무차원 지수)는 단위가 달라 같은 임계를 쓸 수 없다. '
             '그래서 <b>같은 면적을 잡도록 임계를 맞춘 뒤</b>, '
             '“얼마나 많이”가 아니라 <b>“어디를” 잡는지</b>를 비교한다.</p>')

    p.append("<h2>촬영일별 비교</h2>")
    for date, (imgs, stats, iou) in results.items():
        p.append(f"<h3>{date} — 두 식의 교집합 IoU {iou:.3f}</h3>")
        p.append('<div class="grid">')
        for k in ["rgb", "kwater", "f1", "f2", "cmp"]:
            if imgs.get(k):
                p.append(f'<img src="data:image/png;base64,{imgs[k]}" alt="{k}">')
        p.append("</div>")
        p.append('<div class="scroll"><table><tr>'
                 + "".join(f"<th>{k}</th>" for k in stats) + "</tr><tr>"
                 + "".join(f"<td>{v}</td>" for v in stats.values()) + "</tr></table></div>")

    p.append("<h2>요약</h2>")
    p.append("<table><tr><th>촬영일</th><th>교집합 IoU</th><th>식② 면적</th>"
             "<th>식① 면적</th><th>식①만</th><th>식②만</th></tr>")
    for date, (_, s, iou) in results.items():
        p.append(f"<tr><td>{date}</td><td>{iou:.3f}</td>"
                 f"<td>{s['식② 녹조 면적(물 대비)']}</td><td>{s['식① 녹조 면적(물 대비)']}</td>"
                 f"<td>{s['식①만']}</td><td>{s['식②만']}</td></tr>")
    p.append("</table>")
    p.append('<p class="note">교집합 IoU 가 높을수록 두 식이 같은 곳을 지목한다는 뜻이다. '
             '낮으면 “두 식이 갈리는 영역”이 넓다는 뜻이고, 그 영역이 곧 '
             '<b>사람이 판단해야 할 애매 구간</b>이다.</p>')
    return "\n".join(p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="*")
    ap.add_argument("--out", default=os.path.join(DERIVED, "compare", "두수식비교.html"))
    a = ap.parse_args()
    dates = a.dates or ["20220831", "20220920", "20230919", "20231012"]

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    results = {}
    for d in dates:
        if not os.path.isfile(os.path.join(RAW, d, "Analysis", "All.tif")):
            print(f"  {d}: All.tif 없음 — 건너뜀")
            continue
        print(f"  {d} 처리 중…")
        results[d] = process(d)

    html = build_html(results, SPEC)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(html)
    js = {d: s for d, (_, s, _) in results.items()}
    with open(os.path.splitext(a.out)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump({"spec": SPEC, "stats": js}, f, ensure_ascii=False, indent=2)
    print(f"\n생성: {a.out}  ({os.path.getsize(a.out)/1024**2:.1f} MB)")


if __name__ == "__main__":
    main()
