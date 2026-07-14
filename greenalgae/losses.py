# -*- coding: utf-8 -*-
"""손실 (docs/DESIGN.md §7).

    loss = w_water * bce_dice(p, y_water, valid)                 ← 물 마스크
         + w_index * huber(c, y_index, valid & y_water)          ← 클로로필 지수

⚠️ 레거시는 `water_loss + 10.0 * masked_mse` 로 **지수 쪽에 10배**를 줬다. 거꾸로다.

  · "있다/없다"는 사람끼리 잘 맞고, "얼마나 짙다"는 안 맞는다 (docs/DESIGN.md §5).
    라벨 노이즈가 값에 몰려 있으므로 **마스크에 무게를 실어야** 한다.
  · MSE는 이상치에 끌려간다 → **Huber**를 쓴다.

  NDCI는 [−0.4, 0.6] 범위라 huber가 1e-3 수준, bce_dice는 0.1~1 수준이다.
  **두 손실의 실제 크기를 매 에폭 따로 로깅해서 균형을 확인할 것.** 시작은 1.0 / 1.0.
"""
from typing import Optional, Tuple

import torch
import torch.nn.functional as F


def _valid_f(valid: torch.Tensor) -> torch.Tensor:
    return valid.float() if valid.dtype == torch.bool else valid


def masked_bce(logit: torch.Tensor, target: torch.Tensor, valid: torch.Tensor,
               pos_weight: Optional[float] = None) -> torch.Tensor:
    """valid 픽셀에서만 계산하는 BCE."""
    m = _valid_f(valid)
    pw = None if pos_weight is None else torch.as_tensor(
        pos_weight, dtype=logit.dtype, device=logit.device)
    bce = F.binary_cross_entropy_with_logits(logit, target, reduction="none", pos_weight=pw)
    return (bce * m).sum() / m.sum().clamp_min(1.0)


def masked_dice(logit: torch.Tensor, target: torch.Tensor, valid: torch.Tensor,
                eps: float = 1.0) -> torch.Tensor:
    """valid 픽셀에서만 계산하는 Dice (샘플별로 구해 평균)."""
    m = _valid_f(valid)
    p = torch.sigmoid(logit) * m
    t = target * m
    dims = (1, 2, 3)
    inter = (p * t).sum(dims)
    union = p.sum(dims) + t.sum(dims)
    return (1.0 - (2 * inter + eps) / (union + eps)).mean()


def bce_dice(logit: torch.Tensor, target: torch.Tensor, valid: torch.Tensor,
             pos_weight: Optional[float] = None) -> torch.Tensor:
    """물 마스크 손실. 클래스 불균형에 강건."""
    return masked_bce(logit, target, valid, pos_weight) + masked_dice(logit, target, valid)


def masked_huber(pred: torch.Tensor, target: torch.Tensor, valid: torch.Tensor,
                 beta: float = 0.05) -> torch.Tensor:
    """물 영역에서만 계산하는 Huber(smooth L1).

    beta: NDCI 스케일 기준. |오차| < beta 는 L2, 그 밖은 L1 → 이상치에 안 끌려간다.
    """
    m = _valid_f(valid)
    l = F.smooth_l1_loss(pred, target, reduction="none", beta=beta)
    return (l * m).sum() / m.sum().clamp_min(1.0)


def total_loss(out: dict, batch: dict, w_water: float = 1.0, w_index: float = 1.0,
               pos_weight: Optional[float] = None, beta: float = 0.05
               ) -> Tuple[torch.Tensor, dict]:
    """전체 손실 + 항목별 크기 (로깅용 — 두 항의 균형을 눈으로 확인할 것).

    ※ 수식이 등장하지 않는다. 정답은 저장된 .npy 에서 온다.
    """
    y_water, y_index, valid = batch["y_water"], batch["y_index"], batch["valid"]

    l_water = bce_dice(out["water"], y_water, valid, pos_weight)
    l_index = masked_huber(out["index"], y_index, valid & y_water.bool(), beta)

    loss = w_water * l_water + w_index * l_index
    return loss, {"loss": float(loss), "l_water": float(l_water), "l_index": float(l_index)}
