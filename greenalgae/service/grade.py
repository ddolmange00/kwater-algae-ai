# -*- coding: utf-8 -*-
"""고정 등급 눈금 — 여기서만 정한다. 화면·경보·티켓이 전부 이 파일을 본다.

## 왜 고정인가

진단 뷰어는 색범위를 **그날 물화소 2~98% 분위수**로 잡는다(`greenalgae/viewer/render.py:_norm`).
한 장을 잘 보이게 하는 데는 옳지만, 모니터링은 "어제보다 나빠졌나"가 본질이라
매일 다시 정규화하면 **어느 날이든 비슷해 보인다.** 그래서 서비스 쪽은 눈금을 못 박는다.

## 화면은 연속, 대응은 기준선

    화면    고정 구간(`range`)을 파랑→빨강 램프로 **연속** 칠한다. 계단이 없다.
    대응    그 위에 기준선 둘만 긋는다 — 대응 대상(0.16) · 심각(0.22)

등급으로 잘라 칠하면 경계 한 칸 차이가 색을 통째로 바꿔서, 실제로는 이어진 분포가
계단으로 보인다. 반대로 기준선이 아예 없으면 "어디부터 배를 띄우나"를 못 정한다.
그래서 **그림은 연속, 셈은 기준선**으로 나눴다. `breaks` 는 화면 색이 아니라
면적 집계·핫스팟 추출·경보 판정이 쓰는 값이다.

## 기준선의 뿌리는 −0.03 이다

읽는 굽기가 **v1 반사율**로 바뀌면서 눈금이 통째로 옮겨졌다.

    map-tool 굽기   20230831 물 NDCI 중앙  +0.1228
    지금 굽기   같은 날 같은 자리       −0.0295      ← v1 임계값 −0.03 이 제자리

`−0.03` 은 v1 라벨링과 1차 학습모델이 **녹조 유/무**를 가르는 임계값이다(docs/REFLECT.md).
그래서 첫 기준선을 거기에 맞췄다 — 화면의 "옅음" 이 곧 "모델이 녹조라고 보는 곳"이다.
나머지 셋은 세 촬영일 분포에서 대응 판단이 갈리도록 잡았다.

    기준선           −0.03      +0.03      +0.10(대응)   +0.20(심각)
    2022.08.31 (80 ha)   59%        23%         10%          4%
    2023.08.31 (133 ha)  50%        16%          5%          1%
    2023.09.04 (124 ha)  58%        51%         40%         20%

## 판정마다 눈금이 따로 있다 — 램프와 기준선 이름은 같다

    ndci   무차원 지수      지금 굽기 세 촬영일 분포 (구간 −0.15~+0.35)
    ai     무차원 지수      **ndci 와 같은 자** — 값이 NDCI 이고 모델은 게이트만 한다
    chla   µg/L            **이 굽기에서는 못 쓴다** (아래)

⚠ **Chl-a 운영식은 v1 반사율에서 붕괴한다.** 세 촬영일 모두 물 화소 p99 = 0.00 µg/L 다.
  참조 구현이 실측으로 남긴 그대로다 — *"보정 이전 반사율을 넣으면 0 µg/L 로 붕괴한다.
  배율 문제가 아니다 — 밴드 간 비율이 맞아야 산다"*. v1 은 상대반사율이라 그 조건을
  못 맞춘다. 눈금은 남겨 두되(`--frames maptool` 로 되돌리면 다시 산다) 색인이 **자동으로 뺀다**
  (`index/build.py:_usable`).

두 번째가 핵심이다. 참조 구현이 정한 비교 규칙이 그것이다 —
*"단위가 다르니(NDCI 무차원 vs µg/L) **면적을 맞춘 뒤 위치를 봅니다.**"*
(`map/README.md:134`). 면적을 안 맞추면 "어느 식이 더 넓게 잡나"만 보이고
정작 궁금한 **"같은 넓이를 어디에 그리나"** 가 안 보인다.

20230831 기준 상위 누적비율을 맞춘 Chl-a 기준선 (map-tool 굽기 기준 · 참고용으로만 남긴다):

    기준선      옅음      보통      짙음(대응)  심각
    Chl-a      10       48        139        187   µg/L

## 절대 농도는 못 믿는다

v1 반사율은 **상대반사율**이다(docs/REFLECT.md 한계). 밴드 내 비율(NDCI·NDWI)에는
문제가 없지만 절대값은 물리량이 아니다. 실측 채수값과 회귀 보정을 붙이기 전까지
이 지수는 **순서만 쓸 수 있다** — mg/m³ · cells/mL 로 환산하면 안 된다.

## 눈금을 바꾸면

과거 색인도 다시 구워야 한다 (`python greenalgae/index.py --all`). 촬영일이 쌓이면
한 날의 분포로 잡은 이 경계는 다시 봐야 한다.

## 이 등급이 아닌 것

- **농도가 아니다** (위).
- **조류경보제 단계가 아니다.** 조류경보(관심·경계·조류대발생)는 채수 지점의
  남조류 세포수 2회 연속 기준이다. 드론이 주는 것은 그 지점이 아니라 **면적과 분포**다.
  화면에서 두 축을 절대 섞지 않는다.
"""
from __future__ import annotations

import numpy as np

NAMES = ("없음", "옅음", "보통", "짙음", "심각")

RAMP = ((0.00, (37, 99, 235)), (0.30, (13, 148, 136)), (0.55, (163, 230, 53)),
        (0.80, (245, 158, 11)), (1.00, (190, 18, 60)))
"""파랑 → 빨강. `viewer/render.RAMPS["chla"]` 의 정지점을 그대로 쓴다 — 두 화면이 같은 색이다.

⚠ docs/MAPPING.md 의 색 규칙은 *"연속 자료는 단일 색상 램프. 무지개(turbo/jet)는 밝기가
  단조롭지 않아 크기 비교가 깨지므로 쓰지 않는다"* 이다. 이 램프는 그 규칙의 예외로
  **의도해서** 고른 것이다. 다만 파랑→청록→연두→주황→빨강으로 가는 동안 밝기가
  꾸준히 오르도록 정지점을 잡아 두어(참조 구현이 농도·개수용으로 쓰던 것), 무지개만큼
  크기 비교가 깨지지는 않는다.
"""

ALPHA_LO, ALPHA_HI = 0.25, 0.95
"""낮은 값일수록 옅게 — `viewer/render._fade` 와 같은 태도. 밑에 깔린 원본이 비쳐야
값이 낮은 물에서 무엇이 찍혔는지 같이 볼 수 있다."""

SCALES = {
    # range = 색을 칠하는 **고정 구간**. 이 밖은 양 끝 색으로 잘린다.
    "ndci": {"breaks": (-0.03, 0.03, 0.10, 0.20), "range": (-0.15, 0.35), "fmt": 2,
             "basis": "v1 임계값 −0.03 + 현재 산출 3개 촬영일 분포 (p1 −0.14 · p99 +0.39)"},
    "chla": {"breaks": (10.0, 48.0, 139.0, 187.0), "range": (0.0, 200.0), "fmt": 0,
             "basis": "map-tool 보정 반사율 기준 · v1 반사율에서는 산출 불가(색인 제외)"},
    # AI 는 **값이 NDCI 라 눈금이 규칙식과 같다** — 모델은 게이트만 한다(docs/DESIGN.md §6).
    # 같은 자를 써야 "같은 넓이를 어디에 그리나" 를 볼 수 있다. 자가 다르면 면적 차이가
    # 눈금 차이인지 판정 차이인지 못 가린다.
    "ai": {"breaks": (-0.03, 0.03, 0.10, 0.20), "range": (-0.15, 0.35), "fmt": 2,
           "basis": "규칙식과 동일한 NDCI 눈금 · 녹조 위치 판정만 v1 1차 U-Net(τ=0.30)"},
}

SCALES["ai_raw"] = SCALES["ai"]          # 후처리 전 원판 — 같은 자여야 차이가 판정 차이다

ACT = 3          # 대응 대상 등급 (짙음 이상) — 핫스팟·티켓은 여기부터
SEVERE = 4       # 심각

SHORE_M = 10.0
"""대응 지시용 판정에서 깎아 내는 물가 폭.

진단 뷰어의 기본은 **0(안 깎음)** 이다 — 침식은 진짜 연안 녹조도 함께 깎기 때문이다.
서비스는 반대로 잡았다. 여기서 나온 좌표로 **사람이 배를 타고 나간다.** 물가 혼합화소
오탐(docs/MAPPING.md 실측 편중 3.3~4.3배)으로 헛출동시키는 비용이 연안 녹조를 조금 놓치는
비용보다 크다. 대신 **화면 레이어는 안 깎은 값**을 그리고, 편중 배수를 같이 띄운다.
"""


def breaks(method):
    return SCALES[method]["breaks"]


def value_range(method):
    return SCALES[method]["range"]


def norm(v, method):
    """값 → 0~1 (고정 구간 기준). 촬영일이 달라도 같은 값이면 같은 색이다."""
    lo, hi = value_range(method)
    return np.clip((np.asarray(v, np.float32) - lo) / max(hi - lo, 1e-9), 0.0, 1.0)


def ramp_rgb(t):
    """0~1 → RGB(0~1). 구간 선형 보간 (`viewer/render.ramp_rgb` 와 같은 계산)."""
    xs = np.array([x for x, _ in RAMP], np.float32)
    cs = np.array([c for _, c in RAMP], np.float32) / 255.0
    t = np.clip(t, 0, 1)
    return np.dstack([np.interp(t, xs, cs[:, i]) for i in range(3)])


def hex_at(t):
    c = (ramp_rgb(np.array([[float(t)]]))[0, 0] * 255).round().astype(int)
    return "#%02x%02x%02x" % tuple(c)


def classify(v, method):
    """값 → 등급 0~4."""
    return np.digitize(np.asarray(v, np.float32), breaks(method)).astype(np.uint8)


def name(i):
    return NAMES[int(np.clip(i, 0, 4))]


def _fmt(v, nd):
    return round(float(v), nd) if nd else int(round(float(v)))


def spec(method):
    """화면에 내려보내는 눈금 정의 — 앱은 색·구간·기준선을 자기가 정하지 않는다."""
    br, nd = breaks(method), SCALES[method]["fmt"]
    lo, hi = value_range(method)
    return {
        "method": method,
        "range": [_fmt(lo, nd), _fmt(hi, nd)],
        "ramp": [[x, "#%02x%02x%02x" % c] for x, c in RAMP],
        "alpha": [ALPHA_LO, ALPHA_HI],
        "ticks": [{"v": _fmt(b, nd), "t": round(float(norm(b, method)), 4),
                   "name": NAMES[i + 1], "act": (i + 1) >= ACT}
                  for i, b in enumerate(br)],
        "breaks": [_fmt(b, nd) for b in br],
        "basis": SCALES[method]["basis"],
        "act": ACT, "severe": SEVERE,
        "act_at": _fmt(br[ACT - 1], nd), "severe_at": _fmt(br[SEVERE - 1], nd),
        "shore_m": SHORE_M, "fixed": True,
    }
