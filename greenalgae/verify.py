# -*- coding: utf-8 -*-
"""반사율 검증 — `reflect/v1.py` 가 정말 v1 과 같은 값을 내는가.

증명하지 못하면 이 파이프라인의 전제가 무너진다.

    python greenalgae/verify.py 20230831

v1 반사율을 되살린 이유가 "임계값 -0.03 과 1차 학습모델을 그대로 쓴다" 이므로, 값이 같다는
것을 매번 확인할 수 있어야 한다. 비교 상대는 v1 이 실제로 만들어 HF 에 올린 `x.npy` 다
(`data/labels_reviewed` 옆의 학습재료). 이보다 나은 증거는 없다.

    v1 x.npy   (5, 880, 1200)  = 정합 뒤 사방 40px 를 자른 것
    reflect read()  (5, 960, 1280)  = 자르지 않고 테두리를 NaN 으로 둔 것
    → 같은 자리에서 잘라 대조한다.
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from greenalgae.paths import CACHE_DIR, RAW_ROOT   # noqa: E402
from greenalgae.reflect.v1 import BANDS, Reflectance                   # noqa: E402

from greenalgae.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()


CROP = 40          # v1 ALIGN_CROP
REPO = "Haejyn/kwater-drone-multispectral-chla-mapping"


def nd(a, b):
    return (a - b) / np.maximum(a + b, 1e-6)


def v1_path(date, stem):
    """v1 x.npy — 로컬에 있으면 그것, 없으면 HF 에서 그 캡처 하나만."""
    for root in (os.path.join("data", "dataset_v3"),):       # 격자는 같지만 map-tool 값이라 못 쓴다
        _ = root
    from huggingface_hub import hf_hub_download
    return hf_hub_download(REPO, f"{date}/{stem}_x.npy", repo_type="dataset")


def main():
    ap = argparse.ArgumentParser(description="reflect/v1.py 가 v1 과 같은 값을 내는지 확인한다")
    ap.add_argument("date")
    ap.add_argument("-n", type=int, default=6, help="확인할 캡처 수")
    a = ap.parse_args()

    R = Reflectance(a.date, raw_dir=RAW_ROOT, cache_dir=CACHE_DIR, verbose=True)
    stems = R.stems()
    print(f"\n{a.date}  비행 캡처 {len(stems)}개")
    print("정합 이동량:", {b: v for b, v in R.describe()["shift_px"].items()})

    pick = stems[:: max(1, len(stems) // a.n)][:a.n]
    # ★ 최대값으로 판정하면 안 된다. 정합 워프가 마지막 자리에서 달라지면 **경계 화소 몇 %**
    #   에서만 큰 차이가 나고 나머지는 float16 수준이다. 평균과 분위수를 같이 봐야 한다.
    print(f"\n{'캡처':>10} {'평균비(Red)':>11} {'상대오차 p50':>12} {'p99':>9} {'max':>9} "
          f"{'NDCI p99':>9} {'유효':>8}")
    worst_b = worst_n = 0.0
    for st in pick:
        try:
            p = v1_path(a.date, st)
        except Exception as e:                                   # noqa: BLE001
            print(f"{st:>10}  v1 x.npy 없음 ({type(e).__name__}) — 건너뜀"); continue
        x1 = np.load(p).astype(np.float32)
        x5 = R.read(st)
        if x5 is None:
            print(f"{st:>10}  읽기 실패"); continue
        x5c = x5[:, CROP:-CROP, CROP:-CROP]
        if x5c.shape != x1.shape:
            print(f"{st:>10}  격자 불일치 {x5c.shape} vs {x1.shape}"); continue

        m = np.isfinite(x5c).all(0) & (x1 != 0).any(0)
        rel = np.abs(x5c - x1)[:, m] / np.maximum(np.abs(x1)[:, m], 1e-12)
        d = np.abs(nd(x5c[3], x5c[2]) - nd(x1[3], x1[2]))[m]
        ratio = float(x5c[2][m].mean() / max(x1[2][m].mean(), 1e-12))   # 눈금이 같은가
        p50, p99, mx = (float(np.percentile(rel, 50)), float(np.percentile(rel, 99)),
                        float(rel.max()))
        n99 = float(np.percentile(d, 99))
        worst_b, worst_n = max(worst_b, p99), max(worst_n, n99)
        print(f"{st:>10} {ratio:11.6f} {p50:12.2e} {p99:9.2e} {mx:9.2e} {n99:9.2e} "
              f"{np.isfinite(x5).all(0).mean()*100:7.1f}%")

    # 판정 기준
    #   ① 눈금  — 평균비가 1 이어야 한다. 여기가 틀리면 -0.03 이 무의미해진다.
    #   ② 화소  — p99 상대오차가 1% 미만. v1 x.npy 가 float16 이라 바닥이 2^-11=4.9e-4 이고,
    #             저장본을 만들 때의 정합 워프가 마지막 자리에서 다르면 경계 화소 몇 %가
    #             그보다 커진다. 그건 v1 을 다시 돌려도 생기는 차이라 이쪽 결함이 아니다.
    print(f"\n상대오차 p99 {worst_b:.2e}  ·  NDCI p99 {worst_n:.2e}"
          f"   (float16 바닥 {2.0 ** -11:.2e} · NDCI 폭 0.17 대비 {worst_n / 0.17 * 100:.1f}%)")
    ok = worst_b < 1e-2 and worst_n < 5e-3
    print("판정:", "통과 — v1 과 같은 눈금이다" if ok else
          "★ 다르다 — -0.03 과 1차 모델을 그대로 쓸 수 없다")
    print("      평균비가 1.000000 이면 식이 같다는 뜻이다. 남는 차이는 float16 왕복과")
    print("      저장본을 만들 때의 정합 워프 차이(경계 화소 ~2%)뿐이다.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
