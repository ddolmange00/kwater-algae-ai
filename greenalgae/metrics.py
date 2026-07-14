# -*- coding: utf-8 -*-
"""구역별 평가 (docs/DESIGN.md §8).

> # 전체 수체 R²를 헤드라인으로 쓰지 마라. 어차피 0.99가 나온다.

물 픽셀의 대부분은 사람이 손 안 댄 맑은 물이고, 거기서 정답은 수식 초안 그대로다.
모델이 쉽게 맞춘다. **레거시의 0.995와 구분이 안 된다.**
**개선은 사람이 고친 구역에서만 드러난다.**

구역은 수식 초안의 물마스크(`draft_water`)와 사람 정답(`y_water`)을 비교해 가른다:

    지운 곳   =  draft_water & ~y_water    수식은 물이라 했는데 사람이 지움  (나무·정반사)
                 → **FP율**  : 모델이 여기에 녹조를 찍는가
    살린 곳   =  ~draft_water & y_water    수식이 지웠는데 사람이 살림      (★ 스컴)
                 → **Recall**: 모델이 여기를 찾아내는가

**살린 곳 Recall이 이 프로젝트의 대표 숫자다.**
수식은 여기서 **구조적으로 0점**이다 — 자기가 지운 곳을 자기가 찾을 수는 없다.
(같은 이유로 수식의 "지운 곳 FP율"은 구조적으로 1.0이다. `formula()` 가 이를 확인해준다.)

⚠️ **평가는 항상 사람 정답(variant="C")으로 한다.** 학습만 A/B/C로 갈린다 (§9).
   "나무에 안 찍는가 / 스컴을 찾는가"는 무엇으로 학습했든 똑같이 물어야 하는 질문이다.
"""
from typing import Dict, Optional, Sequence

import numpy as np
import torch

TAUS = np.round(np.arange(0.05, 0.96, 0.05), 3)

# index 지표를 재는 구역 (전부 '물' 영역 안에서)
_IDX_REGIONS = ("all", "untouched", "raised")


def _safe_div(a: float, b: float) -> float:
    return float(a / b) if b > 0 else float("nan")


class Evaluator:
    """배치를 누적해 구역별 지표를 낸다. 예측 확률과 지수를 모두 받는다."""

    def __init__(self, taus: Sequence[float] = TAUS):
        self.taus = np.asarray(taus, np.float64)
        T = len(self.taus)
        # 전체 마스크 혼동행렬 (valid 안에서, τ별)
        self.tp = np.zeros(T); self.fp = np.zeros(T); self.fn = np.zeros(T)
        # 구역별 — 모델이 '물'이라고 한 픽셀 수 (τ별)
        self.n_erased = 0.0;   self.hit_erased = np.zeros(T)     # → FP율
        self.n_restored = 0.0; self.hit_restored = np.zeros(T)   # → Recall
        # 수식 초안 베이스라인 (τ 무관)
        self.f_tp = self.f_fp = self.f_fn = 0.0
        # 지수 오차 누적: [n, Σy, Σy², Σ(y−p)², Σ|y−p|]
        self._idx = {r: np.zeros(5) for r in _IDX_REGIONS}

    # ────────────────────────── 누적 ──────────────────────────
    @torch.no_grad()
    def update(self, out: Dict[str, torch.Tensor], batch: Dict[str, torch.Tensor],
               water_is_prob: bool = False) -> None:
        """out["water"] 는 기본적으로 **logit** 이다 (모델 출력 그대로).
        TTA 로 확률을 이미 평균낸 경우엔 water_is_prob=True 로 넘긴다."""
        v = batch["valid"].bool().reshape(-1)
        if not bool(v.any()):
            return
        w = out["water"].reshape(-1)[v]
        prob = w if water_is_prob else torch.sigmoid(w)
        pred_idx = out["index"].reshape(-1)[v].double()
        yw = batch["y_water"].bool().reshape(-1)[v]
        yi = batch["y_index"].reshape(-1)[v].double()
        ed = batch["edit"].reshape(-1)[v]
        dw = batch["draft_water"].bool().reshape(-1)[v]

        erased = dw & ~yw          # 수식은 물, 사람은 아니다  → 나무·정반사
        restored = ~dw & yw        # 수식은 아니다, 사람은 물  → ★ 스컴
        self.n_erased += float(erased.sum())
        self.n_restored += float(restored.sum())

        taus = torch.as_tensor(self.taus, dtype=prob.dtype, device=prob.device)
        pred = prob[None, :] > taus[:, None]                     # (T, N)
        self.tp += (pred & yw[None]).sum(1).double().cpu().numpy()
        self.fp += (pred & ~yw[None]).sum(1).double().cpu().numpy()
        self.fn += (~pred & yw[None]).sum(1).double().cpu().numpy()
        self.hit_erased += (pred & erased[None]).sum(1).double().cpu().numpy()
        self.hit_restored += (pred & restored[None]).sum(1).double().cpu().numpy()

        # 수식 초안 베이스라인 — 예측이 곧 draft_water 다 (τ 없음)
        self.f_tp += float((dw & yw).sum())
        self.f_fp += float((dw & ~yw).sum())
        self.f_fn += float((~dw & yw).sum())

        # 지수 오차 — 물 영역에서만
        sels = {"all": yw, "untouched": yw & (ed == 0), "raised": yw & (ed == 2)}
        for r, sel in sels.items():
            if not bool(sel.any()):
                continue
            y, p = yi[sel], pred_idx[sel]
            a = self._idx[r]
            a[0] += float(sel.sum())
            a[1] += float(y.sum())
            a[2] += float((y * y).sum())
            a[3] += float(((y - p) ** 2).sum())
            a[4] += float((y - p).abs().sum())

    # ────────────────────────── 산출 ──────────────────────────
    def best_tau(self) -> float:
        """IoU가 최대가 되는 τ. **검증 날짜에서만 고른다** — test에서 고르면 누수다."""
        iou = self.tp / np.maximum(self.tp + self.fp + self.fn, 1e-9)
        return float(self.taus[int(np.argmax(iou))])

    def _mask_at(self, tp: float, fp: float, fn: float) -> Dict[str, float]:
        return {
            "iou": _safe_div(tp, tp + fp + fn),
            "dice": _safe_div(2 * tp, 2 * tp + fp + fn),
            "precision": _safe_div(tp, tp + fp),
            "recall": _safe_div(tp, tp + fn),
        }

    def _index_at(self, r: str) -> Dict[str, float]:
        n, sy, syy, sse, sae = self._idx[r]
        if n < 2:
            return {"n": 0.0, "r2": float("nan"), "mae": float("nan"), "rmse": float("nan")}
        ss_tot = syy - sy * sy / n
        return {
            "n": float(n),
            "r2": 1.0 - _safe_div(sse, ss_tot) if ss_tot > 1e-12 else float("nan"),
            "mae": _safe_div(sae, n),
            "rmse": float(np.sqrt(_safe_div(sse, n))),
        }

    def compute(self, tau: Optional[float] = None) -> Dict[str, object]:
        """τ 에서의 지표 일습. τ 를 안 주면 IoU 최대 τ 를 쓴다."""
        tau = self.best_tau() if tau is None else float(tau)
        t = int(np.argmin(np.abs(self.taus - tau)))

        out: Dict[str, object] = {"tau": float(self.taus[t])}
        out["mask"] = self._mask_at(self.tp[t], self.fp[t], self.fn[t])

        # ★ 헤드라인 두 개
        out["erased_fp_rate"] = _safe_div(self.hit_erased[t], self.n_erased)      # 낮을수록 좋다
        out["restored_recall"] = _safe_div(self.hit_restored[t], self.n_restored)  # 높을수록 좋다
        out["n_erased"] = self.n_erased
        out["n_restored"] = self.n_restored

        for r in _IDX_REGIONS:
            out[f"index_{r}"] = self._index_at(r)
        return out

    def formula(self) -> Dict[str, object]:
        """수식 초안 자체를 같은 자로 채점한 베이스라인.

        `erased_fp_rate` 는 1.0, `restored_recall` 은 0.0 이 **정의상** 나온다.
        (수식이 물이라 한 곳을 사람이 지운 게 '지운 곳'이고,
         수식이 아니라 한 곳을 사람이 살린 게 '살린 곳'이므로.)
        이 값이 안 나오면 라벨 파일이나 구역 정의가 어딘가 어긋난 것이다 — 무결성 점검용이다.
        """
        return {
            "mask": self._mask_at(self.f_tp, self.f_fp, self.f_fn),
            "erased_fp_rate": 1.0 if self.n_erased > 0 else float("nan"),
            "restored_recall": 0.0 if self.n_restored > 0 else float("nan"),
        }


def format_report(m: Dict[str, object], title: str = "") -> str:
    """평가 결과를 사람이 읽는 표로."""
    mk = m["mask"]
    L = []
    if title:
        L.append(f"── {title}")
    L.append(f"  τ = {m['tau']:.2f}")
    L.append(f"  마스크      IoU {mk['iou']:.4f}  Dice {mk['dice']:.4f}  "
             f"P {mk['precision']:.4f}  R {mk['recall']:.4f}")
    L.append(f"  ★ 지운 곳    FP율   {m['erased_fp_rate']:.4f}   (낮을수록 좋다, n={m['n_erased']:,.0f})")
    L.append(f"  ★ 살린 곳    Recall {m['restored_recall']:.4f}   (높을수록 좋다, n={m['n_restored']:,.0f})")
    for r in _IDX_REGIONS:
        a = m[f"index_{r}"]
        L.append(f"  지수 [{r:9s}] R² {a['r2']:.4f}  MAE {a['mae']:.4f}  RMSE {a['rmse']:.4f}  (n={a['n']:,.0f})")
    L.append("  ※ 전체 수체 R²는 헤드라인이 아니다. ★ 두 줄에서 승부가 난다.")
    return "\n".join(L)
