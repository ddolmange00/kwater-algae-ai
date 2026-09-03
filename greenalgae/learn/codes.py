# -*- coding: utf-8 -*-
"""라벨 코드의 **유일한 진실** — 맨숫자를 코드에 박지 않는다.

2026-08-27 육지를 독립 클래스로 올리면서 만들었다. 그 전에는 `webapp.py` ·
`relabel.py` · `ai_prefill.py` 가 각자 `label[edit == 1] = 0` 처럼 숫자를 직접
적었고, 파일마다 같은 숫자가 다른 뜻이라 헷갈렸다.

    edit 2 = 녹조 있음        ← 사람이 칠하는 값
    label 2 = 육지            ← 학습이 읽는 값

두 값이 어긋나는 것은 **구조상 어쩔 수 없다** — edit 에는 "안 칠함"(자동)이라는
상태가 하나 더 있어 label 보다 한 칸씩 밀린다. 그래서 숫자를 직접 쓰지 말고
여기 이름을 가져다 쓴다.

## 왜 육지가 2, 그림자가 3인가

softmax + CrossEntropy 는 클래스가 `0 … C-1` 로 **연속**이어야 한다. 3-클래스면
0·1·2 뿐이라 육지에 3이나 4를 주면 학습 직전에 2로 다시 매핑해야 한다.
게다가 `label.npy` 의 2 는 그동안 한 화소도 안 쓰였다 (2026-08-27 실측:
4,775장이 0 · 1 · 255 만 사용) — 옛 라벨을 새 코드로 읽어도 오해가 없다.
그림자도 같은 이유로 그다음 빈 자리인 3 을 쓴다.

## 왜 그림자가 물이 아니라 별도 클래스인가

그림자는 **물이면서 어둡다**. 「물(0)」로 칠하면 모델은 「어두운 물은 녹조가 아니다」를
배우는데, 짙은 스컴도 어둡다 — 정작 잡아야 할 것을 놓치는 쪽으로 학습이 기운다.
따로 두면 모델이 「어둡지만 녹조 아님」을 그림자라는 이름으로 배울 수 있고,
평가에서도 그림자 오탐을 물 오탐과 갈라서 셀 수 있다.

운영에서 그림자를 물로 볼지 제외로 볼지는 **학습 뒤에 정하면 된다** — 라벨에 남겨 두면
나중에 합칠 수 있지만, 물로 뭉개서 저장하면 되돌릴 수 없다.

## 스키마

    v1-2class   0 물·육지(=녹조 없음) · 1 녹조 · 255 제외          ← 2026-08-27 이전
    v2-3class   0 물 · 1 녹조 · 2 육지 · 255 제외                  ← 2026-08-27
    v3-4class   0 물 · 1 녹조 · 2 육지 · 3 그림자 · 255 제외        ← 지금

재라벨링 중에는 섞인다. **안 칠한 캡처는 값만 봐서 구분이 안 되므로**(2 도 3 도 없다)
촬영일 `_meta.json` 의 `label_schema` 로 가른다.
"""
from __future__ import annotations

import json
import os

import numpy as np

# ── 사람이 칠하는 값 (edit.npy) ────────────────────────────────────
EDIT_AUTO = 0        # 안 칠함 — NDCI 임계가 정한다 (배열 기본값이라 0 이어야 한다)
EDIT_WATER = 1       # 물 (녹조 없음) — 정반사 · 그림자 오탐
EDIT_ALGAE = 2       # 녹조 — 자동 판정이 놓친 것
EDIT_IGNORE = 3      # 학습 제외 — 물·육지 경계
EDIT_LAND = 4        # 육지  ← 2026-08-27 신설
EDIT_SHADOW = 5      # 그림자 — 산·구름 그늘이 진 수면 ← 2026-08-28 신설

# ── 학습이 읽는 값 (label.npy) ─────────────────────────────────────
LABEL_WATER = 0
LABEL_ALGAE = 1
LABEL_LAND = 2       # ← 2026-08-27 신설
LABEL_SHADOW = 3     # ← 2026-08-28 신설
IGNORE = 255

# 칠한 것 → 라벨. 자동(EDIT_AUTO)은 임계값이 정하므로 여기 없다.
EDIT2LABEL = {
    EDIT_WATER: LABEL_WATER,
    EDIT_ALGAE: LABEL_ALGAE,
    EDIT_LAND: LABEL_LAND,
    EDIT_SHADOW: LABEL_SHADOW,
    EDIT_IGNORE: IGNORE,
}

# 학습 대상 — softmax 가 읽으므로 0 … C-1 로 **연속**이어야 한다
CLASSES = (LABEL_WATER, LABEL_ALGAE, LABEL_LAND, LABEL_SHADOW)
N_CLASS = len(CLASSES)
SCHEMA = "v3-4class"
SCHEMA_V2 = "v2-3class"
SCHEMA_OLD = "v1-2class"


def apply_edit(label, edit):
    """자동 라벨 위에 사람이 칠한 것을 덮는다. 순서가 곧 우선순위다.

    제외를 마지막에 덮는다 — 경계는 다른 무엇보다 세다.
    """
    for e in (EDIT_WATER, EDIT_ALGAE, EDIT_LAND, EDIT_SHADOW, EDIT_IGNORE):
        label[edit == e] = EDIT2LABEL[e]
    return label


def check(label, edit=None, valid=None):
    """저장 직전 검증. 조용히 깨진 라벨이 학습까지 흘러가는 것을 막는다.

    `valid` 를 주면 **무효 화소는 검사에서 뺀다.** 무효 화소는 칠했든 안 칠했든
    저장 직전에 제외(255)로 덮이므로, 붓 자리와 라벨이 어긋나는 것이 정상이다.

    2026-08-27 실측 — 이걸 안 빼서 터졌다. 화면 가장자리(정합 crop 40px)는 무효인데
    육지는 하필 그 가장자리에 있어서, 육지를 칠하면 거의 반드시 걸렸다. 옛 라벨은
    check 가 생기기 전에 저장된 것이라 물·녹조 붓도 무효 자리에 남아 있어,
    **다시 열어 저장만 해도** 터졌다. 전부 지우고 새로 칠하면 되던 이유가 이것이다.
    """
    vals = set(np.unique(label).tolist())
    bad = vals - set(CLASSES) - {IGNORE}
    if bad:
        raise ValueError("label 에 모르는 값: %s" % sorted(bad))
    if edit is not None:
        for e in (EDIT_WATER, EDIT_ALGAE, EDIT_LAND, EDIT_SHADOW):
            m = edit == e
            if valid is not None:
                m = m & valid
            if m.any() and (label[m] != EDIT2LABEL[e]).any():
                raise ValueError("붓 %d 자리가 라벨 %d 로 안 갔다" % (e, EDIT2LABEL[e]))
    return label


def meta_path(date_dir):
    return os.path.join(date_dir, "_meta.json")


def stamp_schema(date_dir, schema=SCHEMA):
    """촬영일 `_meta.json` 에 스키마를 남긴다 — 값만으로는 v1/v2 를 못 가른다."""
    p = meta_path(date_dir)
    try:
        m = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        if m.get("label_schema") == schema:
            return schema
        m["label_schema"] = schema
        json.dump(m, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except OSError:
        pass
    return schema


def schema_of(date_dir):
    """그 촬영일 라벨이 어느 스키마인가. 표시가 없으면 옛 2-클래스."""
    try:
        m = json.load(open(meta_path(date_dir), encoding="utf-8"))
        return m.get("label_schema") or SCHEMA_OLD
    except Exception:
        return SCHEMA_OLD
