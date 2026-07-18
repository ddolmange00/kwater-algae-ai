#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_refl.py — 정합 + 반사율 보정 '전처리 전용' (NDCI/라벨/히트맵 생성 없음)

원본 5밴드 DN 폴더(Blue/ Green/ Red/ Rededge/ Nir/)를 받아서
    ① DN → 반사율 (DLS 조도 보정)
    ② 밴드 정합 (Green 기준 co-registration) + 테두리 crop
까지만 수행하고, 결과를 캡처별 5밴드 반사율 스택 {IMG}_refl.tif 으로 저장한다.

※ make_algae_labels.py 의 '검증된' 전처리 함수(build_index / estimate_warps /
  load_capture)를 그대로 재사용한다. 즉 정합·반사율 결과가 학습에 쓴 데이터와 100% 동일하다.
  따라서 이 파일은 make_algae_labels.py 와 '같은 폴더'에 있어야 한다.

[입력]  파장별 5개 폴더 (Blue/ Green/ Red/ Rededge/ Nir/). 각 폴더에 캡처 .tif 들.
        캡처 그룹핑은 파일번호가 아니라 촬영시각(EXIF)으로 하고, 지상 패널 컷은 자동 제외된다.
[출력]  --out 폴더에 캡처마다 {IMG}_refl.tif  (shape (5,H,W), 채널순서 [B,G,R,RedEdge,NIR])

필요 패키지:  pip install numpy tifffile opencv-python

사용법:
    cd <데이터 폴더>                         # Blue/ Green/ Red/ Rededge/ Nir/ 이 있는 곳
    python <경로>/make_refl.py --check        # (선택) 밴드 매칭 검사만 하고 종료
    python <경로>/make_refl.py --out refl_out  # 전체 처리 → refl_out/*_refl.tif
"""
import os
import sys
import argparse

import numpy as np
import tifffile

# make_algae_labels.py 를 이 스크립트와 같은 폴더에서 임포트 (전처리 함수 재사용)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_algae_labels as m


def main():
    ap = argparse.ArgumentParser(
        description="정합 + 반사율 보정 전처리 전용 (라벨/NDCI 생성 없음)")
    ap.add_argument("--out", default="refl_out",
                    help="출력 폴더 (기본: refl_out)")
    ap.add_argument("--check", action="store_true",
                    help="밴드 매칭 검사만 하고 종료 (본처리 전에 먼저 돌려볼 것)")
    ap.add_argument("--float16", action="store_true",
                    help="반사율 스택을 float16로 저장(용량 절반). 기본은 float32")
    ap.add_argument("--limit", type=int, default=0,
                    help="앞에서 N개 캡처만 처리 (0=전체). 테스트용")
    a = ap.parse_args()

    # 재사용 모듈의 전역 설정만 살짝 덮어쓴다 (전처리 동작 자체는 원본과 동일)
    m.OUT_DIR = a.out
    m.REFL_DTYPE = np.float16 if a.float16 else np.float32

    # ① 폴더 스캔 → 촬영시각 기반 캡처 그룹핑 + 지상 패널 자동 제외
    index = m.build_index()
    if not index:
        print("!! tif를 찾지 못했습니다. Blue/ Green/ Red/ Rededge/ Nir/ 가 있는 "
              "폴더 안에서 실행하세요.")
        return

    captures = sorted(k for k, v in index.items() if len(v) == 5)
    print(f"5밴드 완전 캡처: {len(captures)}개")

    # ② 밴드 매칭 검사 (메타 BandName ↔ 파일명 끝숫자) — 원본과 동일
    m.check_bands(index)
    if a.check:
        print("\n[--check] 검사만 하고 종료. 이상 없으면 --check 없이 다시 실행하세요.")
        return

    # ③ 정합 워프 추정 (질감 있는 캡처들에서 1회 추정 → 전 캡처 공용)
    if m.ALIGN and captures:
        m.estimate_warps(index, captures)

    if a.limit > 0:
        captures = captures[:a.limit]
        print(f"[--limit] 앞 {len(captures)}개만 처리")

    # ④ 캡처별: DN→반사율 + 정합 + crop → _refl.tif 저장
    os.makedirs(a.out, exist_ok=True)
    ok = 0
    for i, img in enumerate(captures, 1):
        try:
            refl = m.load_capture(index, img)   # 반사율 + 정합 + crop 이 전부 여기서 일어남
            if refl is None:
                print(f"  [건너뜀] {img}: 밴드/보정 메타 불완전")
                continue
            # 채널 순서는 BANDS = [Blue, Green, Red, RedEdge, NIR] 고정.
            # predict.py / 학습 로더가 이 순서를 가정한다.
            stack = np.stack([refl[k] for k in m.BANDS]).astype(m.REFL_DTYPE)
            tifffile.imwrite(os.path.join(a.out, f"{img}_refl.tif"), stack)
            ok += 1
            if i % 20 == 0 or i == len(captures):
                print(f"  진행 {i}/{len(captures)}  → {img}_refl.tif "
                      f"shape={stack.shape} dtype={stack.dtype}")
        except Exception as e:
            print(f"  [오류] {img}: {e}")

    print(f"\n[완료] {ok}/{len(captures)} 캡처 → {a.out}/*_refl.tif")
    print(f"  채널 순서: {m.BANDS}")
    print("  ※ 반사율은 DLS 상대반사율이라 일부 밴드(특히 NIR)가 1.0을 넘을 수 있음 — 정상.")


if __name__ == "__main__":
    main()
