# -*- coding: utf-8 -*-
"""손실 (docs/DESIGN.md §5) — 이진 세그멘테이션 · 3-클래스 겸용.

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
    if logit.shape[1] > 1:                      # 3-클래스 경로 (0 물 · 1 녹조 · 2 육지)
        cls = batch["cls"]
        l_ce = masked_ce(logit, cls, pos_weight if isinstance(pos_weight, (list, tuple)) else None)
        l_dice = masked_dice_multi(logit, cls, logit.shape[1])
        loss = l_ce + l_dice
        return loss, {"loss": loss.detach().item(), "l_bce": l_ce.detach().item(),
                      "l_dice": l_dice.detach().item()}

    y, mask = batch["y"], batch["mask"]
    l_bce = masked_bce(logit, y, mask, pos_weight)
    l_dice = masked_dice(logit, y, mask)
    loss = l_bce + l_dice
    parts = {"loss": loss.detach().item(), "l_bce": l_bce.detach().item(),
             "l_dice": l_dice.detach().item()}
    return loss, parts

# ══════════════════════════════════════════════════════════════════
# 3-클래스 (0 물 · 1 녹조 · 2 육지) — 2026-08-27
# ══════════════════════════════════════════════════════════════════
# 육지를 독립 클래스로 올리면서 붙였다. logit 채널이 1 이면 위의 이진 경로가,
# 3 이면 여기가 돈다 (`total_loss` 가 채널 수로 가른다) — 부르는 쪽은 안 바뀐다.
#
# ⚠ 클래스 불균형이 이진보다 심하다. 2026-08-27 실측으로 라벨 화소가
#   물 77.3 % · 녹조 14.8 % · 제외 7.9 % 인데, 그 물 77 % 의 대부분이 육지로
#   넘어간다. 육지가 최대 클래스가 되므로 **가중치 없이 학습하면 녹조가 묻힌다.**
#   기본 가중치는 화소 빈도의 역수(균형)로 두고 `--class-weight` 로 바꾼다.

def masked_ce(logit, cls, weight=None, ignore_index=255):
    """(B,C,H,W) 로짓 · (B,H,W) 정답. 255 는 손실에서 빠진다."""
    w = None if weight is None else torch.as_tensor(
        weight, dtype=logit.dtype, device=logit.device)
    return F.cross_entropy(logit, cls, weight=w, ignore_index=ignore_index)


def masked_dice_multi(logit, cls, n_class=3, ignore_index=255, eps=1.0):
    """클래스별 Dice 평균. 한 클래스가 아주 작아도 그 클래스가 손실에 남는다."""
    keep = cls != ignore_index
    p = torch.softmax(logit, 1)
    m = keep.unsqueeze(1).to(p.dtype)
    tgt = torch.zeros_like(p)
    tgt.scatter_(1, cls.clamp(0, n_class - 1).unsqueeze(1), 1.0)
    p, tgt = p * m, tgt * m
    dims = (0, 2, 3)
    inter = (p * tgt).sum(dims)
    union = p.sum(dims) + tgt.sum(dims)
    return (1.0 - (2 * inter + eps) / (union + eps)).mean()


def ce_dice(logit, cls, weight=None, n_class=3):
    return masked_ce(logit, cls, weight) + masked_dice_multi(logit, cls, n_class)
