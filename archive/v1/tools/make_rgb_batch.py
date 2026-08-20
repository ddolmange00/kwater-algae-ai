# -*- coding: utf-8 -*-
r"""한 촬영일의 모든 캡처를 자연색 RGB PNG 로 일괄 합성.

    python v1/tools/make_rgb_batch.py 20220812 --out dataset/rgb

offset 은 팀 검증 파이프라인(v1/tools/make_algae_labels.py)을 그대로 재사용해 두 층 모두 처리한다:
  ① 캡처 매칭 offset — 밴드 간 파일번호 어긋남 → 촬영시각 그룹핑 (build_index)
                        + 지상 패널/잔여 프레임 자동 제외 (drop_panels)
  ② 밴드 정합 offset — 렌즈별 물리적 어긋남 → Green 기준 위상상관+ECC 워프 + 40px crop
                        (estimate_warps / apply_warps)
그 뒤 make_rgb(그레이월드 WB + 공통 스트레치)로 자연색 합성한다.

출력  <out>/<date>/IMG_XXXX_rgb.png
"""
import argparse
import os
import sys
import time

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_algae_labels as m   # 팀 전처리 (매칭·정합·RGB) 그대로 재사용

# 원본 데이터 기본 경로. --raw 로 덮어쓸 수 있다.
#   v1/tools/ 로 옮겨졌으므로 두 단계 위가 저장소 루트다. raw 가 data/ 로 이사 중이라
#   있는 쪽을 쓴다 (preprocess.py·mosaic.py 와 같은 규칙).
ROOT = os.path.dirname(os.path.dirname(HERE))
# raw 이사가 끝나 data/raw_kwater/daecheong_hoenam_2022/<촬영일> 에 있다. 옛 위치도 남겨 둔다.
DEFAULT_RAW = next((c for c in (os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022"),
                                os.path.join(ROOT, "data"),
                                os.path.join(ROOT, "(대청회남) 2022년 다중분광영상"))
                    if os.path.isdir(c)), os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022"))


def _keep_by_modal_date(index, groups, nums):
    """drop_panels 대체 — '가장 큰 시간덩어리'가 아니라 '최빈 촬영일'로 거른다.

    팀의 drop_panels 는 비행이 2구간(예: 20220812 는 07:31 79장 + 07:45 140장)으로 갈리면
    작은 구간을 패널로 오인해 버린다. 하지만 두 구간 모두 고도 ~500m 의 실제 비행이다.
    여기서는 촬영일이 최빈값과 같은 캡처만 남긴다 → 폴더에 섞인 잔여 프레임
    (20220812 의 경우 2019:07:22 낙동강 3장)만 빠지고, 그날 비행은 전부 유지된다.
    RGB 합성엔 지상 패널 프레임도 무해하므로 따로 거르지 않는다.
    """
    from collections import Counter

    def date_of(key):
        return key.split(" ")[0].split(".")[0] if ":" in key else None

    dates = {}
    for key in groups:
        num = nums[key]
        name = num.get(m.ALIGN_REF) or sorted(num.values())[0]
        if name in index:
            dates[name] = date_of(key)
    known = [d for d in dates.values() if d]
    if not known:
        return index
    modal = Counter(known).most_common(1)[0][0]
    dropped = [n for n, d in dates.items() if d != modal]
    for n in dropped:
        index.pop(n, None)
    if dropped:
        print(f"[날짜필터] 최빈 촬영일 {modal} {len(index)}개 유지 · "
              f"다른 날짜 {len(dropped)}개 제외 {sorted(dropped)[:5]}"
              f"{'...' if len(dropped) > 5 else ''}")
    return index


def build_date(date, raw, out_root, stride, limit):
    date_dir = os.path.join(raw, date)
    if not os.path.isdir(date_dir):
        print(f"!! 촬영일 폴더가 없다: {date_dir}")
        return
    out_dir = os.path.join(out_root, date)
    os.makedirs(out_dir, exist_ok=True)

    # 팀 모듈의 밴드 폴더 경로만 이 날짜 절대경로로 덮어쓴다 (동작은 원본 그대로)
    m.FOLDERS = {name: os.path.join(date_dir, folder) for name, folder in
                 {"Blue": "Blue", "Green": "Green", "Red": "Red",
                  "RedEdge": "Rededge", "NIR": "Nir"}.items()}
    m.ALIGN = True

    print(f"\n{'='*60}\n[{date}]  자연색 RGB 일괄 합성\n{'='*60}")

    # 팀의 drop_panels(큰 시간덩어리만 남김)를 날짜 필터로 교체 — 비행 2구간을 모두 유지한다
    m.drop_panels = _keep_by_modal_date

    # ① 촬영시각 그룹핑 (offset 층 1: 밴드 간 파일번호 어긋남 → 시각 매칭) + 잔여날짜 제외
    index = m.build_index()
    captures = sorted(k for k, v in index.items() if len(v) == 5)
    print(f"5밴드 완전 캡처: {len(captures)}개")
    if not captures:
        print("!! 5밴드 매칭 캡처가 없다. 밴드 폴더/파일명을 확인할 것.")
        return

    # ② 밴드 정합 워프 추정 (offset 층 2 — 질감 있는 캡처에서 구해 전 캡처 공용)
    m.estimate_warps(index, captures)

    if stride > 1:
        captures = captures[::stride]
        print(f"[stride {stride}] → {len(captures)}개 처리")
    if limit:
        captures = captures[:limit]
        print(f"[limit] 앞 {len(captures)}개만")

    # ③ 캡처별: DN→반사율 + 정합·crop → 그레이월드 WB RGB → PNG
    t0, ok = time.time(), 0
    for i, img in enumerate(captures, 1):
        try:
            refl = m.load_capture(index, img)   # 반사율 + apply_warps(정합·crop)
            if refl is None:
                print(f"  [건너뜀] {img}: 밴드/보정 메타 불완전")
                continue
            rgb8 = m.make_rgb(refl)
            Image.fromarray(rgb8).save(os.path.join(out_dir, f"IMG_{img.split('_')[-1]}_rgb.png"))
            ok += 1
            if i % 20 == 0 or i == len(captures):
                print(f"  [{i}/{len(captures)}] {img}  ({time.time()-t0:.0f}s)")
        except Exception as e:
            print(f"  [오류] {img}: {e}")

    sz = sum(os.path.getsize(os.path.join(out_dir, f)) for f in os.listdir(out_dir))
    print(f"\n[완료] {date}  {ok}장  {time.time()-t0:.0f}s  {sz/1e6:.0f}MB → {out_dir}")


def main():
    ap = argparse.ArgumentParser(description="촬영일 전체 캡처 → 자연색 RGB PNG (offset 보정)")
    ap.add_argument("dates", nargs="+", help="촬영일 (예: 20220812)")
    ap.add_argument("--raw", default=DEFAULT_RAW, help="원본 촬영일 폴더들이 있는 경로")
    ap.add_argument("--out", default="dataset/rgb", help="출력 루트 (기본 dataset/rgb)")
    ap.add_argument("--stride", type=int, default=1, help="N장마다 1장")
    ap.add_argument("--limit", type=int, default=0, help="테스트: 앞 N개만")
    a = ap.parse_args()
    for d in a.dates:
        build_date(d, a.raw, a.out, a.stride, a.limit)


if __name__ == "__main__":
    main()
