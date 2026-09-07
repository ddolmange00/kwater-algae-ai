# -*- coding: utf-8 -*-
r"""전처리 (v1 팀 방식으로 통일) — raw 5밴드 TIFF → 라벨링/학습 재료.

    python greenalgae/learn/preprocess.py 20220831 --out ./dataset

방사보정·밴드정합·지수는 전부 `greenalgae/learn/make_algae_labels.py`(팀 검증 전처리)의 함수를
그대로 호출한다 → 팀 학습 데이터와 100% 같은 파이프라인이다.

    방사보정  to_reflectance : ρ = (BandSensitivity/게인)·(DN−BlackLevel)/노출 / DLS · 1e-5
    밴드정합  estimate_warps : Green 기준 위상상관+ECC, 질감 캡처 중앙값 → 전 캡처 공용, crop 40px
    지수      indices        : NDWI=(G−NIR)/(G+NIR) 물마스크 · NDCI=(RE−R)/(RE+R)  (평활 없음)

출력  <out>/<date>/IMG_XXXX_x.npy       float16 (5,H,W)  반사율 [Blue,Green,Red,RedEdge,NIR]
                   IMG_XXXX_draft.npy   float32 (H,W)    NDCI. 물 아님 = NaN
                   IMG_XXXX_valid.npy   bool    (H,W)    유효 화소 (정합 crop·무효 제외)
      <out>/<date>/_meta.json           붓 기본값 · 방식 기록

라벨링 앱(greenalgae/learn/webapp.py)과 학습(greenalgae/learn/)은 이 포맷만 읽는다.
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

# 원본 데이터 기본 경로 (저장소 루트의 촬영일 폴더). --raw 로 덮어쓸 수 있다.
#   greenalgae/learn/ 로 옮겨졌으므로 두 단계 위가 루트다. raw 가 data/ 로 이사 중이라 있는 쪽을 쓴다.
ROOT = os.path.dirname(os.path.dirname(HERE))
# raw 이사가 끝나 data/raw_kwater/daecheong_hoenam_2022/<촬영일> 에 있다. 옛 위치도 남겨 둔다.
DEFAULT_RAW = next((c for c in (os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022"),
                                os.path.join(ROOT, "data"),
                                os.path.join(ROOT, "(대청회남) 2022년 다중분광영상"))
                    if os.path.isdir(c)), os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022"))

# 데이터셋 전체가 쓰는 NDCI 임계값. 새 촬영일의 _meta.json 에 이 값이 박힌다.
#
# ★ 여기를 팀 기본값(+0.10)으로 두면 안 된다. 라벨은 (x, edit, 임계값)으로 결정되는데,
#   메타에 +0.10 이 적혀 있으면 편집기가 +0.10 으로 열리고, 그 상태로 한 캡처만 저장해도
#   그 날짜 라벨이 통째로 +0.10 기준으로 되돌아간다. 오류도 경고도 없이 조용히 어긋난다.
#   실제로 20220920 이 이렇게 0.02 로 틀어진 적이 있다.
NDCI_THRESH = -0.03

# 촬영일별 녹조 강도 (참고용 · K-water greenalgae.tif 기준)
ALGAE = {
    "20220920": (37.8, "심함"), "20220916": (36.3, "심함"), "20220831": (26.3, "보통"),
    "20221013": (12.0, "보통"), "20221011": (11.3, "보통"), "20221015": (10.1, "보통"),
    "20221019": (8.9, "약함"), "20221005": (5.7, "약함"), "20220819": (2.0, "약함"),
    "20221021": (0.7, "없음"), "20220812": (0.3, "없음"), "20221017": (0.1, "없음"),
}


def build_one(date, raw, out_root, limit=0, progress=None):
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

    # ①-2 지상 캡처(교정 반사판·이착륙) 제외 — **고도로** 거른다.
    #
    # 반사판은 비행 전후에 땅에서 찍는다. 회색 판이라 NDWI 물마스크를 98 % 통과해
    # 판 표면이 통째로 녹조로 라벨링된다 (make_algae_labels.py:49 경고).
    #
    # 예전에는 촬영시각 공백 120 s 로 「가장 긴 덩어리만」 남겨 함께 걸렸는데, 그 규칙이
    # 정상 비행까지 잘라내서 폐기됐다 (20220812 에서 비행 79장이 사라졌다). 폐기 뒤로는
    # 아무도 안 걸렀다 — 실측 2026-09-07: 촬영일 24 일 **전부**에 지상 캡처가 4~5 장씩,
    # 합계 104 장이 그대로 학습셋에 들어가고 있었다 (고도 17.7~52.5 m).
    #
    # 굽기 쪽(capture.list_flight_frames)이 쓰는 것과 같은 잣대로 거른다 — 고도 하나면
    # 시간 공백을 추측할 필요가 없다. 메타를 못 읽는 캡처는 남긴다 (거르는 쪽이 확실할 때만).
    from greenalgae.capture import MIN_FLIGHT_ALT, read_frame_meta
    keep, ground = [], []
    for k in captures:
        p = index[k].get("Green") or next(iter(index[k].values()))
        try:
            alt = read_frame_meta(p).get("alt")
        except Exception:
            alt = None
        (ground if (alt is not None and alt < MIN_FLIGHT_ALT) else keep).append((k, alt))
    if ground:
        print("[지상 제외] %d개 (고도 %s m) — 교정 반사판·이착륙"
              % (len(ground), " · ".join("%.0f" % a for _, a in ground if a is not None)))
        report("index", 0, 0, "지상 캡처 %d개 제외(교정 반사판) · 비행 %d개"
               % (len(ground), len(keep)))
    captures = [k for k, _ in keep]
    if not captures:
        print("!! 비행 고도 캡처가 없다.")
        report("error", 0, 0, "비행 고도(%.0f m 이상) 캡처가 없다." % MIN_FLIGHT_ALT)
        return

    # ② 밴드 매칭 검사 (메타 BandName ↔ 파일명 끝숫자)
    m.check_bands(index)

    # ③ 정합 워프 추정 (질감 있는 캡처 중앙값 → 전 캡처 공용)
    report("align", 0, 0, f"밴드 정합(렌즈 오프셋) 계산 중… · 캡처 {len(captures)}개")
    m.estimate_warps(index, captures)

    # 캡처는 **전부** 처리한다 (2026-09-07, 사용자 결정).
    #
    # 예전에는 「N 장마다 한 장」(stride) 으로 건너뛸 수 있었고 화면 기본이 4 였다.
    # 까닭은 프레임 중첩이 70~80 % 라 비슷한 그림이 여러 장 들어간다는 것이었는데,
    # 그 판단을 전처리가 대신하면 **버린 장은 어디에도 안 남는다** — 나중에 「이 자리
    # 사진 더 없나」를 물어도 못 찾는다. 중복이 걱정이면 학습 쪽에서 골라 쓰면 된다.
    # 명령줄 기본(1)과 화면 기본(4)이 서로 달라 학습셋이 두 종류로 갈리던 문제도 없앤다.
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
            # float32 에서 valid 를 만든 뒤 float16 으로 저장하면, 범위(65504)를 넘은 값이
            # 저장 시 +inf 로 바뀌어도 조용히 통과한다. 실제 20230814·20230816 전체가 이 경로로
            # 동일한 +inf 배열이 됐다(방사메타 없는 원본). 저장 dtype 의 표현 범위를 먼저 강제한다.
            if not np.all(np.isfinite(stack)):
                raise ValueError("반사율에 NaN/inf 가 있어 저장 중단")
            peak = float(np.max(np.abs(stack)))
            if peak > np.finfo(np.float16).max:
                raise ValueError(f"반사율 {peak:.6g} 가 float16 범위를 초과 — 방사메타(XMP) 단위 확인")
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

    # ⑤ 붓 기본값 — 히트맵은 팀 NDCI 스케일(0~0.30), 임계는 데이터셋 공통값
    allv = np.concatenate(pool) if pool else np.array([0.0], np.float32)
    q = {p: float(np.percentile(allv, p)) for p in (5, 25, 50, 75, 90, 95, 99)}

    # 다시 구울 때 **사람이 정한 값과 남이 붙인 키를 지우지 않는다.**
    #
    # 이 함수는 `_meta.json` 을 통째로 새로 쓴다. 그런데 그 안에는 측정으로 나오는
    # 통계(captures · ndci_water · base_level)뿐 아니라 **사람이 정한 것**과
    # **다른 단계가 붙인 것**이 섞여 있다:
    #
    #     brush.threshold   24 일치를 통일한 임계값 (-0.03) — 사람이 정한다
    #     label_schema      codes.stamp_schema 가 찍는 라벨 스키마 (v3-4class)
    #
    # 덮어쓰면 threshold 는 코드 기본값으로 되돌아가고 label_schema 는 **사라진다.**
    # 스키마가 사라지면 `codes.schema_of()` 가 「표시 없음 = 옛 2-클래스」로 읽어,
    # 4-클래스 라벨셋에 2-클래스 학습이 걸린다 — 육지·그림자가 「그 외」로 뭉개진다.
    # 오류도 경고도 없이 조용히 어긋난다.
    meta_path = os.path.join(out_dir, "_meta.json")
    prev = {}
    if os.path.exists(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as fp:
                prev = json.load(fp)
        except (OSError, ValueError):
            prev = {}

    meta = {
        "date": date, "captures": ok, "source": "greenalgae/learn/make_algae_labels.py (v1 팀 방식)",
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
            "vmin": 0.0, "vmax": 0.30, "threshold": NDCI_THRESH,
        },
    }
    if "threshold" in (prev.get("brush") or {}):
        meta["brush"]["threshold"] = prev["brush"]["threshold"]      # 사람이 정한 값
    for k, v in prev.items():
        if k not in meta:
            meta[k] = v                                             # 남이 붙인 키 (label_schema 등)

    with open(meta_path, "w", encoding="utf-8") as fp:
        json.dump(meta, fp, ensure_ascii=False, indent=2)

    sz = sum(os.path.getsize(os.path.join(out_dir, f)) for f in os.listdir(out_dir))
    print(f"\n[완료] {date}  {ok}캡처  {time.time()-t0:.0f}s  {sz/1e9:.2f}GB → {out_dir}")
    print(f"  NDCI(물)  p50 {q[50]:+.3f}  p90 {q[90]:+.3f}  p99 {q[99]:+.3f}")
    print(f"다음:  python greenalgae/learn/webapp.py --root {out_root}")
    report("done", ok, ok, f"완료 · {ok}캡처 · {sz/1e9:.2f}GB")


def main():
    ap = argparse.ArgumentParser(description="raw 5밴드 TIFF → 라벨링/학습 재료 (v1 팀 방식)")
    ap.add_argument("dates", nargs="+", help="촬영일 (예: 20220831 20220916)")
    ap.add_argument("--raw", default=DEFAULT_RAW, help="원본 촬영일 폴더들이 있는 경로")
    ap.add_argument("--out", default="./dataset", help="출력 루트 (기본 ./dataset)")
    ap.add_argument("--limit", type=int, default=0, help="테스트: 앞 N개만")
    a = ap.parse_args()
    for d in a.dates:
        build_one(d, a.raw, a.out, a.limit)


if __name__ == "__main__":
    main()
