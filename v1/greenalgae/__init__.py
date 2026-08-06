# -*- coding: utf-8 -*-
"""녹조 영상 모니터링 AI — 코어 패키지 (학습·추론).

> **이 패키지에 수식은 존재하지 않는다.**
> NDWI·NDCI는 모델 입력이 아니다. 채널에도, 손실에도 들어가지 않는다.
> 수식은 `v1/tools/` 에서 라벨 초안을 만들 때 한 번 쓰고 폐기한다.
> 여기서는 저장된 정답 `.npy` (label uint8 {0,1,255}) 만 읽는다.

태스크: 5밴드 → 녹조 이진(0/1) 세그멘테이션.  설계 기준: `docs/DESIGN.md`
"""
from .dataset import (
    IGNORE,
    GreenAlgaeSet,
    compute_stats,
    date_of,
    find_captures,
    sibling,
    split_by_date,
)
from .losses import bce_dice, masked_bce, masked_dice, total_loss
from .metrics import TAUS, Evaluator, format_report
from .model import AttentionUNet, UNet, get_model

__version__ = "0.3.0"

__all__ = [
    # dataset
    "GreenAlgaeSet", "find_captures", "sibling", "date_of", "split_by_date",
    "compute_stats", "IGNORE",
    # model
    "get_model", "UNet", "AttentionUNet",
    # losses
    "total_loss", "bce_dice", "masked_bce", "masked_dice",
    # metrics
    "Evaluator", "format_report", "TAUS",
]
