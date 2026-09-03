# -*- coding: utf-8 -*-
"""판정 방식 — 무엇으로 녹조라고 했는가. 화면에서 갈아 끼우는 축이다.

굽는 쪽(`greenalgae/compose/engine.py`)이 판정마다 파일 하나를 낸다. 밴드 배치가 같아서
읽는 쪽은 **파일 이름만 바꿔 끼우면** 된다.

    ndci   score.tif   NDWI 로 물을 가르고 NDCI 로 녹조를 잰다   ← 규칙식 (주 판정)
    chla   chla.tif    K-water 회남 13항 로그회귀 (참고)          · µg/L
    ai     ai.tif      v1 1차 학습모델 게이트 × NDCI               ← detect/infer.py 가 굽는다

**파일이 있어도 값이 죽어 있으면 색인이 뺀다** (`index/build.py:_usable`). Chl-a 운영식은
지금 굽기(v1 반사율)에서 물 화소 전부 0 µg/L 로 붕괴한다 — 붙어 있는데 값이 없는 레이어를
그대로 띄우면 "여기는 녹조가 없다"로 읽히기 때문에 사유를 남기고 뺀다.

## 규칙식은 두 식이 한 벌이다

    1단계  물 영역 분리   NDWI = (Green − NIR)/(Green + NIR) > 0
    2단계  녹조 지수     NDCI = (RedEdge − Red)/(RedEdge + Red)

**두 식을 같이 써야** 육지와 물이 갈린다. NDCI 만 쓰면 육지 식생의 RedEdge 가 높아
숲이 녹조로 잡힌다. 그래서 NDWI 로 물만 남긴 뒤 그 안에서만 NDCI 를 읽는다 —
`greenalgae/compose/maptool/frames.py:86`(물) 과 `:90`(지수) 이 그 두 줄이고, 합성이 둘을 같이 낸다.
화면·경보·면적이 전부 **물 화소 안에서만** 세어지는 이유가 이것이다.

세 방식 모두 1단계는 같은 NDWI 를 쓴다. 그래서 방식 간 차이는 "물의 범위"가 아니라
**"그 물 안에서 어디를 녹조로 보나"** 뿐이다.

## 남은 문제 — 물가

NDWI 경계는 화소 하나 단위라 **물가 한 줄은 물과 육지가 섞인다.** 섞인 화소는 육지
식생의 RedEdge 가 들어와 NDCI 가 치솟는다 (20230831 실측: 짙음이상 28.78 ha 중
**8.68 ha(30%)가 물가 10 m 띠 안**). 그래서 화면에 **물가 제외 스위치**를 두고,
대응 좌표는 항상 깎은 쪽에서 뽑는다.

## 경보는 주 방식 하나만 본다

두 방식이 갈라질 때 둘 다 경보를 울리면 상황실이 어느 쪽을 따를지 정할 수 없다.
그래서 경보·출동 지시는 `PRIMARY` 만 보고, 나머지는 **대조용**으로만 그린다.
AI 가 완성되면 `PRIMARY` 를 `"ai"` 로 바꾸는 것이 곧 전환이다 — 한 줄이다.

## AI 자리 — 채워졌다 (2026-08-13)

`ai.tif` 가 생기면 화면에 저절로 뜬다(파일이 있으면 뜨고 없으면 조용히 빠진다).
그 파일을 굽는 것이 **detect/infer.py** 다 (`greenalgae/detect/infer.py` — v1 1차 학습모델 · 눈금 `grade.SCALES["ai"]`).

굽기 폴더에 판정 파일 하나가 더 생기는 것뿐이라 **규칙식 화면은 그대로 돌아간다** — AI 가
대조 판정으로 하나 더 뜰 뿐이다. 경보까지 AI 로 넘기는 것이 `--primary ai` 이고,
그 차이는 `ALGAE_PRIMARY=ai` 한 줄이다.
"""
from __future__ import annotations

import os

PRIMARY = os.environ.get("ALGAE_PRIMARY", "ai")   # 2026-08-26 기본을 AI 로 — 화면의 판정이 AI 뿐이다
"""경보·출동 지시가 따르는 판정 하나. 기본은 규칙식이다.

`ALGAE_PRIMARY=ai` 로 두면 **v1 1차 학습모델**이 주 판정이 된다 — `--primary ai` 가 그 판이다
(`docs/DETECT.md`). 서비스 코드는 한 벌이고, 무엇을 믿을지만 갈아끼운다.
"""

METHODS = (
    {"id": "ndci", "file": "score.tif", "band": "ndci",
     "label": "규칙식 (NDWI+NDCI)", "short": "규칙식", "unit": "",
     "kind": "1단계 NDWI · 2단계 NDCI",
     "note": "① 물 추출: NDWI=(Green−NIR)/(Green+NIR) > 0 · "
             "② 녹조 지수: NDCI=(RedEdge−Red)/(RedEdge+Red) · "
             "밴드 비율 기반이므로 반사율 절대 눈금 오차에 강건 · "
             "취약 구역: 물가(물·육지 혼합 화소에서 값 상승)"},
    {"id": "chla", "file": "chla.tif", "band": "chla",
     "label": "Chl-a 운영식 (참고)", "short": "Chl-a", "unit": "µg/L",
     "kind": "K-water 기존 운영식",
     "note": "K-water 회남 지점 운영 알고리즘 (로그반사율 5 + 밴드비 8, 13항) · "
             "5밴드 전부 사용(NDCI 와 독립) · 밴드 간 비율 정합 필요 · "
             "v1 반사율에서는 물 화소 전부 0 µg/L 로 붕괴하여 색인 제외 · "
             "map-tool 보정 반사율에서만 유효 (python greenalgae/build.py <날짜> 로 별도 산출)"},
    {"id": "ai", "file": "ai.tif", "band": "ai",
     "label": "AI 모델 (v1 1차)", "short": "AI", "unit": "",
     "kind": "U-Net 게이트 × NDCI",
     "note": "v1 1차 학습모델(U-Net, 5밴드 → 녹조 유/무)이 녹조로 판정한 물 화소에만 "
             "NDCI 값 유지 · 값은 NDCI, 모델은 위치 판정"
             "(docs/DESIGN.md §6). 규칙식과 단위·눈금이 같으므로 차이는 "
             "'같은 물에서 어디를 녹조로 보나' 뿐이다. 모델이 v1 반사율로 학습돼 "
             "지금 굽기(v1 반사율)에서만 성립한다. 구우려면 greenalgae/detect/infer.py."},
    # 스컴 후처리 **전**의 AI 판정. apply.py 가 ai.tif 를 고치기 전에 ai_orig.tif 로 남긴다 —
    # 그래서 후처리를 돌린 촬영일에만 있고, 화면은 「AI」(이것) 와 「AI + 스컴 후처리」(ai) 를
    # 나란히 보여 준다. 눈금은 ai 와 같다 (grade.SCALES).
    {"id": "ai_raw", "file": "ai_orig.tif", "band": "ai",
     "label": "AI (스컴 후처리 전)", "short": "AI 원판", "unit": "",
     "kind": "스컴 후처리 전 AI 판정",
     "note": "스컴 후처리 전 판정 · 후처리를 돌린 촬영일에만 존재 (ai_orig.tif)"},
)

BY_ID = {m["id"]: m for m in METHODS}


def get(mid):
    return BY_ID.get(mid)


def ids():
    return [m["id"] for m in METHODS]
