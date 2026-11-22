# -*- coding: utf-8 -*-
"""발표 덱 그림 공통 양식 — 템플릿(`Copy-of-Campaign-Strategy.pptx`)에서 뽑은 값

    from _deckstyle import *        # 색·폰트 적용 + clean · save 제공

두 그림 스크립트(`make_figures_0814.py` · `make_figures_plan.py`)가 이것 하나를 공유한다.
색·폰트를 바꿀 일이 생기면 **여기만** 고친다.

⚠ 여기를 고치면 **그림 24장을 전부 다시 만들어야 한다** — 슬라이드 배경과 그림 배경이
  어긋나면 그림이 흰 네모로 떠 보인다.
      uv run python src/analysis/make_figures_0810.py
      uv run python src/analysis/make_figures_0814.py
      uv run python src/analysis/make_figures_plan.py

── 색 (2026-08-12 흑백으로 재교체) ────────────────────────
    배경        #FFFFFF (순백)
    1차 잉크    #111111      본문 #444444      보조 #888888
    연한 면     #F2F2F2      선·테두리 #DDDDDD      진한 면(흰 글자) #111111
    **유채색 없음.** 강조는 색이 아니라 굵기·크기·여백으로 준다.

    ⚠ 보라(템플릿 원본) → 잉크+앰버 → **완전 흑백** 순으로 두 번 바꿨다.
      "화려하다"는 판단이 두 번 나왔으므로 유채색을 아예 없앤다.

── 차트 색 결정 근거 (흑백) ────────────────────────────────
    2계열 = #111111(잉크) + #B4B4B4(회색)
      배경 #FFFFFF 대비  18.88 : 1  /  2.30 : 1
      두 계열 사이 대비 8.22 : 1     ← 명도차가 커서 흑백에서도 갈린다
    ⚠ 회색(#B4B4B4)은 배경 대비 2.30 이라 **작은 마크·가는 선에는 쓰지 않는다**.
      막대·큰 면적에만 쓰고, 점·선 계열이면 잉크와 파선(dash)으로 가른다.
    ⚠ 3계열 이상이면 색을 늘리지 말고 **패턴(해칭)이나 분리 축**으로 간다.

── 그림 크기 (2026-08-12 신설 — 억지 확대·축소를 없애기 위함) ──
    발표 덱(`make_deck_0814.js`)이 각 그림의 **슬라이드 위 실제 크기(inch)** 를
    `자료/발표그림/슬롯규격.json` 으로 내보낸다. 아래 `save()` 가 그 값을 읽어
    **정확히 그 크기로** 저장하므로 PPT 안에서 늘어나거나 줄지 않는다.
      · 슬롯이 있으면  figsize = 슬롯 크기 · `bbox_inches` 미사용(쓰면 크기가 바뀐다)
      · 슬롯이 없으면  종전대로 `bbox_inches="tight"`
    ⇒ 순서는 **덱 실행(규격 산출) → 그림 재생성 → 덱 재실행** 이다.

── 그림 안에 넣는 글자 (PRINCIPLES §7-6-b) ─────────────────
    데이터 값 · 데이터 이름 · 축/단위 · 범례 **뿐**.
    해석·주장·결론은 넣지 않는다 — 슬라이드 본문이 맡는다.
"""
from __future__ import annotations

import os
import sys

import matplotlib.pyplot as plt
from matplotlib import font_manager

# ── 폰트 ──────────────────────────────────────────────────────────────
# **한 벌만 쓴다 (맑은 고딕).** 슬라이드 본문 폰트와 같은 것이라 그림이 따로 놀지 않는다.
#
# ⚠ Roboto + 맑은 고딕 **폴백 조합을 썼다가 되돌렸다** (2026-08-12 실측)
#   숫자·영문은 Roboto, 한글은 맑은 고딕이 받도록 두 벌을 겹쳤더니
#   **세로로 회전한 축 라벨에서 한글이 서로 겹쳐** 읽히지 않았다
#   ("처리 시간 (분)" · "AUC (상위 10% 판별)" 실측 확인).
#   회전 텍스트의 글자 이송량을 폴백 경계에서 잘못 잡는 문제다.
#   → **글꼴 조화보다 안 깨지는 것이 우선한다.**
#
# ⚠ Noto Sans KR 도 탈락했다 — 이 PC 에는 Thin(100) 하나만 설치돼 bold 가 먹지 않았다
#   (`findfont: Failed to find font weight bold, now using 100`).
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))

_have = {f.name for f in font_manager.fontManager.ttflist}


def _weights(name):
    return {f.weight for f in font_manager.fontManager.ttflist if f.name == name}


# 굵기 2종 이상인 것을 먼저 (bold 가 실제로 먹어야 한다)
_KR = next((f for f in ("Malgun Gothic", "Noto Sans KR", "Segoe UI")
            if f in _have and len(_weights(f)) >= 2),
           next((f for f in ("Malgun Gothic", "Noto Sans KR", "Segoe UI")
                 if f in _have), "sans-serif"))

FAMILY = [_KR]
FONT = " + ".join(FAMILY)
plt.rcParams["font.family"] = FAMILY
plt.rcParams["axes.unicode_minus"] = False
# 로그 눈금은 mathtext 로 그려지는데 한글 폰트에 U+2212(−) 글리프가 없어 네모로 깨진다.
# 되도록 눈금을 평문으로 주고, 불가피하면 수식 글꼴만 DejaVu 로 되돌린다.
plt.rcParams["mathtext.fontset"] = "dejavusans"

# ── 색 ────────────────────────────────────────────────────────────────
BG = "#FFFFFF"          # 슬라이드 배경과 같은 순백
NAVY = "#111111"        # 1차 잉크 — 제목 · 값 라벨
BODY = "#444444"        # 2차 잉크 — 축 라벨 · 보조
MUTE = "#888888"        # 흐린 텍스트 · 비강조 마크
LINE = "#DDDDDD"        # 격자 · 테두리
RED = "#111111"         # 기준선 — 색 대신 파선으로 가른다 (변수명은 호출부 호환)
GREEN_LIGHT = "#F2F2F2"  # 연한 면 (변수명은 유지 — 호출부 호환)
BRAND = "#111111"        # 강조 — 색이 아니라 굵기로 준다

BLUE = "#111111"        # 계열 1 = 잉크 (변수명은 유지 — 호출부 호환)
AMBER = "#B4B4B4"       # 계열 2 = 회색 (변수명은 유지)
FILL = "#DEDEDE"        # 중립 막대
HILITE = "#111111"      # 강조 막대

# ── 슬라이드 기준 크기 (13.33 × 7.5 inch) ────────────────────────────
W_FULL, W_WIDE, W_HALF = 11.0, 9.2, 5.6

plt.rcParams["figure.facecolor"] = BG
plt.rcParams["axes.facecolor"] = BG
plt.rcParams["savefig.facecolor"] = BG


def clean(ax, grid="y"):
    """축 장식을 최소로 — 위·오른쪽 없애고 격자를 뒤로 보낸다."""
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(LINE)
    ax.tick_params(colors=BODY, length=0)
    if grid:
        ax.grid(axis=grid, color=LINE, lw=0.8)
        ax.set_axisbelow(True)


# ── 슬라이드 위 그림 자리(inch) ──────────────────────────────────────
# 발표 덱 생성기가 내보낸 규격. 있으면 그 크기 그대로 저장한다 → PPT 에서 안 늘어난다.
_SLOT_FILE = os.path.join(_ROOT, "자료", "발표그림", "슬롯규격.json")
SLOTS = {}
if os.path.isfile(_SLOT_FILE):
    import json as _json
    try:
        with open(_SLOT_FILE, encoding="utf-8") as _f:
            SLOTS = _json.load(_f)
    except Exception:
        SLOTS = {}


def fit_slot(fig, key):
    """그림을 슬라이드 자리 크기에 정확히 맞춘다. 맞췄으면 True.

    `bbox_inches="tight"` 는 저장 시 크기를 바꿔 버리므로 쓰지 않고,
    대신 constrained 레이아웃으로 축 위치만 조정한다(figsize 는 그대로).

    ⚠ 전체 제목(`suptitle`)은 **지운다** (2026-08-12).
      슬롯 높이가 고정이라 제목이 들어갈 자리가 없으면 위로 밀려 잘렸다
      (실측: `03_스컴_물마스크탈락` · `02_반사율_보정전후` · `07_정사영상_산출실적`).
      그림이 무엇인지는 **슬라이드 제목**이 말하므로 중복이기도 하다
      (PRINCIPLES §7-6-b — 그림 안에는 데이터와 데이터 이름만).
      서브플롯 제목(`NIR` · `NDWI` 등)은 데이터 이름이라 남긴다.
    """
    slot = SLOTS.get(key)
    if not slot:
        return False
    if getattr(fig, "_suptitle", None) is not None:
        fig.suptitle("")
        fig._suptitle.set_visible(False)
    fig.set_size_inches(slot["w"], slot["h"])
    try:
        fig.set_layout_engine("constrained")
    except Exception:
        fig.tight_layout()
    return True


def save_fig(fig, path, key=None):
    """공통 저장 — 슬롯이 있으면 그 크기로, 없으면 여백을 잘라서."""
    if key and fit_slot(fig, key):
        fig.savefig(path, dpi=200, facecolor=BG)
    else:
        fig.savefig(path, dpi=200, bbox_inches="tight", facecolor=BG)
    plt.close(fig)


def make_save(out_dir, index, group=""):
    """`save(fig, 파일명, 캡션, 근거)` 를 만들어 준다. index 에 (이름·캡션·근거) 를 쌓는다.

    group = 슬롯 규격의 키 앞부분 (`0810` · `0814` · `기획`).
    """
    os.makedirs(out_dir, exist_ok=True)

    def save(fig, name, caption, source):
        p = os.path.join(out_dir, name)
        key = f"{group}/{name}" if group else name
        hit = key in SLOTS
        save_fig(fig, p, key)
        index.append((name, caption, source))
        print(f"  저장 {name}{'  (자리 맞춤)' if hit else ''}")
    return save


def write_index(out_dir, index, title):
    with open(os.path.join(out_dir, "INDEX.md"), "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n")
        f.write(f"> 양식 = `src/analysis/_deckstyle.py` · 템플릿 색·폰트 적용 (폰트 {FONT})\n\n")
        f.write("| 파일 | 캡션 | 근거 |\n|---|---|---|\n")
        for n, c, s in index:
            f.write(f"| `{n}` | {c} | `{s}` |\n")
    print(f"\n{len(index)}장 · INDEX.md 기록 · 폰트 {FONT}")


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
