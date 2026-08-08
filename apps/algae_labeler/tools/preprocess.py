# -*- coding: utf-8 -*-
r"""전처리 (v1 팀 방식으로 통일) — raw 5밴드 TIFF → 라벨링/학습 재료.

    python tools/preprocess.py 20220831 --out ./dataset --stride 4

방사보정·밴드정합·지수는 전부 `tools/make_algae_labels.py`(팀 검증 전처리)의 함수를
그대로 호출한다 → 팀 학습 데이터와 100% 같은 파이프라인이다.

    방사보정  to_reflectance : ρ = (BandSensitivity/게인)·(DN−BlackLevel)/노출 / DLS · 1e-5
    밴드정합  estimate_warps : Green 기준 위상상관+ECC, 질감 캡처 중앙값 → 전 캡처 공용, crop 40px
    지수      indices        : NDWI=(G−NIR)/(G+NIR) 물마스크 · NDCI=(RE−R)/(RE+R)  (평활 없음)

출력  <out>/<date>/IMG_XXXX_x.npy       float16 (5,H,W)  반사율 [Blue,Green,Red,RedEdge,NIR]
                   IMG_XXXX_draft.npy   float32 (H,W)    NDCI. 물 아님 = NaN
                   IMG_XXXX_valid.npy   bool    (H,W)    유효 화소 (정합 crop·무효 제외)
      <out>/<date>/_meta.json           붓 기본값 · 방식 기록

라벨링 앱(tools/webapp.py)과 학습(greenalgae/)은 이 포맷만 읽는다.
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
from algae_dates import ALGAE   # 촬영일별 녹조 강도 (24일 전수, 실측)

# 프로젝트 루트 = tools/ → algae_labeler/ → apps/ → <루트>
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

# 원본 촬영일 폴더가 있는 곳. --raw 로 덮어쓸 수 있다.
DEFAULT_RAW = os.environ.get("ALGAE_FRAMES") or os.path.join(PROJ, "data", "01_raw")
# 전처리 결과가 쌓이는 곳. --out 으로 덮어쓸 수 있다.
DEFAULT_OUT = os.path.join(PROJ, "data", "02_interim")


def build_one(date, raw, out_root, stride, limit, progress=None):
    """progress(stage, done, total, msg) — 웹앱 진행률 표시용 콜백 (없으면 콘솔만)."""
    def report(stage, done=0, total=0, msg=""):
        if progress:
            try:
                progress(stage, done, total, msg)
            except Exception:
                pass

    date_dir = os.path.join(raw, date)
    if not os.path.isdir(date_dir):
        print(f"!! 촬영일 폴더가 없다: {date_dir}")
        report("error", 0, 0, f"촬영일 폴더가 없다: {date_dir}")
        return
    out_dir = os.path.join(out_root, date)
    os.makedirs(out_dir, exist_ok=True)

    # 팀 모듈의 밴드 폴더 경로만 이 날짜의 절대경로로 덮어쓴다 (전처리 동작은 원본 그대로)
    m.FOLDERS = {name: os.path.join(date_dir, folder)
                 for name, folder in {"Blue": "Blue", "Green": "Green", "Red": "Red",
                                      "RedEdge": "Rededge", "NIR": "Nir"}.items()}
    m.ALIGN = True

    pct, tag = ALGAE.get(date, (float("nan"), "?"))
    print(f"\n{'='*60}\n[{date}]  v1 방식 방사보정 전처리   (녹조 {pct}% {tag})\n{'='*60}")

    # ① 촬영시각 그룹핑 + 지상 패널 자동 제외 (파일번호 아님 — DATA.md ⑤)
    report("index", 0, 0, "촬영시각으로 5밴드 묶는 중… (원본 EXIF 읽기)")
    index = m.build_index()
    captures = sorted(k for k, v in index.items() if len(v) == 5)
    print(f"5밴드 완전 캡처: {len(captures)}개")
    if not captures:
        print("!! 5밴드가 매칭된 캡처가 없다. 밴드 폴더/파일명을 확인할 것.")
        report("error", 0, 0, "5밴드가 매칭된 캡처가 없다. 밴드 폴더/파일명을 확인할 것.")
        return

    # ② 밴드 매칭 검사 (메타 BandName ↔ 파일명 끝숫자)
    m.check_bands(index)

    # ③ 정합 워프 추정 (질감 있는 캡처 중앙값 → 전 캡처 공용)
    report("align", 0, 0, f"밴드 정합(렌즈 오프셋) 계산 중… · 캡처 {len(captures)}개")
    m.estimate_warps(index, captures)

    if stride > 1:
        captures = captures[::stride]
        print(f"[stride {stride}] → {len(captures)}개 처리 (프레임 중첩 70~80%)")
    if limit:
        captures = captures[:limit]
        print(f"[limit] 앞 {len(captures)}개만")

    # ④ 캡처별: DN→반사율 + Green기준 정합 + 40px crop → 지수 → 우리 포맷 저장
    t0 = time.time()
    ok, pool = 0, []
    for i, img in enumerate(captures, 1):
        try:
            refl = m.load_capture(index, img)
            if refl is None:
                print(f"  [건너뜀] {img}: 밴드/보정 메타 불완전")
                continue
            _, water, ndci = m.indices(refl)

            # _x : 반사율 스택 [Blue, Green, Red, RedEdge, NIR] — 셰이더/학습 밴드순서
            stack = np.stack([refl[b] for b in m.BANDS]).astype(np.float32)
            valid = (stack.min(0) > 0) & np.all(np.isfinite(stack), 0)

            # float16(최대 65504) 저장이라 값이 크면 조용히 inf 가 된다.
            # 실제로 20230814·20230816 이 메타 이상으로 1e10 규모가 나와 전 화소가 inf 였고,
            # valid 는 float32 기준이라 True 로 남아 "정상처럼 보이는 깨진 데이터"가 됐다.
            # 조용히 넘기지 말고 여기서 잡는다 (메타 보정은 make_algae_labels._fix_sens).
            if valid.any() and not np.isfinite(stack.astype(np.float16))[:, valid].all():
                mx = float(stack[:, valid].max())
                print(f"  [건너뜀] {img}: 반사율이 float16 범위를 넘는다 (최대 {mx:.4g}). "
                      f"메타(BandSensitivity·SpectralIrradiance) 확인 필요")
                continue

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
            report("capture", i, len(captures), f"{img} 처리 중")
            if i % 20 == 0 or i == len(captures):
                print(f"  [{i}/{len(captures)}] {img}  물 {100*w.mean():5.1f}%  "
                      f"({time.time()-t0:.0f}s)")
        except Exception as e:
            print(f"  [오류] {img}: {e}")
            report("capture", i, len(captures), f"{img} 건너뜀 ({e})")

    if not ok:
        print("!! 처리된 캡처가 없다.")
        report("error", 0, 0, "처리된 캡처가 없다 (보정 메타 확인 필요)")
        return

    # ⑤ 붓 기본값
    allv = np.concatenate(pool) if pool else np.array([0.0], np.float32)
    q = {p: float(np.percentile(allv, p)) for p in (5, 25, 50, 75, 90, 95, 99)}

    # 임계 기본값 = 그 촬영일 물 화소 NDCI 의 p90 (상위 10% 가 후보로 시작).
    #
    # 구 버전은 0.10 고정이었는데, 프레임 NDCI 의 기준선이 촬영일마다 크게 움직인다
    # (실측: 20230814 는 p90 = -0.049, 20220831 은 p90 = +0.148).
    # 고정 임계면 어떤 날은 자동판정이 거의 안 뜨고 어떤 날은 물 전체가 초록이 된다.
    # p90 에서 시작하면 어느 날이든 "상위 10% 가 후보" 로 출발하고,
    # 화면을 보며 슬라이더로 조절한 값은 _meta.json 에 촬영일별로 저장된다.
    #
    # 히트맵 표시 범위도 그 날 분포에 맞춘다 (구 버전은 0~0.30 고정).
    thr0 = round(q[90], 4)
    vmin, vmax = round(q[50], 4), round(max(q[99], q[90] + 0.05), 4)
    meta = {
        "date": date, "captures": ok, "source": "tools/make_algae_labels.py (v1 팀 방식)",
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
            "vmin": vmin, "vmax": vmax, "threshold": thr0,
        },
    }
    json.dump(meta, open(os.path.join(out_dir, "_meta.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    sz = sum(os.path.getsize(os.path.join(out_dir, f)) for f in os.listdir(out_dir))
    print(f"\n[완료] {date}  {ok}캡처  {time.time()-t0:.0f}s  {sz/1e9:.2f}GB → {out_dir}")
    print(f"  NDCI(물)  p50 {q[50]:+.3f}  p90 {q[90]:+.3f}  p99 {q[99]:+.3f}")
    print(f"  임계 기본값 {thr0:+.4f} (그 날 p90) · 히트맵 {vmin:+.3f}~{vmax:+.3f}")
    print(f"다음:  python tools/webapp.py --root {out_root}")
    report("done", ok, ok, f"완료 · {ok}캡처 · {sz/1e9:.2f}GB")


def main():
    ap = argparse.ArgumentParser(description="raw 5밴드 TIFF → 라벨링/학습 재료 (v1 팀 방식)")
    ap.add_argument("dates", nargs="+", help="촬영일 (예: 20220831 20220916)")
    ap.add_argument("--raw", default=DEFAULT_RAW, help="원본 촬영일 폴더들이 있는 경로")
    ap.add_argument("--out", default=DEFAULT_OUT, help="출력 루트 (기본 data/02_interim)")
    ap.add_argument("--stride", type=int, default=1, help="N장마다 1장. 프레임 중첩 70~80%라 3~4 권장")
    ap.add_argument("--limit", type=int, default=0, help="테스트: 앞 N개만")
    a = ap.parse_args()
    for d in a.dates:
        build_one(d, a.raw, a.out, a.stride, a.limit)


if __name__ == "__main__":
    main()
