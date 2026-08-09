# -*- coding: utf-8 -*-
"""녹조 자동 판정 규칙 — 라벨링 웹앱과 일괄 재라벨링 스크립트가 같이 쓰는 SSOT.

화소별 NDCI 에 그냥 임계를 걸면 깨끗한 물 위에 초록 점이 흩뿌려진다
(RedEdge·Red 센서잡음). 녹조 덩어리는 수 m = 수십 px 규모라 7px 박스평균으로
잡음만 지우고 띠 모양은 남긴다. 그 뒤 작은 조각·구멍을 정리해 덩어리로 만든다.

    ndci_s = box_blur(ndci)              # 잡음 제거
    mask   = clean(ndci_s > 임계, 판정영역)

이 모듈을 쓰는 곳 (하나를 고치면 셋을 같이 고쳐야 한다):
    - tools/webapp.py        save_capture (저장되는 label)
    - tools/web/gl.js        셰이더 ndci7()  (화면 미리보기 — 같은 7px 박스평균)
    - 녹조라벨링_작업/relabel/relabel.py     (일괄 재라벨링)

cv2 가 없으면 박스평균만 적용하고 조각 정리는 건너뛴다(웹앱은 numpy 만 요구).
실측(20230831): 조각 정리를 건너뛰어도 마스크 IoU 0.73~0.99 로 거의 같다.
"""
import numpy as np

try:
    import cv2
except ImportError:                      # 웹앱은 numpy 만 필수 — 없으면 정리 단계 생략
    cv2 = None

NDCI_BOX   = 7      # NDCI 평활 창(px). web/gl.js 의 R 과 같은 값이어야 한다(R=3 → 7px)
ALGAE_OPEN = 2      # 형태학적 열기 반경 — 남은 1~2px 점 제거
ALGAE_MIN  = 400    # 이보다 작은 녹조 조각은 잡음으로 버림(px)
ALGAE_HOLE = 400    # 녹조 덩어리 안 이보다 작은 구멍은 메움(px)


def box_blur(a, k=NDCI_BOX):
    """k×k 박스평균. cv2 가 있으면 cv2.blur, 없으면 적분영상으로 같은 값을 낸다."""
    if k <= 1:
        return a
    if cv2 is not None:
        return cv2.blur(a, (k, k))
    r = k // 2
    p = np.pad(a.astype(np.float64), r + 1, mode="reflect")
    s = p.cumsum(0).cumsum(1)
    H, W = a.shape
    out = (s[k:k + H, k:k + W] - s[0:H, k:k + W] - s[k:k + H, 0:W] + s[0:H, 0:W]) / (k * k)
    return out.astype(a.dtype)


def _drop_small(mask, min_area):
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    keep = st[:, cv2.CC_STAT_AREA] >= min_area
    keep[0] = False                                   # 0번은 배경
    return keep[lab]


def clean(mask, region):
    """임계로 얻은 녹조 마스크를 덩어리 단위로 정리한다.

    region = 자동 판정 대상 영역(물마스크 또는 '육지로 칠하지 않은 유효화소').
    구멍 메우기가 이 영역 밖으로 새지 않게 막는 역할을 한다.
    """
    if cv2 is None:
        return mask & region
    a = mask & region
    if ALGAE_OPEN > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * ALGAE_OPEN + 1,) * 2)
        a = cv2.morphologyEx(a.astype(np.uint8), cv2.MORPH_OPEN, k).astype(bool)
    a = _drop_small(a, ALGAE_MIN)                     # 잔알갱이 버림
    small_holes = (~a) & ~_drop_small(~a, ALGAE_HOLE)  # 덩어리 속 작은 구멍
    return a | (small_holes & region)


def algae_mask(ndci, region, thresh):
    """NDCI(원본) + 판정영역 + 임계 → 정리된 녹조 마스크."""
    return clean(box_blur(np.clip(ndci, -1.0, 1.0)) > thresh, region)


IGNORE = 255

# ── 자동 초안 (사람 손을 최소화한다) ──────────────────────────────────────
# NDWI 는 물과 육지를 아주 뚜렷하게 가른다 (실측 24일: 육지 -0.5~-0.7, 물 +0.4~+0.7,
# |NDWI|<0.1 인 애매대는 화면의 2.1% 뿐). 그래서 육지 칠하기는 자동화할 수 있다.
#   - 확실한 육지  → edit=1 (녹조 없음)
#   - 확실한 물    → 판정 영역 (NDCI 가 녹조를 정한다)
#   - 그 사이      → edit=3 (학습 제외) — 애매한 경계는 아예 학습에서 뺀다
#
# 파라미터는 실측으로 정했다. 지표 = "녹조로 판정된 화소의 NDWI 중앙" 과
# "물 전체의 NDWI 중앙" 의 격차 — 작을수록 물 한가운데를 잡는다는 뜻이다.
#
#   물임계  육지임계  완충 |  제외X%   녹조%   격차
#   +0.10   -0.10     0  |   1.9%   1.58%   0.147   ← 녹조가 물가에 몰린다 (초판, 틀렸음)
#   +0.25   -0.30     0  |   7.3%   1.46%   0.089
#   +0.25   -0.30     4  |  20.8%   1.18%   0.055   ← 채택
#   +0.30   -0.35     6  |  39.5%   0.95%   0.047   ← 과하다
#
# 초판(±0.10, 완충 없음)은 얕은 물·젖은 땅·수변 식생까지 물로 잡았고, 그곳 NDCI 가
# 높아 **물가를 따라 녹조 띠가 생겼다**(시각 검증에서 발견). 수치만 봤으면 놓쳤다.
# 완충대가 늘면 학습 화소는 줄지만 그건 '제외'라 오염이 아니다 — 경계 오판이 훨씬 해롭다.
WATER_HI = +0.25      # 이 위는 확실한 물 (물 NDWI 중앙이 +0.37~+0.47)
LAND_LO = -0.30      # 이 아래는 확실한 육지 (스컴은 -0.2~0 이라 육지로 안 가게)
BUFFER = 6           # 물이 경계에서 물러나는 폭. 물가 얕은 곳을 판정에서 뺀다
LAND_BUFFER = 2      # 육지는 조금만 물러난다 (육지 판정은 안전한 쪽이라 넓게 둬도 된다)
HOLE_MAX = 200000     # 물에 둘러싸인 이 크기 이하 구멍은 물로 편입 (스컴 보호)
LAND_HOLE_MAX = 500000  # 육지 안의 구멍(숲 그늘·건물)은 크게 메워 통째로 육지로 만든다
LAND_MIN = 2000       # 이보다 작은 육지 조각은 확정하지 않고 애매로 둔다


def _fill_holes(mask, max_area):
    """mask 에 둘러싸인 max_area 이하 구멍을 메운다. cv2 없으면 원본 그대로."""
    if cv2 is None:
        return mask
    holes = ~mask
    n, lab, st, _ = cv2.connectedComponentsWithStats(holes.astype(np.uint8), 4)
    fill = np.zeros(n, bool)
    for i in range(1, n):
        # 화면 가장자리에 닿은 구멍은 '바깥'이므로 메우지 않는다
        x, y, w, h, area = st[i]
        touches_edge = (x == 0 or y == 0 or x + w >= mask.shape[1] or y + h >= mask.shape[0])
        fill[i] = (area <= max_area) and not touches_edge
    return mask | fill[lab]


def auto_edit(ndwi, valid):
    """NDWI + 유효화소 → 초기 edit (0 자동판정 / 1 녹조없음 / 3 학습제외).

    사람이 육지를 일일이 칠하지 않아도 되게 하는 초안이다.
    작업의 약 절반이 육지 칠하기였고(실측 49%), 그중 93% 가 물 밖이었다.

    스컴 보호
    ---------
    수면에 뜬 짙은 녹조(스컴)는 NIR 반사가 급증해 **NDWI 가 낮아진다** → 육지로 오분류된다.
    실측상 자동 녹조 판정 화소의 4.5~12.3% 가 물마스크 밖이었다.
    그래서 **물에 둘러싸인 구멍은 물로 편입**한다(`_fill_holes`) — 스컴 섬이 살아남는다.
    편입된 곳은 그대로 NDCI 판정을 받으므로, 진짜 스컴이면 녹조로 잡히고
    모래톱처럼 NDCI 가 낮으면 0 이 된다.
    """
    water = _fill_holes(ndwi > WATER_HI, HOLE_MAX)     # 물 안의 스컴 섬 살리기
    land = ndwi < LAND_LO

    if cv2 is not None:
        # 육지는 통째로 채운다. 숲 그늘·건물처럼 NDWI 가 애매한 화소가 육지 안에
        # 점점이 흩어져 있는데, 그걸 그대로 두면 제외(X)가 20~34% 까지 부푼다(실측).
        # 육지 덩어리 안의 구멍은 전부 메워 하나의 육지로 만든다.
        land = _fill_holes(land & ~water, LAND_HOLE_MAX)
        land = _drop_small(land, LAND_MIN) & ~water    # 자잘한 조각은 확정하지 않는다

        if BUFFER > 0:
            # 경계 완충 — 물·육지 양쪽에서 물러난다. 그 사이는 전부 '제외'가 된다.
            # 이게 없으면 물가 얕은 곳이 물로 잡혀 녹조 띠가 생긴다(실측).
            kw = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * BUFFER + 1,) * 2)
            water = cv2.erode(water.astype(np.uint8), kw).astype(bool)
            kl = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * LAND_BUFFER + 1,) * 2)
            land = cv2.erode(land.astype(np.uint8), kl).astype(bool)

    edit = np.zeros(ndwi.shape, np.uint8)
    edit[~water & ~land] = 3                      # 애매한 경계 → 학습 제외
    edit[land] = 1                                # 확실한 육지 → 녹조 없음
    edit[water] = 0                               # 확실한 물 → 자동 판정에 맡긴다
    edit[~valid] = 3                              # 무효 화소는 무조건 제외
    return edit


def compute_label(ndci, valid, edit, thresh, t_lo=None):
    """edit + 이중 임계 → 최종 label (uint8 {0,1,255}).  **라벨 생성의 SSOT.**

        상위 임계(thresh) 위   → 녹조 (1)
        아래 임계(t_lo) 위     → 학습 제외 (255)   경계가 불확실한 구간
        그 아래                → 녹조 아님 (0)
        사람이 칠한 것이 우선   → edit 1/2/3 = 0 / 1 / 255

    저장(webapp.save_capture)과 임계 캘리브레이션(preprocess.calibrate_threshold)이
    **둘 다 이 함수를 쓴다.** 따로 구현했다가 어긋난 적이 있다 —
    `edit==3` 이 판정영역에는 들어가는데 최종 라벨에선 255 로 덮이는 것을 캘리브레이션이
    몰라서, 목표 5% 로 맞춘 임계가 실제로는 1.6% 를 냈다(실측). 다시 갈라놓지 말 것.
    """
    region = (edit != 1) & valid            # 사람이 '녹조 없음' 칠한 곳은 자동판정에서 뺀다
    hi = algae_mask(ndci, region, thresh)

    label = np.zeros(valid.shape, np.uint8)
    if t_lo is not None and t_lo < thresh:
        label[algae_mask(ndci, region, t_lo)] = IGNORE      # 애매 구간
    label[hi] = 1                                           # 확실한 녹조가 우선

    label[edit == 1] = 0
    label[edit == 2] = 1
    label[edit == 3] = IGNORE
    label[~valid] = IGNORE
    return label
