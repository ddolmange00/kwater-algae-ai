# -*- coding: utf-8 -*-
"""평가지표: 물 영역 지수 R², 물마스크 IoU."""
import torch


@torch.no_grad()
def masked_r2(pred: torch.Tensor, target: torch.Tensor, mask: torch.Tensor) -> float:
    """물 영역에서 공식(임시정답) 대비 결정계수 R²."""
    m = mask > 0.5
    if m.sum() == 0:
        return float("nan")
    p = pred[m]; t = target[m]
    ss_res = ((t - p) ** 2).sum()
    ss_tot = ((t - t.mean()) ** 2).sum().clamp_min(1e-8)
    return (1.0 - ss_res / ss_tot).item()


@torch.no_grad()
def water_iou(logit: torch.Tensor, target: torch.Tensor, thr: float = 0.5) -> float:
    """물마스크 IoU (예측 vs 임시정답 물 영역)."""
    pred = (torch.sigmoid(logit) > thr).float()
    inter = (pred * target).sum()
    union = pred.sum() + target.sum() - inter
    return (inter / union.clamp_min(1.0)).item()
