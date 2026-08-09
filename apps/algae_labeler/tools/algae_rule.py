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
