# -*- coding: utf-8 -*-
"""손실 (docs/DESIGN.md §5) — 단일 이진 세그멘테이션.

    loss = BCE(logit, y) + Dice(logit, y)      # mask(=valid & label!=255) 안에서만

- 태스크는 녹조 유/무 이진. 값(농도) 회귀는 없다 — 값은 추론 때 NDCI로 복원한다(§6).
- ignore(255)와 무효 픽셀은 mask=0 → 손실에서 완전 제외.
- 클래스 불균형(물≫녹조)에 강건하도록 BCE + Dice.
"""
from typing import Optional, Tuple

import torch
import torch.nn.functional as F


def _mask_f(mask: torch.Tensor) -> torch.Tensor:
    return mask.float() if mask.dtype == torch.bool else mask


def masked_bce(logit: torch.Tensor, target: torch.Tensor, mask: torch.Tensor,
               pos_weight: Optional[float] = None) -> torch.Tensor:
    """mask 픽셀에서만 계산하는 BCE."""
    m = _mask_f(mask)
    pw = None if pos_weight is None else torch.as_tensor(
        pos_weight, dtype=logit.dtype, device=logit.device)
    bce = F.binary_cross_entropy_with_logits(logit, target, reduction="none", pos_weight=pw)
    return (bce * m).sum() / m.sum().clamp_min(1.0)


def masked_dice(logit: torch.Tensor, target: torch.Tensor, mask: torch.Tensor,
                eps: float = 1.0) -> torch.Tensor:
    """mask 픽셀에서만 계산하는 Dice (샘플별로 구해 평균)."""
    m = _mask_f(mask)
    p = torch.sigmoid(logit) * m
    t = target * m
    dims = (1, 2, 3)
    inter = (p * t).sum(dims)
    union = p.sum(dims) + t.sum(dims)
    return (1.0 - (2 * inter + eps) / (union + eps)).mean()


def bce_dice(logit: torch.Tensor, target: torch.Tensor, mask: torch.Tensor,
             pos_weight: Optional[float] = None) -> torch.Tensor:
    return masked_bce(logit, target, mask, pos_weight) + masked_dice(logit, target, mask)


def total_loss(logit: torch.Tensor, batch: dict,
               pos_weight: Optional[float] = None) -> Tuple[torch.Tensor, dict]:
    """전체 손실 + 항목별 크기 (로깅용).

    logit: (B,1,H,W)  녹조 로짓
    batch["y"]:   (B,1,H,W) float  녹조=1 / 없음=0
    batch["mask"]:(B,1,H,W) bool   valid & label!=255 (여기서만 손실)
    """
    y, mask = batch["y"], batch["mask"]
    l_bce = masked_bce(logit, y, mask, pos_weight)
    l_dice = masked_dice(logit, y, mask)
    loss = l_bce + l_dice
    parts = {"loss": loss.detach().item(), "l_bce": l_bce.detach().item(),
             "l_dice": l_dice.detach().item()}
    return loss, parts
