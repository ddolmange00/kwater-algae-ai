"""밴드별 계수 적합 — 비네팅 V(r) 과 경험식 a·x+c.

두 단계로 나눠 적합한다. 순서가 중요하다.

  1) 비네팅 V(r)
     y/M4 의 **반경별 중앙값** 프로파일을 구해 r^2 의 2차 다항식으로 적합한다.
     중심(r=0)에서 1이 되도록 정규화하므로 V 는 모양만 담고 절대 배율은 담지
     않는다. 절대 배율은 다음 단계의 a 가 가져간다 -- 두 자유도가 겹치면
     서로를 상쇄해 계수가 불안정해지기 때문이다.

     평균이 아니라 중앙값을 쓰는 이유: 정사영상은 모자이크라 이음매(seam)에서
     다른 촬영본의 값이 섞여 들어온다. 평균은 그 이상치에 끌려간다.

  2) 경험식 a·M5 + c
     최소제곱으로 밴드별 1차식을 적합한다. 절편 c 를 남기는 이유는 실측에서
     0.013~0.042 의 가법 항이 일관되게 나왔기 때문이다 (대기 산란광 등
     M4 가 담지 못하는 성분). 강제로 0 을 지나게 하면 그 오차가 기울기로
     흡수돼 저반사 영역이 통째로 틀어진다.

이상치 처리
-----------
1회 적합 후 잔차의 로버스트 표준편차(MAD 기반) 3배를 넘는 화소를 빼고 다시
적합한다. 모자이크 이음매·정합 잔차·수면 반사(glint)가 여기서 걸러진다.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .meta import BAND_ORDER
from .models import BandCoef

N_RADIAL_BINS = 20
MIN_BIN_COUNT = 300
CLIP_SIGMA = 3.0


def _robust_line(x: np.ndarray, y: np.ndarray,
                 clip_sigma: float = CLIP_SIGMA) -> tuple[float, float, float, int]:
    """이상치 1회 절단 최소제곱. 반환 (기울기, 절편, R2, 사용표본수).

    **반드시 float64 로 올린다.** 짝 표본은 메모리를 아끼려고 float32 로
    저장되는데, M2 는 값이 10~100 대라 400만 표본의 제곱합이 float32 범위를
    넘어 overflow/divide-by-zero 가 난다(실측 확인). 정밀도가 아니라 정확성의
    문제라 선택이 아니다.
    """
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if x.size < 10:
        return 1.0, 0.0, float("nan"), int(x.size)
    A = np.c_[x, np.ones_like(x)]
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    res = y - A @ coef
    mad = np.median(np.abs(res - np.median(res)))
    sigma = 1.4826 * mad
    if sigma > 0:
        keep = np.abs(res - np.median(res)) <= clip_sigma * sigma
        if keep.sum() >= 10:
            x, y, A = x[keep], y[keep], A[keep]
            coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    pred = A @ coef
    ss = np.sum((y - y.mean()) ** 2)
    r2 = float(1.0 - np.sum((y - pred) ** 2) / ss) if ss > 0 else float("nan")
    return float(coef[0]), float(coef[1]), r2, int(x.size)


def fit_vignette(m4: np.ndarray, y: np.ndarray, r: np.ndarray
                 ) -> tuple[list[float], list[dict]]:
    """y/M4 의 반경 프로파일에서 V(r) 을 추정한다 (중심 = 1 로 정규화)."""
    m4 = np.asarray(m4, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    r = np.asarray(r, dtype=np.float64)
    ok = np.isfinite(m4) & np.isfinite(y) & np.isfinite(r) & (m4 > 1e-9)
    if ok.sum() < 1000:
        return [0.0, 0.0, 1.0], []
    ratio = y[ok] / m4[ok]
    rr = r[ok]
    edges = np.linspace(0.0, 1.0, N_RADIAL_BINS + 1)
    rc, vc, prof = [], [], []
    for i in range(N_RADIAL_BINS):
        sel = (rr >= edges[i]) & (rr < edges[i + 1])
        n = int(sel.sum())
        if n < MIN_BIN_COUNT:
            continue
        med = float(np.median(ratio[sel]))
        rc.append(float((edges[i] + edges[i + 1]) / 2.0))
        vc.append(med)
        prof.append({"r": round(rc[-1], 3), "ratio_median": round(med, 5), "n": n})
    if len(rc) < 4:
        return [0.0, 0.0, 1.0], prof
    rc = np.asarray(rc)
    vc = np.asarray(vc) / vc[0]          # 중심 = 1
    coef = np.polyfit(rc ** 2, vc, 2)    # r^2 에 대한 2차 = r 에 대한 4차 짝수항
    for p, v in zip(prof, vc):
        p["ratio_normalized"] = round(float(v), 4)
    return [float(c) for c in coef], prof


def fit_band(m2: np.ndarray, m4: np.ndarray, y: np.ndarray, r: np.ndarray
             ) -> tuple[BandCoef, dict]:
    """밴드 하나의 전체 계수를 적합한다."""
    vig, prof = fit_vignette(m4, y, r)
    m5 = m4 * np.polyval(np.asarray(vig), r ** 2)
    a, c, r2, n = _robust_line(m5, y)
    da, dc, dr2, _ = _robust_line(m2, y)
    m8 = np.asarray(m2, dtype=np.float64) * np.polyval(
        np.asarray(vig), np.asarray(r, dtype=np.float64) ** 2)
    ba, bc, br2, _ = _robust_line(m8, y)
    coef = BandCoef(vignette=vig, slope=a, intercept=c,
                    direct_slope=da, direct_intercept=dc,
                    best_slope=ba, best_intercept=bc,
                    n_samples=n, r2_fit=r2)
    diag = {
        "vignette_edge_over_center": (round(float(np.polyval(np.asarray(vig), 1.0)
                                                  / np.polyval(np.asarray(vig), 0.0)), 4)
                                      if prof else None),
        "radial_profile": prof,
        "M6_slope": round(a, 5), "M6_intercept": round(c, 6),
        "M6_r2_fit": round(r2, 4),
        "M7_slope": round(da, 6), "M7_intercept": round(dc, 6),
        "M7_r2_fit": round(dr2, 4),
        "M8_slope": round(ba, 6), "M8_intercept": round(bc, 6),
        "M8_r2_fit": round(br2, 4),
        "n_used": n,
    }
    return coef, diag


def fit_all(data: dict, verbose: bool = True
            ) -> tuple[dict[str, BandCoef], dict]:
    """pairs.build() 가 만든 표본에서 5밴드 계수를 전부 적합한다."""
    coefs, diags = {}, {}
    if verbose:
        print(f"\n{'밴드':8} {'표본':>10} {'비네팅 외/내':>12} "
              f"{'M8 기울기':>10} {'M8 절편':>10} {'M6 R2':>7} {'M7 R2':>7} {'M8 R2':>7}")
    for b in BAND_ORDER:
        c, d = fit_band(data[f"{b}_m2"], data[f"{b}_m4"],
                        data[f"{b}_y"], data[f"{b}_r"])
        coefs[b], diags[b] = c, d
        if verbose:
            ve = d["vignette_edge_over_center"]
            print(f"{b:8} {d['n_used']:10,} {ve if ve is not None else '-':>12} "
                  f"{d['M8_slope']:10.4f} {d['M8_intercept']:10.5f} "
                  f"{d['M6_r2_fit']:7.4f} {d['M7_r2_fit']:7.4f} {d['M8_r2_fit']:7.4f}")
    return coefs, diags


def save(coefs: dict[str, BandCoef], diags: dict, path: str | Path,
         extra: dict | None = None) -> None:
    payload = {"coefficients": {b: c.to_dict() for b, c in coefs.items()},
               "diagnostics": diags}
    if extra:
        payload.update(extra)
    Path(path).write_text(json.dumps(payload, indent=1, ensure_ascii=False),
                          encoding="utf-8")


def load(path: str | Path) -> dict[str, BandCoef]:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return {b: BandCoef.from_dict(v) for b, v in d["coefficients"].items()}
