# -*- coding: utf-8 -*-
"""녹조 영상 모니터링 AI — 코어 패키지 (학습·추론).

> **이 패키지에 수식은 존재하지 않는다.**
> NDWI·NDCI는 모델 입력이 아니다. 채널에도, 손실에도, 후처리에도 들어가지 않는다.
> 수식은 `tools/` 에서 라벨 초안을 만들 때 한 번 쓰고 폐기한다.
> 여기서는 저장된 정답 `.npy` 만 읽는다.

설계 기준: `docs/DESIGN.md`
"""
from .dataset import (
    EDIT_ERASED,
    EDIT_IGNORE,
    EDIT_NONE,
    EDIT_RESTORED,
    VARIANTS,
    GreenAlgaeSet,
    build_target,
    compute_stats,
    date_of,
    find_captures,
    sibling,
    split_by_date,
)
from .losses import bce_dice, masked_bce, masked_dice, masked_huber, total_loss
from .metrics import TAUS, Evaluator, format_report
from .model import AttentionUNet, HRNet, UNet, get_model

__version__ = "0.2.0"

__all__ = [
    # dataset
    "GreenAlgaeSet", "find_captures", "sibling", "date_of", "split_by_date",
    "build_target", "compute_stats", "VARIANTS",
    "EDIT_NONE", "EDIT_ERASED", "EDIT_RESTORED", "EDIT_IGNORE",
    # model
    "get_model", "UNet", "AttentionUNet", "HRNet",
    # losses
    "total_loss", "bce_dice", "masked_bce", "masked_dice", "masked_huber",
    # metrics
    "Evaluator", "format_report", "TAUS",
]
