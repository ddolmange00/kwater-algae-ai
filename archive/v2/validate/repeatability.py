# -*- coding: utf-8 -*-
"""프레임 간 재현성 — 같은 수면을 다른 각도에서 본 두 캡처의 값이 일치하는가.

실측 Chl-a 가 없는 상태에서 잴 수 있는 **유일한 정밀도 지표**다. 정사영상도 필요 없다.
낱장끼리 직접 정합(SIFT)해 겹침 영역만 비교한다.

측정 원리
    같은 지점의 참값 T 를 두 번 관측해 A = T + e₁, B = T + e₂ (독립 오차, 표준편차 σₑ).
        Var(B − A) = 2σₑ²        Var(A) = σ_T² + σₑ²
        재현분산 = σ_T² / Var(A) = 1 − Var(B−A) / (2·Var(A))
    이 값은 corr(A,B) 와 이론상 같다. 둘이 크게 어긋나면 정합 실패를 의심할 것.

기준선 (20220812 · 보정 없음 · 물 화소 · gap=2 · 16쌍 → validate/baseline_20220812.json)

    블록    지상거리    상관     차이SD    값 SD    재현분산
      1     0.3 m    0.522    0.164    0.166      51%
      8     2.4 m    0.723    0.050    0.067      72%   ← 정점
     64    19.2 m    0.475    0.032    0.032      49%

집계 곡선이 두 가지를 동시에 말한다:
  · 0.3 → 2.4 m 에서 상관이 0.52 → 0.72 로 오른다. 파도·정합 흔들림·센서 잡음 같은
    고주파 성분은 평균으로 지워진다. → **작업 단위를 2~3 m 로 잡는 게 합리적이다.**
  · 2.4 m 를 넘으면 다시 떨어진다. 남은 오차가 공간적으로 완만한 시야각 의존 편향장이라,
    평균이 편향보다 실제 신호를 더 빨리 깎기 때문이다. **집계로는 못 없앤다.**

즉 최적 스케일에서도 분산의 28% 가 엽록소가 아니라 촬영 기하다. 목표는 상관 0.85 이상.

※ 표본을 비행 전 구간에 고르게 펴야 한다. 앞에서부터 채우면 한쪽 구간·한쪽 태양각만
  보게 되어 같은 데이터에서 0.40 이 나온다 (전 구간 표본은 0.52).

사용:
    python v2/validate/repeatability.py data/raw_kwater/daecheong_hoenam_2022/20220812
    python v2/validate/repeatability.py <date_dir> --gap 4 --pairs 20     # 더 가혹한 시야각차
"""
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from radiometry import (BANDS, find_captures, load_c_band, nearest_c_band,   # noqa: E402
                        ndci, reflectance_stack, scan)

SCALES = (1, 2, 4, 8, 16, 32, 64)     # 블록 크기(px). 낱장 GSD 는 대략 0.30 m/px
GSD = 0.30


# ────────────────────────────── 보정안 (글린트 실험용) ──────────────────────────────
def v_none(stack):
    """보정 없음 — 기준선."""
    return stack


def v_sub_nir(stack):
    """NIR 차감 — 흔히 쓰는 방법이지만 여기서는 역효과.

    '물은 NIR 을 다 흡수하므로 NIR 에 남은 건 표면반사뿐'이라는 가정에 기댄다.
    그런데 녹조는 NIR 반사가 높다 → 정확히 관심 있는 곳에서 가정이 깨진다.
    실측: 상관 0.502 → 0.089 로 붕괴. 반례로 남겨둔다.
    """
    return stack - stack[BANDS.index("NIR")][None, :, :]


def v_sub_min(stack):
    """최소 밴드 차감 — 역시 실패(상관 0.443, 차이 SD 는 오히려 증가)."""
    return stack - stack.min(axis=0, keepdims=True)


DEFAULT_VARIANTS = {"보정없음": v_none, "NIR차감": v_sub_nir, "최소밴드차감": v_sub_min}


# ────────────────────────────── 정합 ──────────────────────────────
def to8(a, mask=None):
    """SIFT 입력용 8bit 정규화 (2~98 퍼센타일)."""
    a = np.asarray(a, np.float32)
    v = a[mask] if mask is not None and mask.any() else a[np.isfinite(a)]
    if v.size == 0:
        return np.zeros(a.shape, np.uint8)
    lo, hi = np.percentile(v, 2), np.percentile(v, 98)
    if hi <= lo:
        hi = lo + 1e-6
    return np.clip((a - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)


def register(img_a, img_b, sift=None, ratio=0.72, min_good=60, min_inliers=50):
    """A → B 호모그래피. 실패하면 None.

    낱장끼리 맞추므로 정사영상 대조보다 훨씬 조건이 좋다(같은 센서·같은 시각대·같은 투영).
    다만 수면은 파도가 움직여 특징점이 불안정하다 → 육상 질감이 조금이라도 있어야 붙는다.
    """
    sift = sift or cv2.SIFT_create(nfeatures=10000)
    bf = cv2.BFMatcher()
    k1, d1 = sift.detectAndCompute(img_a, None)
    k2, d2 = sift.detectAndCompute(img_b, None)
    if d1 is None or d2 is None or len(k1) < min_good or len(k2) < min_good:
        return None, 0
    good = [x for x, y in bf.knnMatch(d1, d2, k=2) if x.distance < ratio * y.distance]
    if len(good) < min_good:
        return None, len(good)
    ps = np.float32([k1[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    pd = np.float32([k2[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    H, inl = cv2.findHomography(ps, pd, cv2.RANSAC, 2.0, maxIters=8000, confidence=0.999)
    if H is None or inl is None or inl.sum() < min_inliers:
        return None, int(inl.sum()) if inl is not None else 0
    return H, int(inl.sum())


def block_mean(a, k, m):
    """k×k 블록 평균. 블록 안이 전부 유효할 때만 값, 아니면 NaN."""
    if k == 1:
        return np.where(m, a, np.nan)
    h, w = a.shape
    h2, w2 = (h // k) * k, (w // k) * k
    A = np.where(m, a, 0.0)[:h2, :w2].reshape(h2 // k, k, w2 // k, k)
    M = m[:h2, :w2].reshape(h2 // k, k, w2 // k, k)
    n = M.sum(axis=(1, 3))
    return np.where(n == k * k, A.sum(axis=(1, 3)) / np.maximum(n, 1), np.nan)


# ────────────────────────────── 측정 ──────────────────────────────
def flight_captures(date_dir, min_alt_drop=150.0):
    """비행 중 캡처만 (지상 반사판·저고도 촬영 제외)."""
    metas = scan(date_dir)
    alts = [m["alt"] for m in metas.values() if m.get("alt")]
    if not alts:
        return sorted(metas)
    flight = float(np.median(alts))
    return sorted(cid for cid, m in metas.items()
                  if m.get("alt") and m["alt"] > flight - min_alt_drop and m.usable)


def measure(date_dir, C_band=None, variants=None, index_fn=ndci, gap=2, max_pairs=16,
            nir_max=0.12, scales=SCALES, verbose=True):
    """겹치는 캡처쌍에서 index_fn 의 재현성을 측정한다.

    gap      : 몇 캡처 떨어진 것끼리 비교할지. 클수록 시야각차가 커져 가혹한 시험이 된다.
    nir_max  : 물 판정 상한. 기본 0.12 는 기준선(상관 0.52)과 같은 조건이다.
               ※ 짙은 스컴은 NIR 이 높아 여기서 빠진다. 스컴까지 포함해 보려면 올릴 것.
    반환     : {variant: {scale: stats}} + 쌍 목록
    """
    variants = variants or DEFAULT_VARIANTS
    date = os.path.basename(os.path.normpath(date_dir))
    if C_band is None:
        C_band = load_c_band(date)
        if C_band is None:
            C_band, used = nearest_c_band(date)
            if C_band is None:
                raise SystemExit(f"C_band 없음 — 먼저 실행: python v2/radiometry/panel.py {date_dir}")
            if verbose:
                print(f"  [주의] {date} 계수 없음 → {used} 계수 사용")

    caps = find_captures(date_dir)
    flight = [c for c in flight_captures(date_dir) if c in caps]
    if verbose:
        print(f"  비행 캡처 {len(flight)}개 · gap={gap} · 최대 {max_pairs}쌍")

    sift = cv2.SIFT_create(nfeatures=10000)
    acc = {v: {s: [[], []] for s in scales} for v in variants}
    pairs = []

    # 시도 순서를 비행 전 구간에 고르게 편다. 앞에서부터 순서대로 채우면 max_pairs 를
    # 비행 앞부분에서 다 소진해 한쪽 구간·한쪽 태양각만 표본이 된다 (실제로 상관이 0.4 vs 0.5 로 갈렸다).
    starts = list(range(0, max(1, len(flight) - gap)))
    if len(starts) > max_pairs * 4:
        starts = [starts[int(round(t))] for t in
                  np.linspace(0, len(starts) - 1, max_pairs * 4)]
        starts = sorted(set(starts))

    for i in starts:
        if len(pairs) >= max_pairs:
            break
        ca, cb = flight[i], flight[i + gap]
        try:
            sa, va = reflectance_stack(caps[ca], C_band)
            sb, vb = reflectance_stack(caps[cb], C_band)
        except Exception as e:
            if verbose:
                print(f"    [건너뜀] {ca}-{cb}: {e}")
            continue

        gi = BANDS.index("Green")
        H, inl = register(to8(sa[gi]), to8(sb[gi]), sift)
        if H is None:
            if verbose:
                print(f"    [정합실패] {ca}-{cb} (inlier {inl})")
            continue

        h, w = sb[gi].shape
        # 겹침 영역: A 를 B 좌표계로 보냈을 때 값이 살아있는 곳. 보간 오염 제거로 가장자리 침식.
        ov = cv2.warpPerspective(np.ones((sa.shape[1], sa.shape[2]), np.float32), H, (w, h)) > 0.999
        ov = cv2.erode(ov.astype(np.uint8), np.ones((31, 31), np.uint8)).astype(bool)
        vaw = cv2.warpPerspective(va.astype(np.uint8), H, (w, h)).astype(bool)

        ni, gr = BANDS.index("NIR"), gi
        nir_a = cv2.warpPerspective(sa[ni], H, (w, h))
        grn_a = cv2.warpPerspective(sa[gr], H, (w, h))
        water = (ov & vaw & vb
                 & (sb[ni] < nir_max) & (nir_a < nir_max)
                 & (sb[gr] > sb[ni]) & (grn_a > nir_a))
        if water.sum() < 20000:
            if verbose:
                print(f"    [물 부족] {ca}-{cb} ({int(water.sum())}px)")
            continue

        for name, fn in variants.items():
            ia = cv2.warpPerspective(index_fn(fn(sa)).astype(np.float32), H, (w, h))
            ib = index_fn(fn(sb)).astype(np.float32)
            m0 = water & np.isfinite(ia) & np.isfinite(ib)
            for s in scales:
                A = block_mean(ia, s, m0)
                B = block_mean(ib, s, m0)
                k = np.isfinite(A) & np.isfinite(B)
                idx = np.flatnonzero(k.ravel())
                if idx.size > 20000:
                    idx = idx[np.linspace(0, idx.size - 1, 20000).astype(int)]
                acc[name][s][0].append(np.asarray(A).ravel()[idx])
                acc[name][s][1].append(np.asarray(B).ravel()[idx])

        pairs.append(dict(a=ca, b=cb, inliers=inl, water_px=int(water.sum())))
        if verbose:
            print(f"    [쌍] {ca}-{cb} inlier={inl:4d} 물={int(water.sum()):7d}px")

    if not pairs:
        raise SystemExit("비교 가능한 쌍이 없다 — gap 을 줄이거나 nir_max 를 올려볼 것")

    out = {}
    for name in variants:
        out[name] = {}
        for s in scales:
            a = np.concatenate(acc[name][s][0]).astype(np.float64)
            b = np.concatenate(acc[name][s][1]).astype(np.float64)
            k = np.isfinite(a) & np.isfinite(b) & (np.abs(a) < 1) & (np.abs(b) < 1)
            a, b = a[k], b[k]
            if a.size < 100:
                out[name][s] = None
                continue
            d = b - a
            spread = float(np.concatenate([a, b]).std())
            sd = float(d.std())
            out[name][s] = dict(
                n=int(a.size), corr=float(np.corrcoef(a, b)[0, 1]),
                bias=float(d.mean()), sd=sd, spread=spread,
                p95_abs=float(np.percentile(np.abs(d), 95)),
                reproducible=float(max(0.0, 1 - sd ** 2 / (2 * spread ** 2))),
            )
    return out, pairs


def report(results, pairs, scales=SCALES):
    base = next(iter(results))
    print(f"\n{'='*94}")
    print(f"프레임 간 재현성 — {len(pairs)}쌍, 같은 수면 다른 시점")
    print(f"{'='*94}")
    print(f"{'블록':>5s} {'지상':>8s} {'N':>8s} {'상관':>7s} {'차이SD':>9s} "
          f"{'값 SD':>9s} {'bias':>9s} {'재현분산':>9s}")
    for s in scales:
        r = results[base].get(s)
        if not r:
            continue
        print(f"{s:5d} {s*GSD:7.1f}m {r['n']:8d} {r['corr']:7.3f} {r['sd']:9.4f} "
              f"{r['spread']:9.4f} {r['bias']:+9.4f} {r['reproducible']*100:8.0f}%")

    if len(results) > 1:
        print(f"\n{'='*94}")
        print("표면반사 보정안 비교 (1px 기준) — 상관이 오르는 쪽이 옳다")
        print(f"{'='*94}")
        print(f"{'보정':16s} {'N':>9s} {'상관':>7s} {'차이SD':>9s} {'값 SD':>9s} {'재현분산':>9s}")
        for name, r in results.items():
            v = r.get(1)
            if not v:
                print(f"{name:16s} {'—':>9s}")
                continue
            print(f"{name:16s} {v['n']:9d} {v['corr']:7.3f} {v['sd']:9.4f} "
                  f"{v['spread']:9.4f} {v['reproducible']*100:8.0f}%")

    c = results[base].get(1, {}).get("corr", float("nan"))
    print(f"\n판정: 상관 {c:.3f} — ", end="")
    if c >= 0.85:
        print("목표(0.85) 달성.")
    elif c >= 0.7:
        print("개선됐으나 목표(0.85) 미달.")
    else:
        print(f"기준선 수준. 공간 패턴의 약 {(1-c)*100:.0f}% 가 촬영 기하에서 온다.")


def main():
    import argparse
    ap = argparse.ArgumentParser(description="프레임 간 재현성 측정")
    ap.add_argument("date_dir")
    ap.add_argument("--gap", type=int, default=2, help="몇 캡처 떨어진 쌍 (클수록 가혹)")
    ap.add_argument("--pairs", type=int, default=16, help="최대 쌍 수")
    ap.add_argument("--nir-max", type=float, default=0.12, help="물 판정 NIR 상한")
    ap.add_argument("--only-baseline", action="store_true", help="보정안 비교 생략 (빠름)")
    ap.add_argument("--out", help="결과 JSON 저장 경로")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    variants = {"보정없음": v_none} if a.only_baseline else DEFAULT_VARIANTS
    print(f"[{os.path.basename(os.path.normpath(a.date_dir))}] 재현성 측정")
    res, pairs = measure(a.date_dir, variants=variants, gap=a.gap,
                         max_pairs=a.pairs, nir_max=a.nir_max)
    report(res, pairs)

    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump({"pairs": pairs,
                       "results": {k: {str(s): v for s, v in d.items()}
                                   for k, d in res.items()}},
                      f, ensure_ascii=False, indent=2)
        print(f"\n저장: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
