# -*- coding: utf-8 -*-
"""시야각 의존 편향장 — 겹침에서 실측으로 추정한다 (기하 계산 없이).

왜 기하 계산을 안 쓰나
    · 자세 메타(IrradianceYaw/Pitch/Roll)는 DLS 의 IMU 값이라 못 믿는다. 몇 초 간격
      캡처에서 yaw 가 −64° → +36° → +13° 로 튄다(20220812 IMG_0100~0105).
    · 태양천정각이 약 60° 인데 이 카메라 최대 시야천정각은 29° 다. 정반사 방향이 화면에
      아예 안 들어온다 → 교과서적 sun-glint 마스킹은 대상 자체가 없다.
    · 남는 원인(하늘반사의 프레넬 각의존, 수면 BRDF, 파면 기울기 꼬리)은 전부 시야천정각에
      대해 완만하게 변한다. 즉 **주점으로부터의 거리 r 의 함수**로 근사할 수 있다.

모델
    ρ_관측(λ, r) = ρ_참(λ) + g_λ(r)            표면반사는 더해지므로 가산 모델
    겹치는 두 프레임에서 같은 지점을 보면
        d_λ = ρ_B − ρ_A = g_λ(r_B) − g_λ(r_A)
    참값 ρ_참 이 소거된다 → 겹침 자료만으로 g 를 최소제곱으로 풀 수 있다.
    (평판 보정(flat-fielding)과 같은 구조다.)

한계 — 반드시 알고 쓸 것
    상수항은 원리적으로 못 구한다. d 에서 소거되기 때문이다. 즉 **화면 전체에 균일하게
    깔린 표면반사는 이 방법으로 제거되지 않는다.** 없앨 수 있는 건 '위치에 따라 달라지는'
    성분뿐이고, 그게 프레임 간 불일치의 원인이다.

사용:
    python v2/glint/viewfield.py data/raw_kwater/daecheong_hoenam_2022/20220812
"""
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from radiometry import (BANDS, find_captures, load_c_band, nearest_c_band,   # noqa: E402
                        reflectance_stack)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "validate"))
from repeatability import (block_mean, flight_captures, register, to8)       # noqa: E402

FIELD_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "calib")
DEGREE = 3          # g(r) 다항 차수 (상수항 제외 → r, r², r³)
PP = (678.3, 487.5)  # 주점(px) — XMP PrincipalPoint 2.54347,1.82795 mm ÷ 3.75µm


def radius_map(shape, pp=PP):
    """주점으로부터의 정규화 거리 (모서리 ≈ 1). 시야천정각의 단조 대리변수."""
    h, w = shape
    x, y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    r = np.hypot(x - pp[0], y - pp[1])
    return (r / np.hypot(max(pp[0], w - pp[0]), max(pp[1], h - pp[1]))).astype(np.float32)


def _basis(r, degree=DEGREE):
    """[r, r², …] — 상수항은 뺀다(어차피 소거되어 추정 불가)."""
    r = np.asarray(r, np.float64)
    return np.stack([r ** k for k in range(1, degree + 1)], axis=-1)


def _basis_xy(x, y, degree=DEGREE):
    """2D 다항 기저 — 반경 모델을 포함하는 더 넓은 가설.

    반경만으로 설명이 안 될 때 '방위각 의존이 있나'를 가르는 용도다. 이것마저 설명력이
    없으면 불일치는 **프레임에 고정된 편향장이 아니다** → 마스킹·평판보정 계열로는 못 잡는다.
    """
    x = np.asarray(x, np.float64)
    y = np.asarray(y, np.float64)
    cols = []
    for total in range(1, degree + 1):          # 상수항(총차수 0) 제외
        for i in range(total + 1):
            cols.append(x ** i * y ** (total - i))
    return np.stack(cols, axis=-1)


def collect(date_dir, C_band=None, gap=2, max_pairs=16, nir_max=0.12,
            per_pair=40000, verbose=True):
    """겹치는 쌍에서 (r_A, r_B, d_λ) 표본을 모은다."""
    date = os.path.basename(os.path.normpath(date_dir))
    if C_band is None:
        C_band = load_c_band(date) or nearest_c_band(date)[0]
        if C_band is None:
            raise SystemExit(f"C_band 없음 — python v2/radiometry/panel.py {date_dir}")

    caps = find_captures(date_dir)
    flight = [c for c in flight_captures(date_dir) if c in caps]
    starts = list(range(0, max(1, len(flight) - gap)))
    if len(starts) > max_pairs * 4:
        starts = sorted(set(starts[int(round(t))] for t in
                            np.linspace(0, len(starts) - 1, max_pairs * 4)))

    sift = cv2.SIFT_create(nfeatures=10000)
    RA, RB, D = [], [], []
    npairs = 0
    for i in starts:
        if npairs >= max_pairs:
            break
        ca, cb = flight[i], flight[i + gap]
        try:
            sa, va = reflectance_stack(caps[ca], C_band)
            sb, vb = reflectance_stack(caps[cb], C_band)
        except Exception:
            continue
        gi, ni = BANDS.index("Green"), BANDS.index("NIR")
        H, inl = register(to8(sa[gi]), to8(sb[gi]), sift)
        if H is None:
            continue

        h, w = sb[gi].shape
        rmap = radius_map((h, w))
        ov = cv2.warpPerspective(np.ones((sa.shape[1], sa.shape[2]), np.float32),
                                 H, (w, h)) > 0.999
        ov = cv2.erode(ov.astype(np.uint8), np.ones((31, 31), np.uint8)).astype(bool)
        vaw = cv2.warpPerspective(va.astype(np.uint8), H, (w, h)).astype(bool)
        # A 쪽 화소의 '원래 프레임 내 반경'을 B 좌표계로 옮겨온다 → 화소마다 (r_A, r_B) 확보
        rA = cv2.warpPerspective(rmap, H, (w, h))
        nir_a = cv2.warpPerspective(sa[ni], H, (w, h))
        grn_a = cv2.warpPerspective(sa[gi], H, (w, h))
        water = (ov & vaw & vb & (sb[ni] < nir_max) & (nir_a < nir_max)
                 & (sb[gi] > sb[ni]) & (grn_a > nir_a))
        if water.sum() < 20000:
            continue

        # 정규화 화면좌표도 같이 옮겨온다 (2D 편향장 가설 검정용)
        xs, ys = np.meshgrid(np.linspace(-1, 1, w, dtype=np.float32),
                             np.linspace(-1, 1, h, dtype=np.float32))
        xA = cv2.warpPerspective(xs, H, (w, h))
        yA = cv2.warpPerspective(ys, H, (w, h))

        idx = np.flatnonzero(water.ravel())
        if idx.size > per_pair:
            idx = idx[np.linspace(0, idx.size - 1, per_pair).astype(int)]
        RA.append(np.stack([rA.ravel()[idx], xA.ravel()[idx], yA.ravel()[idx]]))
        RB.append(np.stack([rmap.ravel()[idx], xs.ravel()[idx], ys.ravel()[idx]]))
        d = np.stack([cv2.warpPerspective(sa[k], H, (w, h)).ravel()[idx] for k in range(5)])
        D.append(np.stack([sb[k].ravel()[idx] for k in range(5)]) - d)
        npairs += 1
        if verbose:
            print(f"    [쌍] {ca}-{cb} inlier={inl:4d} 표본={idx.size}")

    if not RA:
        raise SystemExit("표본 없음")
    A = np.concatenate(RA, axis=1)
    B = np.concatenate(RB, axis=1)
    return (dict(rA=A[0], xA=A[1], yA=A[2], rB=B[0], xB=B[1], yB=B[2]),
            np.concatenate(D, axis=1), npairs)


def fit_field(S, D, degree=DEGREE, basis="radial"):
    """최소제곱으로 g_λ 계수 추정. 반환 {밴드: [c1..ck]} + 진단.

    basis="radial" : g(r)      — 시야천정각만 (등방 가정)
    basis="xy"     : g(x, y)   — 방위각 의존까지 포함하는 더 넓은 가설
    """
    if basis == "xy":
        A = _basis_xy(S["xB"], S["yB"], degree) - _basis_xy(S["xA"], S["yA"], degree)
    else:
        A = _basis(S["rB"], degree) - _basis(S["rA"], degree)
    coef, diag = {}, {}
    for i, b in enumerate(BANDS):
        d = D[i].astype(np.float64)
        k = np.isfinite(d) & np.all(np.isfinite(A), axis=1)
        c, *_ = np.linalg.lstsq(A[k], d[k], rcond=None)
        resid = d[k] - A[k] @ c
        coef[b] = c.tolist()
        diag[b] = dict(n=int(k.sum()), sd_before=float(d[k].std()),
                       sd_after=float(resid.std()),
                       explained=float(max(0.0, 1 - resid.var() / max(d[k].var(), 1e-18))))
    return coef, diag


def field_map(shape, coef_band, pp=PP):
    """g_λ(r) 를 화면 전체에 편 맵. 반사율에서 빼면 된다."""
    r = radius_map(shape, pp)
    return _basis(r.ravel(), len(coef_band)).dot(np.asarray(coef_band)).reshape(shape).astype(np.float32)


def correct_stack(stack, coef, pp=PP):
    """반사율 스택에서 편향장을 뺀다. coef 는 fit_field 출력."""
    out = np.array(stack, dtype=np.float32, copy=True)
    shape = stack.shape[1:]
    for i, b in enumerate(BANDS):
        if b in coef:
            out[i] -= field_map(shape, coef[b], pp)
    return out


def save(date, coef, diag=None):
    os.makedirs(FIELD_DIR, exist_ok=True)
    p = os.path.join(FIELD_DIR, f"{date}_viewfield.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"date": date, "degree": len(next(iter(coef.values()))),
                   "pp": list(PP), "coef": coef, "diag": diag or {}},
                  f, ensure_ascii=False, indent=2)
    return p


def load(date):
    p = os.path.join(FIELD_DIR, f"{date}_viewfield.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)["coef"]


def main():
    import argparse
    ap = argparse.ArgumentParser(description="시야각 편향장 추정")
    ap.add_argument("date_dir")
    ap.add_argument("--gap", type=int, default=2)
    ap.add_argument("--pairs", type=int, default=16)
    ap.add_argument("--degree", type=int, default=DEGREE)
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    date = os.path.basename(os.path.normpath(a.date_dir))
    print(f"[{date}] 겹침 표본 수집")
    S, D, npairs = collect(a.date_dir, gap=a.gap, max_pairs=a.pairs)
    print(f"\n쌍 {npairs}개 · 표본 {S['rA'].size:,}개")
    print(f"반경차 |r_B−r_A| 중앙값 {np.median(np.abs(S['rB']-S['rA'])):.3f}"
          "   ← 이 값이 커야 g 를 구분해 낼 수 있다")

    results = {}
    for basis in ("radial", "xy"):
        coef, diag = fit_field(S, D, a.degree, basis)
        results[basis] = (coef, diag)
        nterm = len(next(iter(coef.values())))
        print(f"\n{'='*82}")
        print(f"편향장 가설: {'g(r) 등방' if basis=='radial' else 'g(x,y) 2D'} "
              f"— {a.degree}차 · 항 {nterm}개 (상수항 제외)")
        print(f"{'='*82}")
        print(f"{'밴드':9s} {'차이SD 전':>10s} {'차이SD 후':>10s} {'설명된 분산':>12s}")
        for b in BANDS:
            d = diag[b]
            print(f"{b:9s} {d['sd_before']:10.5f} {d['sd_after']:10.5f} "
                  f"{d['explained']*100:11.1f}%")

    print(f"\n{'='*82}")
    print("판정")
    print(f"{'='*82}")
    ex_xy = {b: results['xy'][1][b]['explained'] for b in BANDS}
    key = max(ex_xy["Red"], ex_xy["RedEdge"])
    print(f"  NDCI 가 쓰는 Red·RedEdge 의 2D 설명력: "
          f"Red {ex_xy['Red']*100:.1f}% · RedEdge {ex_xy['RedEdge']*100:.1f}%")
    if key < 0.05:
        print("  → 프레임에 고정된 편향장이 아니다. 마스킹·평판보정 계열로는 못 잡는다.")
        print("     남는 설명은 '관측 시점마다 수면 상태가 실제로 다르다'(파면 이동)이다.")
        print("     대응은 보정이 아니라 집계·다중관측 합성이다.")
    else:
        print("  → 편향장이 유의하다. correct_stack() 으로 제거를 시도할 만하다.")

    if not a.no_save:
        coef, diag = results["radial"]
        print(f"\n저장: {save(date, coef, diag)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
