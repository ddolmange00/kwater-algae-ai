"""검증 — 모델 출력이 실제로 All.tif 를 재현하는가.

지표를 왜 이렇게 고르는가
-------------------------
* **R2 / RMSE / MAE**    기본. 다만 R2 는 대상의 분산이 작으면(수면 위주 장면)
                         모델이 멀쩡해도 낮게 나온다. 단독으로 읽으면 안 된다.
* **bias(중앙 편차)**    계통 편향. 분포를 통째로 밀어 놓았는지 본다.
* **중앙 상대오차**      "몇 % 틀렸나" 를 사람이 읽을 수 있는 형태로.
* **분위수 대조**        화소가 어긋나도 분포가 맞으면 지도로는 쓸 만하다.
                         정합 오차와 모델 오차를 분리해 읽기 위한 지표다.
* **블록 평균 R2**       4/8/16/32 px 로 평활한 뒤의 R2. 고주파 성분(정합
                         잔차·모자이크 블렌딩·센서 잡음)을 걷어낸 값이다.
                         실측에서 1px 대비 크게 오르는 것이 확인됐고, 이는
                         잔차의 상당 부분이 모델 탓이 아님을 뜻한다.

**모든 지표는 적합에 쓰지 않은 홀드아웃 캡처에서 계산한다.** 캡처 단위로
갈랐으므로(capture.split_fit_test) 같은 장면이 양쪽에 들어가는 누수가 없다.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .meta import BAND_ORDER
from .models import BandCoef, MODEL_NAMES, vignette_gain

BLOCK_SIZES = (1, 4, 8, 16, 32)
PCTS = (5, 25, 50, 75, 95)


def predict_from_pairs(name: str, m2: np.ndarray, m4: np.ndarray,
                       r: np.ndarray, coef: BandCoef | None) -> np.ndarray:
    """짝 표본(1차원)에 모델을 적용한다.

    M0/M1 은 DN 이 있어야 계산되는데 짝 표본에는 DN 이 없다. 대신 M2 를
    노출·게인으로 되돌리면 M1 과 상수배 관계라 **비교의 형태가 같다.**
    따라서 여기서는 M2 이후만 평가하고, M0/M1 은 cli 의 캡처 단위 검증에서
    다룬다. 없는 것을 있는 척하지 않기 위해 명시적으로 예외를 던진다.
    """
    if name in ("M0_raw", "M1_dark"):
        raise ValueError(f"{name} 은 DN 이 필요해 짝 표본으로 평가할 수 없다")
    if name == "M2_exposure":
        return m2
    if name in ("M3_sensitivity", "M4_irradiance"):
        return m4          # M3 은 M4 와 상수배 -- 선형지표에서 동일
    if coef is None:
        raise ValueError(f"{name} 은 계수가 필요합니다")
    m5 = m4 * vignette_gain(coef.vignette, r)
    if name == "M5_vignette":
        return m5
    if name == "M6_empirical":
        return coef.slope * m5 + coef.intercept
    if name == "M7_direct":
        return coef.direct_slope * m2 + coef.direct_intercept
    if name == "M8_best":
        return coef.best_slope * (m2 * vignette_gain(coef.vignette, r)) \
            + coef.best_intercept
    raise ValueError(name)


def _metrics(pred: np.ndarray, y: np.ndarray) -> dict:
    ok = np.isfinite(pred) & np.isfinite(y)
    p, t = pred[ok].astype(np.float64), y[ok].astype(np.float64)
    if p.size < 10:
        return {"n": int(p.size)}
    err = p - t
    ss = np.sum((t - t.mean()) ** 2)
    rel = np.abs(err) / np.maximum(np.abs(t), 1e-6)
    return {
        "n": int(p.size),
        "r2": float(1.0 - np.sum(err ** 2) / ss) if ss > 0 else float("nan"),
        "pearson_r": float(np.corrcoef(p, t)[0, 1]),
        "rmse": float(np.sqrt(np.mean(err ** 2))),
        "mae": float(np.mean(np.abs(err))),
        "bias_median": float(np.median(err)),
        "rel_err_median_pct": float(100.0 * np.median(rel)),
        "pred_pct": {f"p{q}": float(np.percentile(p, q)) for q in PCTS},
        "true_pct": {f"p{q}": float(np.percentile(t, q)) for q in PCTS},
    }


def _block_r2(pred: np.ndarray, y: np.ndarray, cap: np.ndarray,
              k: int) -> float:
    """캡처별로 연속된 k^2 개 표본을 묶어 평균한 뒤 R2.

    표본이 이미 1차원으로 솎인 상태라 2차원 블록을 만들 수 없으므로,
    **같은 캡처 안에서 순서대로 묶는** 근사를 쓴다. 원 배열이 행 우선이라
    이 묶음은 대체로 같은 행의 이웃 화소들이다. 정확한 2차원 평활은 아니지만
    고주파 성분을 걷어내는 목적에는 같은 방향으로 작동한다.
    """
    if k <= 1:
        m = _metrics(pred, y)
        return m.get("r2", float("nan"))
    ps, ts = [], []
    for c in np.unique(cap):
        sel = cap == c
        p, t = pred[sel], y[sel]
        n = (p.size // (k * k)) * (k * k)
        if n < k * k:
            continue
        ps.append(p[:n].reshape(-1, k * k).mean(axis=1))
        ts.append(t[:n].reshape(-1, k * k).mean(axis=1))
    if not ps:
        return float("nan")
    p, t = np.concatenate(ps), np.concatenate(ts)
    ok = np.isfinite(p) & np.isfinite(t)
    p, t = p[ok], t[ok]
    ss = np.sum((t - t.mean()) ** 2)
    return float(1.0 - np.sum((p - t) ** 2) / ss) if ss > 0 else float("nan")


def evaluate(data: dict, coefs: dict[str, BandCoef],
             models: list[str] | None = None, verbose: bool = True) -> dict:
    """홀드아웃 짝 표본에서 모델별·밴드별 지표를 계산한다."""
    models = models or [m for m in MODEL_NAMES if m not in ("M0_raw", "M1_dark")]
    out: dict = {}
    for name in models:
        out[name] = {}
        for b in BAND_ORDER:
            m2, m4 = data[f"{b}_m2"], data[f"{b}_m4"]
            r, y, cp = data[f"{b}_r"], data[f"{b}_y"], data[f"{b}_cap"]
            if y.size == 0:
                out[name][b] = {"n": 0}
                continue
            pred = predict_from_pairs(name, m2, m4, r, coefs.get(b))
            met = _metrics(pred, y)
            met["block_r2"] = {f"k{k}": _block_r2(pred, y, cp, k)
                               for k in BLOCK_SIZES}
            out[name][b] = met
    if verbose:
        report(out)
    return out


def report(res: dict) -> None:
    print("\n" + "=" * 78)
    print("홀드아웃 검증 — 모델별 밴드 평균 (적합에 쓰지 않은 캡처)")
    print("=" * 78)
    print(f"{'모델':16} {'R2':>8} {'RMSE':>9} {'MAE':>9} {'편향':>9} "
          f"{'상대오차%':>10} {'R2@8px':>8} {'R2@32px':>8}")
    for name, per in res.items():
        v = [m for m in per.values() if m.get("n", 0) > 10]
        if not v:
            continue
        f = lambda k: float(np.mean([m[k] for m in v]))  # noqa: E731
        b8 = float(np.mean([m["block_r2"]["k8"] for m in v]))
        b32 = float(np.mean([m["block_r2"]["k32"] for m in v]))
        print(f"{name:16} {f('r2'):8.4f} {f('rmse'):9.5f} {f('mae'):9.5f} "
              f"{f('bias_median'):+9.5f} {f('rel_err_median_pct'):10.2f} "
              f"{b8:8.4f} {b32:8.4f}")

    best = max(res, key=lambda n: np.mean(
        [m.get("r2", -9) for m in res[n].values() if m.get("n", 0) > 10]))
    print(f"\n밴드별 상세 — {best}")
    print(f"{'밴드':8} {'R2':>8} {'RMSE':>9} {'편향':>9} {'상대오차%':>10} "
          f"{'추정 p50':>9} {'정답 p50':>9} {'R2@8px':>8}")
    for b in BAND_ORDER:
        m = res[best].get(b, {})
        if m.get("n", 0) <= 10:
            print(f"{b:8} {'표본 부족':>8}")
            continue
        print(f"{b:8} {m['r2']:8.4f} {m['rmse']:9.5f} {m['bias_median']:+9.5f} "
              f"{m['rel_err_median_pct']:10.2f} {m['pred_pct']['p50']:9.4f} "
              f"{m['true_pct']['p50']:9.4f} {m['block_r2']['k8']:8.4f}")


def save(res: dict, path: str | Path) -> None:
    Path(path).write_text(json.dumps(res, indent=1, ensure_ascii=False,
                                     default=float), encoding="utf-8")
