# -*- coding: utf-8 -*-
r"""분포도 만들기 — 원본 정사영상 위에 녹조를 얹은 발표용 지도.

    python v1/tools/make_map.py 20221013
    python v1/tools/make_map.py 20221013 --classes           # 등급 범례판
    python v1/tools/make_map.py 20221021 --source heat       # 모델 결과로

녹조만 흰 배경에 떠 있으면 "어디인지" 읽히지 않는다. 같은 격자로 만든 RGB 정사영상을
배경으로 깔면 호안선·도로·산지가 함께 보여 위치를 짚을 수 있다.

색 규칙 (docs 의 dataviz 지침):
    · 배경 RGB 는 **회색조**로 눕힌다. 배경이 컬러면 녹조 색과 경쟁해서 둘 다 안 읽힌다.
      회색조로 깔면 색이 있는 화소 = 데이터, 라는 규칙이 화면에 성립한다.
    · 연속 자료는 **단일 색상 램프**(밝음→어두움)를 쓴다. 무지개(turbo/jet)는 밝기가
      단조롭지 않아 크기 비교가 깨지고 색각이상에서 무너진다.
    · 등급판(--classes)은 상태 색(관심/경계/대발생)을 쓰되 **반드시 글자 라벨과 함께**
      낸다. 색만으로 뜻을 지지 않게 한다.

입력은 sfm.py(또는 mosaic.py) 산출물 두 장이다. 같은 격자여야 한다.
    <src>_sfm.tif   값 (NDCI·heat 등. 물 아닌 곳은 NaN)
    rgb_sfm.tif     배경 RGB

출력  map_<source>.png       발표용 (범례·축척·방위·좌표)
      map_<source>_rgb.tif   지오레퍼런싱 8bit RGB — QGIS·웹지도에 그대로 얹을 수 있다
"""
import argparse
import math
import os
import sys

import numpy as np
import tifffile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mosaic as M
import sfm as S

# ── 색 (dataviz 기준 팔레트) ─────────────────────────────────────────
SEQ_BLUE = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7",
            "#3987e5", "#2a78d6", "#256abf", "#1c5cab", "#184f95", "#104281", "#0d366b"]
STATUS = {"good": "#0ca30c", "warning": "#fab219", "serious": "#ec835a",
          "critical": "#d03b3b"}
INK, INK2, MUTED = "#0b0b0b", "#52514e", "#898781"
SURFACE = "#fcfcfb"

# 녹조 등급 (NDCI). 조류경보제의 세포수 기준이 아니라 **지수 구간**이다 — 라벨에 명시한다.
#   ※ 최하 등급 하한은 −1 이다. 맑은 물의 NDCI 는 음수라(20221013 물 화소 p50 −0.024)
#     0 에서 끊으면 수면의 3분의 2가 어느 등급에도 안 걸려 지도에서 사라진다.
CLASSES = [(-1.00, 0.05, "낮음",       STATUS["good"]),
           (0.05, 0.10, "관심",       STATUS["warning"]),
           (0.10, 0.20, "경계",       STATUS["serious"]),
           (0.20, 1.00, "높음(대발생)", STATUS["critical"])]


def hex2rgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255.0


def ramp(vals, colors=SEQ_BLUE):
    """0~1 값 → RGB. 문서화된 램프 스텝들을 선형 보간한다."""
    C = np.stack([hex2rgb(c) for c in colors])
    t = np.clip(vals, 0, 1) * (len(C) - 1)
    i = np.clip(t.astype(int), 0, len(C) - 2)
    f = (t - i)[..., None]
    return C[i] * (1 - f) + C[i + 1] * f


def gray_basemap(rgb, lo_out=0.42, hi_out=0.93, flatten=201, gain=1.0):
    """RGB 정사영상 → 회색조 배경.

    밝기를 좁은 밝은 구간으로 눕혀 오버레이가 살게 한다. 그리고 **국소 평균을 빼서**
    프레임 경계 계단을 지운다 — 프레임마다 DLS 조도가 달라 반사율을 그대로 합치면
    풋프린트 모양의 큰 사각 얼룩이 남는다(기하 문제가 아니다). 계단은 저주파라
    큰 커널의 국소 평균에 잡히고, 도로·능선 같은 고주파 질감은 그대로 남는다.
    flatten=0 이면 이 보정을 끈다.
    """
    v = rgb[np.isfinite(rgb)]
    lo, hi = np.percentile(v, (2, 98))
    x = np.clip((rgb - lo) / max(hi - lo, 1e-9), 0, 1)
    g = (x[..., 0] * 0.299 + x[..., 1] * 0.587 + x[..., 2] * 0.114).astype(np.float32)
    if flatten:
        import cv2
        m = np.isfinite(g).astype(np.float32)
        gf = np.nan_to_num(g, nan=0.0)
        k = (flatten | 1, flatten | 1)
        loc = cv2.blur(gf, k) / np.maximum(cv2.blur(m, k), 1e-6)
        # gain 은 1 근처로 둔다. 크게 주면 고주파가 증폭돼 숲이 흑백 노이즈로 튀고
        # 배경이 주인공 자리를 뺏는다. 배경은 위치를 짚어주는 맥락이어야 한다.
        g = 0.5 + (g - loc) * gain
    g = np.clip(g, 0, 1)
    g = lo_out + g * (hi_out - lo_out)
    return np.repeat(g[..., None], 3, axis=2)


def main():
    ap = argparse.ArgumentParser(description="정사영상 배경 + 녹조 분포도")
    ap.add_argument("date")
    ap.add_argument("--sfm", default="./sfm", help="산출물 폴더 (mosaic 결과면 ./mosaic)")
    ap.add_argument("--stem", default="_sfm", help="파일 접미사 (mosaic 결과면 _median)")
    ap.add_argument("--source", default="ndci", help="ndci · heat · prob …")
    ap.add_argument("--vmin", type=float, default=0.0)
    ap.add_argument("--vmax", type=float, default=0.30, help="NDCI 표시 상한 (팀 기준 0.30)")
    ap.add_argument("--classes", action="store_true", help="연속 대신 등급 범례로")
    ap.add_argument("--min-count", type=int, default=2,
                    help="이 겹 미만인 셀은 신뢰도가 낮아 색칠하지 않는다")
    ap.add_argument("--color-basemap", action="store_true", help="배경을 컬러로 (기본 회색조)")
    ap.add_argument("--dpi", type=int, default=150)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    d = os.path.join(a.sfm, a.date)
    vp = os.path.join(d, f"{a.source}{a.stem}.tif")
    bp = os.path.join(d, f"rgb{a.stem}.tif")
    cp = os.path.join(d, f"{a.source}{a.stem}_count.tif")
    for p in (vp, bp):
        if not os.path.exists(p):
            raise SystemExit(f"{p} 가 없다.\n"
                             f"  python v1/tools/sfm.py {a.date} --stage render "
                             f"--source {'rgb' if p == bp else a.source}  를 먼저 돌릴 것.")

    with tifffile.TiffFile(vp) as t:
        val = t.pages[0].asarray()
        x0, y_top, cell, _ = M.read_geokeys(t.pages[0])
    base = tifffile.imread(bp)
    cnt = tifffile.imread(cp) if os.path.exists(cp) else None
    if base.shape[:2] != val.shape[:2]:
        raise SystemExit(f"격자가 다르다: 값 {val.shape[:2]} vs 배경 {base.shape[:2]}. "
                         f"같은 --cell 로 렌더했는지 확인할 것.")
    H, W = val.shape[:2]
    print(f"[지도] {W} x {H} @ {cell} m · 원점 E{x0:.0f} N{y_top:.0f} (UTM 52N)")

    img = base.astype(np.float32) if a.color_basemap else None
    if img is not None:
        v = img[np.isfinite(img)]
        lo, hi = np.percentile(v, (2, 98))
        img = np.clip((img - lo) / max(hi - lo, 1e-9), 0, 1)
    else:
        img = gray_basemap(base.astype(np.float32))
    img[~np.isfinite(img)] = 1.0

    # ── 오버레이: 물에서만, 중복도 낮은 곳 제외 ──
    ok = np.isfinite(val)
    if cnt is not None:
        ok &= cnt >= a.min_count
    n_lo = int((np.isfinite(val) & ~ok).sum())
    if n_lo:
        print(f"[지도] 중복도 {a.min_count}겹 미만이라 색칠 제외한 셀 {n_lo:,}")

    if a.classes:
        over = np.zeros((H, W, 3), np.float32)
        alpha = np.zeros((H, W), np.float32)
        for lo_, hi_, _, hexc in CLASSES:
            m = ok & (val >= lo_) & (val < hi_)
            over[m] = hex2rgb(hexc)
            alpha[m] = 0.80
        shown = [(lab, hexc, int((ok & (val >= lo_) & (val < hi_)).sum()))
                 for lo_, hi_, lab, hexc in CLASSES]
    else:
        t = np.clip(np.nan_to_num((val - a.vmin) / max(a.vmax - a.vmin, 1e-9), nan=0.0), 0, 1)
        over = ramp(t)
        # 낮은 값은 거의 투명하게 둔다. 바닥 알파를 높이면 물 전체가 균일한 워시가 되어
        # "어디가 높은가"가 안 보인다 — 옅은 틴트로 분석 범위만 알리고 신호에서 진해진다.
        alpha = np.where(ok, 0.10 + 0.80 * t ** 0.7, 0.0)
        shown = None

    comp = img * (1 - alpha[..., None]) + over * alpha[..., None]
    comp = np.clip(comp, 0, 1)

    # ── 지오레퍼런싱 8bit RGB (QGIS·웹지도용) ──
    outdir = a.out or d
    os.makedirs(outdir, exist_ok=True)
    tif_out = os.path.join(outdir, f"map_{a.source}_rgb.tif")
    keys = [1, 1, 0, 4, 1024, 0, 1, 1, 1025, 0, 1, 1, 3072, 0, 1, M.EPSG_UTM52N,
            3076, 0, 1, 9001]
    extra = [(33550, "d", 3, (float(cell), float(cell), 0.0), True),
             (33922, "d", 6, (0.0, 0.0, 0.0, float(x0), float(y_top), 0.0), True),
             (34735, "H", len(keys), tuple(keys), True)]
    tifffile.imwrite(tif_out, (comp * 255).astype(np.uint8), photometric="rgb",
                     compression="zlib", extratags=extra)
    print(f"[저장] {tif_out}  (EPSG:{M.EPSG_UTM52N}, 8bit RGB)")

    # ── 발표용 PNG ──
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.patches import Patch, Rectangle
    have = {f.name for f in font_manager.fontManager.ttflist}
    for c in ("Malgun Gothic", "NanumGothic", "AppleGothic", "Noto Sans CJK KR"):
        if c in have:
            plt.rcParams["font.family"] = c
            plt.rcParams["axes.unicode_minus"] = False
            break

    fig_w = 12.0
    fig = plt.figure(figsize=(fig_w, fig_w * H / W + 1.6), facecolor=SURFACE)
    ax = fig.add_axes([0.06, 0.06, 0.88, 0.84])
    ax.imshow(comp, extent=[x0, x0 + W * cell, y_top - H * cell, y_top],
              interpolation="nearest")
    ax.set_facecolor(SURFACE)

    # 좌표 눈금: UTM 격자에 위경도 라벨을 붙인다 (현장에서 쓰는 건 위경도다)
    xt = np.linspace(x0, x0 + W * cell, 5)[1:-1]
    yt = np.linspace(y_top - H * cell, y_top, 5)[1:-1]
    la_x, lo_x = S.utm52n_inv(xt, np.full_like(xt, y_top - H * cell / 2))
    la_y, lo_y = S.utm52n_inv(np.full_like(yt, x0 + W * cell / 2), yt)
    ax.set_xticks(xt); ax.set_xticklabels([f"{v:.4f}°E" for v in lo_x])
    ax.set_yticks(yt); ax.set_yticklabels([f"{v:.4f}°N" for v in la_y])
    ax.tick_params(colors=MUTED, labelsize=9, length=3)
    for s in ax.spines.values():
        s.set_color("#e1e0d9")

    # 축척 막대
    span = W * cell
    bar = 10 ** math.floor(math.log10(span / 4))
    bar = max([b for b in (bar, bar * 2, bar * 5) if b <= span / 3.5] or [bar])
    bx, by = x0 + span * 0.04, y_top - H * cell + H * cell * 0.05
    ax.add_patch(Rectangle((bx, by), bar, H * cell * 0.008,
                           facecolor=INK, edgecolor="none", zorder=5))
    ax.text(bx + bar / 2, by + H * cell * 0.018,
            f"{bar:,.0f} m" if bar < 1000 else f"{bar/1000:,.0f} km",
            ha="center", va="bottom", color=INK, fontsize=9, zorder=5)
    # 방위
    nx, ny = x0 + span * 0.955, y_top - H * cell * 0.10
    ax.annotate("N", xy=(nx, ny), xytext=(nx, ny - H * cell * 0.055),
                ha="center", va="top", color=INK, fontsize=11, fontweight="bold",
                arrowprops=dict(arrowstyle="-|>", color=INK, lw=1.6), zorder=5)

    lab = {"ndci": "NDCI (녹조 지수)", "heat": "녹조 지수 (모델 × NDCI)",
           "prob": "녹조 확률", "mask": "녹조 이진"}.get(a.source, a.source)
    ax.set_title(f"대청호 회남수역  {a.date[:4]}-{a.date[4:6]}-{a.date[6:]}   {lab}",
                 color=INK, fontsize=15, pad=14, loc="left")

    if a.classes:
        ax.legend(handles=[Patch(facecolor=h, edgecolor="none",
                                 label=f"{l}   {c*cell*cell/1e4:,.1f} ha")
                           for l, h, c in shown],
                  loc="upper left", frameon=True, facecolor=SURFACE,
                  edgecolor="#e1e0d9", fontsize=10, title="녹조 등급 (NDCI 구간)",
                  title_fontsize=10, labelcolor=INK2)
    else:
        cax = fig.add_axes([0.06, 0.955, 0.30, 0.018])
        g = np.linspace(0, 1, 256)[None, :]
        cax.imshow(ramp(np.repeat(g, 8, 0)), aspect="auto", extent=[a.vmin, a.vmax, 0, 1])
        cax.set_yticks([])
        cax.set_xticks(np.linspace(a.vmin, a.vmax, 4))
        cax.tick_params(colors=MUTED, labelsize=8, length=2)
        cax.set_title(lab, color=INK2, fontsize=9, pad=4, loc="left")
        for s in cax.spines.values():
            s.set_color("#e1e0d9")

    src = "6dof SfM" if a.stem == "_sfm" else "평면 모자이크"
    fig.text(0.94, 0.012,
             f"{src} · {cell:g} m 격자 · EPSG:32652 · 배경 = 드론 RGB 정사영상"
             + (f" · 중복도 {a.min_count}겹 이상만 표시" if a.min_count > 1 else ""),
             ha="right", va="bottom", color=MUTED, fontsize=8)

    png = os.path.join(outdir, f"map_{a.source}.png")
    fig.savefig(png, dpi=a.dpi, facecolor=SURFACE)
    plt.close(fig)
    print(f"[저장] {png}")

    if shown:
        tot = sum(c for _, _, c in shown)
        print("[등급별 면적]")
        for l, _, c in shown:
            print(f"   {l:12s} {c*cell*cell/1e4:8.1f} ha  ({100*c/max(tot,1):5.1f}%)")


if __name__ == "__main__":
    main()
