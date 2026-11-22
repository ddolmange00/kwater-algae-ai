# -*- coding: utf-8 -*-
"""발표 덱 아이콘 — 흑백 선화(line art)

    uv run python src/analysis/make_icons.py
    → 자료/발표그림/아이콘/*.png  (투명 배경 · 512px 정사각)

왜 코드로 그리나
----------------
목차·섹션 표지에 쓸 아이콘이 필요한데, 밖에서 받아온 아이콘은 굵기·여백·모서리
처리가 제각각이라 한 덱에 섞으면 어수선하다. 여기서는 **선 굵기 하나(LW)와
격자 하나**로 전부 그리므로 톤이 어긋나지 않는다. 색도 잉크 하나뿐이다.

규약
----
· 캔버스 100×100, 여백 12 (실제 그림은 12~88 안쪽)
· 선 굵기 LW=5, 끝·꺾임은 둥글게 — 작게 줄여도 뭉개지지 않는다
· 채우기 없음(선만). 강조가 필요하면 그 도형만 잉크로 채운다
· 글자 없음 — 아이콘 안에 글자를 넣으면 번역·수정 때 다시 그려야 한다
"""
from __future__ import annotations

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Circle, FancyBboxPatch, Polygon, Rectangle, Wedge

from _paths import ROOT

OUT = os.path.join(ROOT, "자료", "발표그림", "아이콘")
INK = "#111111"          # main() 에서 흰색 세트를 만들 때 바꿔 끼운다
PAPER = "#FFFFFF"        # 겹친 선을 가릴 때 쓰는 바탕색 (흰색 세트에서는 검정)
LW = 5.0
SIZE_PX = 512


def _canvas():
    fig, ax = plt.subplots(figsize=(SIZE_PX / 100, SIZE_PX / 100))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.subplots_adjust(0, 0, 1, 1)
    return fig, ax


def _line(ax, xs, ys, lw=LW, ls="-"):
    ax.plot(xs, ys, color=INK, lw=lw, ls=ls,
            solid_capstyle="round", solid_joinstyle="round", zorder=3)


def _circle(ax, x, y, r, fill=False, lw=LW):
    ax.add_patch(Circle((x, y), r, fill=fill, facecolor=INK if fill else "none",
                        edgecolor=INK, lw=lw, zorder=3))


def _rrect(ax, x, y, w, h, r=6, fill=False, lw=LW):
    ax.add_patch(FancyBboxPatch((x + r, y + r), w - 2 * r, h - 2 * r,
                                boxstyle=f"round,pad={r}",
                                fill=fill, facecolor=INK if fill else "none",
                                edgecolor=INK, lw=lw, zorder=3))


def _save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    p = os.path.join(OUT, f"{name}.png")
    fig.savefig(p, dpi=100, transparent=True)
    plt.close(fig)
    print(f"  {name}.png")


# ══════════════════════════════════════════════════════════════════
# 아이콘 정의 — 이름은 쓰임새로 짓는다
# ══════════════════════════════════════════════════════════════════
def ic_drone():
    """드론 — 네 팔 · 프로펠러 · 몸체 아래 카메라"""
    fig, ax = _canvas()
    _line(ax, [28, 72], [72, 28])
    _line(ax, [28, 72], [28, 72])
    for x, y in ((28, 72), (72, 72), (28, 28), (72, 28)):
        _circle(ax, x, y, 11)
    # 몸체를 흰색으로 채워 팔 선을 가린다 — 안 그러면 X 자가 몸체를 관통해 보인다
    ax.add_patch(FancyBboxPatch((41, 43), 18, 12, boxstyle="round,pad=5",
                                facecolor=PAPER, edgecolor=INK, lw=LW, zorder=4))
    _circle(ax, 50, 34, 5, fill=True, lw=0)
    _save(fig, "드론")


def ic_satellite():
    """위성 — 본체 · 양 날개 · 전파"""
    fig, ax = _canvas()
    _rrect(ax, 42, 42, 18, 22, r=4)
    for sx in (-1, 1):
        x0 = 50 + sx * 9
        ax.add_patch(Rectangle((x0 if sx > 0 else x0 - 24, 45), 24, 16,
                               fill=False, edgecolor=INK, lw=LW, zorder=3))
        _line(ax, [x0 + sx * 12, x0 + sx * 12], [45, 61], lw=3)
    _line(ax, [50, 50], [64, 74])
    for r in (14, 22):
        ax.add_patch(Wedge((50, 74), r, 35, 145, width=0, fill=False,
                           edgecolor=INK, lw=3.4, zorder=3))
    _save(fig, "위성")


def ic_layers():
    """다중분광 — 겹친 판 세 장"""
    fig, ax = _canvas()
    for i, y in enumerate((26, 45, 64)):
        pts = [(50, y + 14), (80, y), (50, y - 14), (20, y)]
        ax.add_patch(Polygon(pts, closed=True, fill=False,
                             edgecolor=INK, lw=LW if i == 2 else 3.6, zorder=3))
    _save(fig, "다중분광")


def ic_map():
    """분포도 — 접힌 지도 위 등고선"""
    fig, ax = _canvas()
    _line(ax, [18, 38, 62, 82, 82, 62, 38, 18, 18],
              [26, 18, 30, 22, 74, 82, 70, 78, 26])
    _line(ax, [38, 38], [18, 70], lw=3)
    _line(ax, [62, 62], [30, 82], lw=3)
    _line(ax, [26, 34, 46, 56], [50, 58, 46, 54], lw=3)
    _save(fig, "분포도")


def ic_brush():
    """라벨링 — 붓"""
    fig, ax = _canvas()
    _line(ax, [64, 84], [58, 78])
    ax.add_patch(Polygon([(58, 52), (74, 68), (64, 78), (48, 62)],
                         closed=True, fill=False, edgecolor=INK, lw=LW, zorder=3))
    ax.add_patch(Polygon([(48, 62), (58, 52), (34, 30), (26, 38)],
                         closed=True, fill=False, edgecolor=INK, lw=LW, zorder=3))
    _line(ax, [26, 20], [38, 22], lw=3.4)
    _save(fig, "라벨링")


def ic_network():
    """학습 모델 — 두 층 신경망"""
    fig, ax = _canvas()
    left = [(26, 30), (26, 50), (26, 70)]
    mid = [(50, 38), (50, 62)]
    right = [(74, 50)]
    for a in left:
        for b in mid:
            _line(ax, [a[0], b[0]], [a[1], b[1]], lw=2.4)
    for a in mid:
        for b in right:
            _line(ax, [a[0], b[0]], [a[1], b[1]], lw=2.4)
    for x, y in left + mid:
        _circle(ax, x, y, 7.5, lw=4)
    _circle(ax, *right[0], 7.5, fill=True, lw=0)
    _save(fig, "학습모델")


def ic_clock():
    """처리 시간 — 시계"""
    fig, ax = _canvas()
    _circle(ax, 50, 50, 32)
    _line(ax, [50, 50], [50, 70])
    _line(ax, [50, 66], [50, 50])
    _save(fig, "시간")


def ic_alert():
    """문제 상황 — 경고 삼각형"""
    fig, ax = _canvas()
    ax.add_patch(Polygon([(50, 82), (84, 24), (16, 24)], closed=True,
                         fill=False, edgecolor=INK, lw=LW, zorder=3,
                         joinstyle="round"))
    _line(ax, [50, 50], [62, 44])
    _circle(ax, 50, 35, 2.6, fill=True, lw=0)
    _save(fig, "문제상황")


def ic_search():
    """분석 · 조사 — 돋보기"""
    fig, ax = _canvas()
    _circle(ax, 44, 56, 24)
    _line(ax, [61, 80], [39, 20])
    _save(fig, "분석")


def ic_target():
    """정확도 — 과녁"""
    fig, ax = _canvas()
    _circle(ax, 50, 50, 32)
    _circle(ax, 50, 50, 18, lw=4)
    _circle(ax, 50, 50, 6, fill=True, lw=0)
    _save(fig, "정확도")


def ic_reflect():
    """반사율 — 수면에 입사·반사하는 광선"""
    fig, ax = _canvas()
    _line(ax, [14, 86], [40, 40])          # 수면
    _line(ax, [26, 50], [78, 42])
    _line(ax, [50, 74], [42, 78])
    for x in (20, 34, 62, 78):
        _line(ax, [x - 5, x + 5], [30, 30], lw=3)
    _save(fig, "반사율")


def ic_stitch():
    """정사영상 합성 — 조각을 이어 붙임"""
    fig, ax = _canvas()
    ax.add_patch(Rectangle((18, 44), 30, 30, fill=False, edgecolor=INK, lw=LW, zorder=3))
    ax.add_patch(Rectangle((40, 30), 30, 30, fill=False, edgecolor=INK, lw=3.4, zorder=3))
    ax.add_patch(Rectangle((58, 48), 26, 26, fill=False, edgecolor=INK, lw=3.4, zorder=3))
    _save(fig, "정사영상")


def ic_folder():
    """자료 · 데이터 — 폴더"""
    fig, ax = _canvas()
    _line(ax, [18, 18, 42, 48, 82, 82, 18],
              [30, 70, 70, 62, 62, 30, 30])
    _line(ax, [18, 82], [50, 50], lw=3)
    _save(fig, "자료")


def ic_check():
    """결과 · 완료 — 원 안의 체크"""
    fig, ax = _canvas()
    _circle(ax, 50, 50, 32)
    _line(ax, [34, 45, 68], [51, 39, 63])
    _save(fig, "결과")


def ic_plan():
    """향후 계획 — 오른쪽 화살표와 점"""
    fig, ax = _canvas()
    _line(ax, [16, 76], [50, 50])
    _line(ax, [60, 76, 60], [34, 50, 66])
    for x in (16, 38):
        _circle(ax, x, 50, 5, fill=True, lw=0)
    _save(fig, "계획")


def ic_doc():
    """보고서 · 문서"""
    fig, ax = _canvas()
    _line(ax, [26, 26, 58, 74, 74, 26], [18, 82, 82, 66, 18, 18])
    _line(ax, [58, 58, 74], [82, 66, 66], lw=3.4)
    for y in (36, 46, 56):
        _line(ax, [36, 64], [y, y], lw=3)
    _save(fig, "보고서")


def ic_grid():
    """격자 · 규격"""
    fig, ax = _canvas()
    for v in (22, 44, 56, 78):
        _line(ax, [v, v], [22, 78], lw=3.4 if v in (44, 56) else LW)
        _line(ax, [22, 78], [v, v], lw=3.4 if v in (44, 56) else LW)
    _save(fig, "격자")


ICONS = [ic_drone, ic_satellite, ic_layers, ic_map, ic_brush, ic_network,
         ic_clock, ic_alert, ic_search, ic_target, ic_reflect, ic_stitch,
         ic_folder, ic_check, ic_plan, ic_doc, ic_grid]


def main():
    global INK, PAPER, OUT
    base = OUT

    def run(tag):
        print(f"\n{tag} → {os.path.relpath(OUT, ROOT)}")
        for f in ICONS:
            try:
                f()
            except Exception as ex:
                print(f"  실패 {f.__name__}: {type(ex).__name__}: {ex}")

    run("검정 아이콘")

    # 흰색 세트 — 검정 섹션 간지용.
    # 검정 바탕에 검정 아이콘을 얹으려고 흰 판을 깔았더니 스티커처럼 보였다.
    INK, PAPER = "#FFFFFF", "#111111"
    OUT = os.path.join(base, "흰")
    run("흰색 아이콘")

    INK, PAPER, OUT = "#111111", "#FFFFFF", base
    print(f"\n{len(ICONS)}개 × 2벌")


if __name__ == "__main__":
    main()
