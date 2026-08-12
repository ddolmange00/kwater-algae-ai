# -*- coding: utf-8 -*-
"""다중관측 합성 — 표면반사에 대한 유일하게 효과가 확인된 대응.

왜 합성인가 (viewfield.py 의 음성 결과 뒤)
    · 프레임 고정 편향장 가설 기각: 2D 3차 편향장이 Red 0.4% · RedEdge 0.3% 만 설명.
      → 마스킹·평판보정으로는 못 잡는다.
    · 시간 의존성 확인: 촬영 간격 5초 상관 0.56 → 15초 0.34 로 단조 감소.
    · 센서 잡음은 Red 19% · RedEdge 23% 만 설명(그마저 상한값).
    ⇒ 남는 원인은 **관측 시점마다 수면 상태가 실제로 다르다**는 것. 파면이 움직이고
      표면반사 패턴이 통째로 바뀐다. 어떤 프레임별 보정으로도 제거할 수 없다.
      대신 **여러 관측의 중앙값**을 취하면 파면 상태가 서로 상쇄된다.

한 지점은 보통 3~5장에 찍힌다(높은 중복률). 그걸 쓰지 않고 낱장만 보는 게 현재 손실이다.

검증 방식 — split-half
    같은 지점을 보는 프레임들을 **겹치지 않는 두 묶음**으로 나눠 각각 합성하고 비교한다.
    묶음이 서로 독립이므로 상관이 곧 합성 결과의 재현성이다. 낱장 대비 얼마나 오르는지가
    합성의 실효다. (같은 프레임을 공유하면 상관이 부풀려져 의미가 없다.)

사용:
    python v2/glint/composite.py data/raw_kwater/daecheong_hoenam_2022/20220812
"""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from radiometry import (BANDS, find_captures, load_c_band, nearest_c_band,   # noqa: E402
                        ndci, reflectance_stack)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "validate"))
from repeatability import (GSD, SCALES, block_mean, flight_captures,          # noqa: E402
                           register, to8)


def warp_stack(stack, valid, H, shape):
    """스택 전체를 기준 프레임 좌표계로."""
    h, w = shape
    out = np.stack([cv2.warpPerspective(stack[i], H, (w, h)) for i in range(stack.shape[0])])
    v = cv2.warpPerspective(valid.astype(np.uint8), H, (w, h)).astype(bool)
    cover = cv2.warpPerspective(np.ones(stack.shape[1:], np.float32), H, (w, h)) > 0.999
    return out, v & cover


def gather(date_dir, ref_cid, neighbours, C_band, sift=None, min_inliers=50):
    """ref 좌표계로 이웃 프레임들을 모은다 → [(stack, valid), ...] (ref 자신 포함)."""
    caps = find_captures(date_dir)
    sift = sift or cv2.SIFT_create(nfeatures=10000)
    sr, vr = reflectance_stack(caps[ref_cid], C_band)
    gi = BANDS.index("Green")
    ref8 = to8(sr[gi])
    obs = [(sr, vr)]
    for cid in neighbours:
        if cid == ref_cid or cid not in caps:
            continue
        try:
            s, v = reflectance_stack(caps[cid], C_band)
        except Exception:
            continue
        H, inl = register(to8(s[gi]), ref8, sift, min_inliers=min_inliers)
        if H is None:
            continue
        obs.append(warp_stack(s, v, H, sr.shape[1:]))
    return obs


def median_composite(obs, min_obs=2):
    """관측 목록 → 중앙값 합성 (밴드별). 관측 수가 부족한 화소는 무효."""
    if not obs:
        return None, None
    arr = np.stack([o[0] for o in obs])                    # (K, 5, H, W)
    msk = np.stack([o[1] for o in obs])                    # (K, H, W)
    a = np.where(msk[:, None, :, :], arr, np.nan)
    n = msk.sum(axis=0)
    enough = n >= min_obs
    # 관측이 하나도 없는 화소는 nanmedian 이 경고를 내므로 미리 뺀다 (어차피 무효 처리된다)
    with np.errstate(all="ignore"):
        med = np.nanmedian(np.where(enough[None, None, :, :], a, 0.0),
                           axis=0).astype(np.float32)
    return med, enough & np.all(np.isfinite(med), axis=0)


def split_half_test(date_dir, C_band=None, window=6, max_refs=8, nir_max=0.12,
                    scales=SCALES, verbose=True):
    """합성 결과의 재현성을 split-half 로 측정. 낱장 대비 개선폭을 낸다."""
    date = os.path.basename(os.path.normpath(date_dir))
    if C_band is None:
        C_band = load_c_band(date) or nearest_c_band(date)[0]
        if C_band is None:
            raise SystemExit(f"C_band 없음 — python v2/radiometry/panel.py {date_dir}")

    caps = find_captures(date_dir)
    flight = [c for c in flight_captures(date_dir) if c in caps]
    refs = [flight[i] for i in
            np.linspace(window, len(flight) - window - 1, max_refs * 3).astype(int)]
    refs = sorted(set(refs))

    sift = cv2.SIFT_create(nfeatures=10000)
    accS = {s: [[], []] for s in scales}      # 낱장 vs 낱장
    accC = {s: [[], []] for s in scales}      # 합성 vs 합성
    done = 0
    for ref in refs:
        if done >= max_refs:
            break
        i = flight.index(ref)
        lo, hi = max(0, i - window), min(len(flight), i + window + 1)
        nb = [c for c in flight[lo:hi] if c != ref]
        odd, even = nb[0::2], nb[1::2]
        if len(odd) < 2 or len(even) < 2:
            continue
        try:
            oa = gather(date_dir, ref, odd, C_band, sift)
            ob = gather(date_dir, ref, even, C_band, sift)
        except Exception:
            continue
        # ref 자신은 양쪽에 들어가므로 제거 — 두 묶음을 완전히 독립으로 만든다
        oa, ob = oa[1:], ob[1:]
        if len(oa) < 2 or len(ob) < 2:
            continue
        ca, va = median_composite(oa)
        cb, vb = median_composite(ob)
        if ca is None or cb is None:
            continue

        ni, gi = BANDS.index("NIR"), BANDS.index("Green")
        water = (va & vb & (ca[ni] < nir_max) & (cb[ni] < nir_max)
                 & (ca[gi] > ca[ni]) & (cb[gi] > cb[ni]))
        if water.sum() < 20000:
            continue

        ia, ib = ndci(ca), ndci(cb)
        # 같은 조건의 '낱장 vs 낱장' 기준선: 각 묶음의 첫 관측끼리
        sa, sb = ndci(oa[0][0]), ndci(ob[0][0])
        wsingle = water & oa[0][1] & ob[0][1]

        for tag, (A0, B0, M) in (("single", (sa, sb, wsingle)), ("comp", (ia, ib, water))):
            acc = accS if tag == "single" else accC
            m0 = M & np.isfinite(A0) & np.isfinite(B0)
            for s in scales:
                A, B = block_mean(A0, s, m0), block_mean(B0, s, m0)
                k = np.isfinite(A) & np.isfinite(B)
                idx = np.flatnonzero(k.ravel())
                if idx.size > 20000:
                    idx = idx[np.linspace(0, idx.size - 1, 20000).astype(int)]
                acc[s][0].append(np.asarray(A).ravel()[idx])
                acc[s][1].append(np.asarray(B).ravel()[idx])
        done += 1
        if verbose:
            print(f"    [기준 {ref}] 관측 {len(oa)}+{len(ob)}장 · 물 {int(water.sum()):7d}px")

    if done == 0:
        raise SystemExit("합성 가능한 기준 프레임이 없다 — window 를 키워볼 것")

    def stats(acc):
        out = {}
        for s in scales:
            a = np.concatenate(acc[s][0]).astype(np.float64)
            b = np.concatenate(acc[s][1]).astype(np.float64)
            k = np.isfinite(a) & np.isfinite(b) & (np.abs(a) < 1) & (np.abs(b) < 1)
            a, b = a[k], b[k]
            if a.size < 100:
                out[s] = None
                continue
            out[s] = dict(n=int(a.size), corr=float(np.corrcoef(a, b)[0, 1]),
                          sd=float((b - a).std()),
                          spread=float(np.concatenate([a, b]).std()))
        return out

    return stats(accS), stats(accC), done


def main():
    import argparse
    ap = argparse.ArgumentParser(description="다중관측 중앙값 합성 효과 검증")
    ap.add_argument("date_dir")
    ap.add_argument("--window", type=int, default=6, help="기준 프레임 앞뒤 몇 장까지 모을지")
    ap.add_argument("--refs", type=int, default=8, help="기준 프레임 수")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    print(f"[{os.path.basename(os.path.normpath(a.date_dir))}] split-half 합성 검증"
          f" (window ±{a.window})")
    S, Cc, n = split_half_test(a.date_dir, window=a.window, max_refs=a.refs)

    print(f"\n{'='*90}")
    print(f"NDCI 재현성 — 낱장 vs 중앙값 합성 (기준 프레임 {n}개, 서로 독립인 두 묶음)")
    print(f"{'='*90}")
    print(f"{'블록':>5s} {'지상':>8s} | {'낱장 상관':>10s} {'낱장 차이SD':>12s} | "
          f"{'합성 상관':>10s} {'합성 차이SD':>12s} | {'개선':>8s}")
    for s in SCALES:
        s1, s2 = S.get(s), Cc.get(s)
        if not s1 or not s2:
            continue
        print(f"{s:5d} {s*GSD:7.1f}m | {s1['corr']:10.3f} {s1['sd']:12.4f} | "
              f"{s2['corr']:10.3f} {s2['sd']:12.4f} | {s2['corr']-s1['corr']:+8.3f}")

    c1 = S.get(1, {}).get("corr", float("nan"))
    c2 = Cc.get(1, {}).get("corr", float("nan"))
    print(f"\n원해상도 상관 {c1:.3f} → {c2:.3f}", end="")
    print("  (목표 0.85)" if c2 < 0.85 else "  ← 목표 달성")
    return 0


if __name__ == "__main__":
    sys.exit(main())
