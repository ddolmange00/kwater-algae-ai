# -*- coding: utf-8 -*-
"""경로 — v6 는 굽기 폴더에 판정 파일 하나를 더 넣고, 그것을 주 판정으로 읽는다.

    v5/out/<날짜>/  score.tif    규칙식 (NDWI+NDCI)      ← v5 가 구운 것
                    ai_prob.tif  모델 확률                ┐ v6/infer.py 가 굽는다
                    ai.tif       모델 게이트 × NDCI       ┘
                          │
                          └── v6/build.py  → v6/data/index/<날짜>.json + 경보
                              v6/serve.py  → 화면 (v4 코드 그대로)

**서비스 코드는 v4 한 벌이다.** v6 가 바꾸는 것은 무엇을 믿을지 하나뿐이라
(`ALGAE_PRIMARY=ai`) 화면·경보·지시 코드를 복사하지 않았다. 복사했으면 눈금이나
경보 규칙을 고칠 때 두 벌이 갈라진다.

★ 이 파일을 **v4 보다 먼저** 임포트해야 한다. v4 는 환경변수를 임포트 시점에 한 번
  읽으므로(`v4/paths.py` · `v4/methods.py`), 나중에 바꾸면 안 먹는다.
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from v5.paths import OUT_DIR as SRC_OUT, SFM_DIR, use_stdout_utf8  # noqa: E402,F401

# ── 판정 모델 ────────────────────────────────────────────────────────
# 1차 학습모델 두 종 중 unet2 를 기본으로 둔다 (재검수 12일로 학습 · runs/*/best.json).
#   unet2     IoU 0.879 · dice 0.936 · τ 0.30      ← 기본
#   attunet2  IoU 0.855 · dice 0.922 · τ 0.10
# τ 는 체크포인트에 박혀 있다 (학습 때 검증셋에서 고른 값). --tau 로 덮어쓸 수 있다.
CKPT = os.environ.get("ALGAE_CKPT", os.path.join(ROOT, "runs", "unet2", "best.pt"))

# 프레임별 확률을 담아 두는 곳. 합성이 프레임을 **두 번** 읽으므로(1차 + clip 2차)
# 없으면 모델도 두 번 돈다. 지워도 되고, 지우면 다시 만든다.
CACHE = os.path.join(HERE, "cache")

DATA = os.path.join(HERE, "data")          # v4 코드가 쓸 산출·상태 (v4/data 와 별개)
PORT = int(os.environ.get("ALGAE_OPS_PORT", "8013"))   # v4(8012)와 같이 띄울 수 있게


def use_v4(primary="ai"):
    """v4 서비스 코드를 v6 설정으로 쓰겠다고 알린다. **v4 임포트 전에** 부른다."""
    os.environ.setdefault("ALGAE_PRIMARY", primary)
    os.environ.setdefault("ALGAE_OPS_DATA", DATA)
    os.environ.setdefault("ALGAE_OPS_PORT", str(PORT))


def out_dir(date, root=None):
    return os.path.join(root or SRC_OUT, date)


def prob_tif(date, root=None):
    return os.path.join(out_dir(date, root), "ai_prob.tif")


def ai_tif(date, root=None):
    return os.path.join(out_dir(date, root), "ai.tif")


def score_tif(date, root=None):
    return os.path.join(out_dir(date, root), "score.tif")


def meta_json(date, root=None):
    return os.path.join(out_dir(date, root), "meta.json")


def ai_meta_json(date, root=None):
    """v6 굽기 기록. 굽기 폴더의 meta.json 은 **건드리지 않는다** — v5 의 기록이다."""
    return os.path.join(out_dir(date, root), "ai_meta.json")


def cache_dir(date, tag):
    return os.path.join(CACHE, date, tag)
