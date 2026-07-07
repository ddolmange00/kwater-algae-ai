# -*- coding: utf-8 -*-
"""손실 함수: 물 영역 지수 MSE + 물마스크 (BCE + Dice)."""
import torch
import torch.nn.functional as F


def masked_mse(pred: torch.Tensor, target: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    """물(mask=1) 영역에서만 계산하는 MSE."""
    diff = ((pred - target) ** 2) * mask
    return diff.sum() / mask.sum().clamp_min(1.0)


def dice_loss(logit: torch.Tensor, target: torch.Tensor, eps: float = 1.0) -> torch.Tensor:
    prob = torch.sigmoid(logit)
    inter = (prob * target).sum(dim=(2, 3))
    union = prob.sum(dim=(2, 3)) + target.sum(dim=(2, 3))
    return (1.0 - (2 * inter + eps) / (union + eps)).mean()


def water_loss(logit: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    """물마스크: BCE + Dice (클래스 불균형에 강건)."""
    return F.binary_cross_entropy_with_logits(logit, target) + dice_loss(logit, target)
