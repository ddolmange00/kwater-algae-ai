# -*- coding: utf-8 -*-
"""이진 세그멘테이션 평가 (docs/DESIGN.md §11).

mask(=valid & label!=255) 안에서만 채점한다. 확률 임계 τ 를 스윕해 IoU 최대 τ 를 고르고,
그 τ 에서 IoU · Dice · precision · recall 을 낸다.

⚠️ τ 는 **검증 날짜에서만** 고른다. test 에서 고르면 누수다.
"""
from typing import Dict, Optional, Sequence

import numpy as np
import torch

TAUS = np.round(np.arange(0.05, 0.96, 0.05), 3)

# 다클래스(softmax) 로짓이 들어오면 **녹조 채널**만 뽑아 이진으로 채점한다.
# 값은 greenalgae/learn/codes.py 의 LABEL_ALGAE 와 같아야 한다 (여기서 import 하면
# 학습 스크립트의 sys.path 얹기 방식마다 달라져 깨진다 — 숫자 하나만 둔다).
ALGAE_CH = 1


def _safe_div(a: float, b: float) -> float:
    return float(a / b) if b > 0 else float("nan")


class Evaluator:
    """배치를 누적해 τ별 혼동행렬을 만든다."""

    def __init__(self, taus: Sequence[float] = TAUS):
        self.taus = np.asarray(taus, np.float64)
        T = len(self.taus)
        self.tp = np.zeros(T); self.fp = np.zeros(T); self.fn = np.zeros(T)

    @torch.no_grad()
    def update(self, logit: torch.Tensor, batch: Dict[str, torch.Tensor],
               is_prob: bool = False) -> None:
        """logit: (B,1,H,W) 로짓(기본) 또는 확률(is_prob=True, TTA 평균낸 경우).

        채널이 여럿이면 다클래스 학습(0 물 · 1 녹조 · 2 육지 · 3 그림자)이다.
        그때는 softmax 의 **녹조 채널**을 확률로 삼는다 — 지표(IoU·P·R)의 뜻이
        이진 학습과 같아야 두 판을 나란히 견줄 수 있다.

        2026-08-28 — 이 갈래가 없어서 다클래스 학습이 첫 검증에서 죽었다.
        (B,C,H,W) 를 그대로 펴면 mask(B,1,H,W) 와 길이가 안 맞는다.
        """
        m = batch["mask"].bool().reshape(-1)
        if not bool(m.any()):
            return
        if logit.shape[1] > 1:
            prob_map = logit if is_prob else torch.softmax(logit, 1)
            prob = prob_map[:, ALGAE_CH].reshape(-1)[m]
        else:
            v = logit.reshape(-1)[m]
            prob = v if is_prob else torch.sigmoid(v)
        y = batch["y"].bool().reshape(-1)[m]

        taus = torch.as_tensor(self.taus, dtype=prob.dtype, device=prob.device)
        pred = prob[None, :] > taus[:, None]                     # (T, N)
        self.tp += (pred & y[None]).sum(1).double().cpu().numpy()
        self.fp += (pred & ~y[None]).sum(1).double().cpu().numpy()
        self.fn += (~pred & y[None]).sum(1).double().cpu().numpy()

    def best_tau(self) -> float:
        iou = self.tp / np.maximum(self.tp + self.fp + self.fn, 1e-9)
        return float(self.taus[int(np.argmax(iou))])

    def _at(self, tp: float, fp: float, fn: float) -> Dict[str, float]:
        return {
            "iou": _safe_div(tp, tp + fp + fn),
            "dice": _safe_div(2 * tp, 2 * tp + fp + fn),
            "precision": _safe_div(tp, tp + fp),
            "recall": _safe_div(tp, tp + fn),
        }

    def compute(self, tau: Optional[float] = None) -> Dict[str, object]:
        tau = self.best_tau() if tau is None else float(tau)
        t = int(np.argmin(np.abs(self.taus - tau)))
        out = {"tau": float(self.taus[t])}
        out.update(self._at(self.tp[t], self.fp[t], self.fn[t]))
        out["n_pos"] = float(self.tp[t] + self.fn[t])
        return out


def format_report(m: Dict[str, object], title: str = "") -> str:
    L = []
    if title:
        L.append(f"── {title}")
    L.append(f"  τ = {m['tau']:.2f}")
    L.append(f"  IoU {m['iou']:.4f}  Dice {m['dice']:.4f}  "
             f"P {m['precision']:.4f}  R {m['recall']:.4f}   (녹조화소 {m['n_pos']:,.0f})")
    return "\n".join(L)
