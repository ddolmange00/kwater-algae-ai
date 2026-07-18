# -*- coding: utf-8 -*-
r"""build_dataset.py — 팀 전처리(make_algae_labels.py) → 우리 두 화면 라벨러 데이터

  팀원의 검증된 전처리를 '그대로' 돌린 뒤, 결과를 우리 앱(webapp.py)이 읽는
  캡처별 .npy 로 내보낸다. 방사보정·밴드정합·지수 계산은 전부 make_algae_labels.py
  의 함수를 호출한다 — 즉 팀 학습 데이터와 100% 같은 파이프라인이다.

    방사보정  to_reflectance : ρ = (BandSensitivity/게인)·(DN−BlackLevel)/노출 / DLS·1e-5
    밴드정합  estimate_warps : Green 기준 위상상관+ECC, 질감 캡처 중앙값 → 전 캡처 공용, crop 40px
    지수      indices        : NDWI=(G−NIR)/(G+NIR) 물마스크 · NDCI=(RE−R)/(RE+R)  (평활 없음)

  ※ 우리 최상위 tools/ 파이프라인과 다른 점(팀 방식):
      · 방사보정이 BandSensitivity 상대보정 (우리는 패널 DLS 교정)
      · 정합 기준이 Green (우리는 Red)
      · NDCI 나누기 전 밴드 평활을 하지 않는다 (우리는 5×5)
      · 밴드 접미사 _4=NIR, _5=RedEdge

[입력]  data/raw_kwater/.../<date>/{Blue,Green,Red,Rededge,Nir}/*.tif
[출력]  v1/dataset/<date>/IMG_XXXX_x.npy      float16 (5,H,W) 반사율 [B,G,R,RedEdge,NIR]
                          IMG_XXXX_draft.npy  float32 (H,W)   NDCI. 물 아님 = NaN
                          IMG_XXXX_valid.npy  bool    (H,W)
                          _meta.json          붓 기본값 (팀 NDCI 스케일)

사용:
    python v1/build_dataset.py 20220831 20220916
    python v1/build_dataset.py 20220831 --stride 2 --limit 5      # 테스트
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_algae_labels as m   # 팀 전처리 (방사보정·정합·지수) — 그대로 재사용

RAW = os.path.join(os.path.dirname(HERE),
                   "data", "raw_kwater", "daecheong_hoenam_2022")

# K-water greenalgae.tif 로 잰 촬영일별 녹조 강도 (참고용)
ALGAE = {"20220831": (26.3, "보통"), "20220916": (36.3, "심함")}


def build_one(date, out_root, stride, limit):
    date_dir = os.path.join(RAW, date)
    if not os.path.isdir(date_dir):
        print(f"!! 원본 폴더가 없다: {date_dir}")
        return
    out_dir = os.path.join(out_root, date)
    os.makedirs(out_dir, exist_ok=True)

    # 팀 모듈의 폴더 경로만 이 날짜의 절대경로로 덮어쓴다 (동작은 원본 그대로)
    m.FOLDERS = {name: os.path.join(date_dir, folder)
                 for name, folder in {"Blue": "Blue", "Green": "Green", "Red": "Red",
                                      "RedEdge": "Rededge", "NIR": "Nir"}.items()}
    m.ALIGN = True

    print(f"\n{'='*60}\n[{date}]  팀 전처리 → 우리 포맷\n{'='*60}")

    # ① 촬영시각 그룹핑 + 지상 패널 자동 제외
    index = m.build_index()
    captures = sorted(k for k, v in index.items() if len(v) == 5)
    print(f"5밴드 완전 캡처: {len(captures)}개")
    if not captures:
        print("!! 캡처를 못 찾았다."); return

    # ② 밴드 매칭 검사 (메타 BandName ↔ 파일명 끝숫자)
    m.check_bands(index)

    # ③ 정합 워프 추정 (질감 있는 캡처 중앙값 → 전 캡처 공용)
    m.estimate_warps(index, captures)

    if stride > 1:
        captures = captures[::stride]
        print(f"[stride {stride}] → {len(captures)}개 처리")
    if limit:
        captures = captures[:limit]
        print(f"[limit] 앞 {len(captures)}개만")

    # ④ 캡처별: 반사율+정합+crop → 지수 → 우리 포맷 저장
    t0 = time.time()
    ok, pool = 0, []
    for i, img in enumerate(captures, 1):
        try:
            refl = m.load_capture(index, img)    # DN→반사율 + Green기준 정합 + 40px crop
            if refl is None:
                print(f"  [건너뜀] {img}: 밴드/보정 메타 불완전"); continue
            _, water, ndci = m.indices(refl)

            # _x : 반사율 스택 [Blue, Green, Red, RedEdge, NIR] — 우리 셰이더 밴드순서
            stack = np.stack([refl[b] for b in m.BANDS]).astype(np.float32)
            valid = (stack.min(0) > 0) & np.all(np.isfinite(stack), 0)

            # _draft : NDCI. 물 & 유효 화소만, 나머지는 NaN(= 녹조 아님)
            ndci = np.clip(ndci, -1.0, 1.0)
            draft = np.where(water & valid, ndci, np.nan).astype(np.float32)

            base = os.path.join(out_dir, f"IMG_{img.split('_')[-1]}")
            np.save(base + "_x.npy", stack.astype(np.float16))
            np.save(base + "_draft.npy", draft)
            np.save(base + "_valid.npy", valid)

            w = np.isfinite(draft)
            if w.any():
                v = draft[w]
                rng = np.random.RandomState(0)
                pool.append(v[rng.choice(v.size, min(v.size, 20000), replace=False)])
            ok += 1
            if i % 20 == 0 or i == len(captures):
                print(f"  [{i}/{len(captures)}] {img}  물 {100*w.mean():5.1f}%  "
                      f"({time.time()-t0:.0f}s)")
        except Exception as e:
            print(f"  [오류] {img}: {e}")

    if not ok:
        print("!! 처리된 캡처가 없다."); return

    # ⑤ 붓 기본값 — 팀 NDCI 스케일 (히트맵 -0.10~0.30, 후보 임계 0.10)
    allv = np.concatenate(pool) if pool else np.array([0.0], np.float32)
    q = {p: float(np.percentile(allv, p)) for p in (5, 25, 50, 75, 90, 95, 99)}
    meta = {
        "date": date, "captures": ok, "source": "team make_algae_labels.py",
        "method": {
            "radiometric": "BandSensitivity 상대보정 · DLS SpectralIrradiance · GLOBAL_SCALE 1e-5",
            "align": f"Green 기준 위상상관+ECC · crop {m.ALIGN_CROP}px",
            "ndci_smooth": "없음 (팀 방식)",
        },
        "ndci_water": {f"p{p}": q[p] for p in q},
        "brush": {
            "offsets": [0.05, 0.10, 0.15],
            "base_level": q[50],
            "scum_level": q[99],
            # 팀 히트맵 범위(-0.10~0.30)에 맞춘 색범위 · 후보 임계 0.10
            "vmin": 0.0, "vmax": 0.30, "threshold": 0.10,
        },
    }
    json.dump(meta, open(os.path.join(out_dir, "_meta.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    sz = sum(os.path.getsize(os.path.join(out_dir, f)) for f in os.listdir(out_dir))
    print(f"\n[완료] {date}  {ok}캡처  {time.time()-t0:.0f}s  {sz/1e9:.2f}GB → {out_dir}")
    print(f"  NDCI(물)  p50 {q[50]:+.3f}  p90 {q[90]:+.3f}  p99 {q[99]:+.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dates", nargs="+", help="촬영일 (예: 20220831 20220916)")
    ap.add_argument("--out", default=os.path.join(HERE, "dataset"))
    ap.add_argument("--stride", type=int, default=1, help="N장마다 1장 (기본 전체)")
    ap.add_argument("--limit", type=int, default=0, help="테스트: 앞 N개만")
    a = ap.parse_args()
    for d in a.dates:
        build_one(d, a.out, a.stride, a.limit)
    print("\n다음:  cd v1  →  python webapp.py    (또는 라벨링.bat)")


if __name__ == "__main__":
    main()
