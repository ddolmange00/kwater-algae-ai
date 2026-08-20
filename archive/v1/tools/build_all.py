# -*- coding: utf-8 -*-
"""날짜별 일괄 파이프라인: 전처리 → 검증 → edit 합류 → 재라벨 → (통과 시) raw 삭제.

    python v1/tools/build_all.py --thresh -0.03

각 날짜마다:
  1) preprocess.py 로 raw → dataset/<date>/ (x, valid, draft, meta)
  2) 캡처 ID 가 팀원 라벨(incoming_labels/<date>)과 일치하는지 확인
  3) valid.npy 가 팀원 것과 일치하는지 확인 (캡처당 불일치 픽셀 허용치 이내)
  4) edit.npy 복사 후 relabel.py 로직으로 label.npy 재생성
  5) 위가 모두 통과할 때만 raw 폴더 삭제 (하나라도 실패하면 raw 보존하고 다음 날짜로)

※ raw 삭제는 되돌릴 수 없다. 검증 실패 날짜는 절대 지우지 않는다.
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
V1 = os.path.dirname(HERE)                 # v1/ — 코드 루트
ROOT = os.path.dirname(V1)                 # 리포 루트 — data/·dataset/ 은 버전 공용
sys.path.insert(0, HERE)
from relabel import relabel_capture  # noqa: E402

RAW_ROOT = os.path.join(ROOT, "data", "raw_kwater", "daecheong_hoenam_2022")
LABEL_ROOT = os.path.join(ROOT, "data", "incoming_labels")
DATA_ROOT = os.path.join(ROOT, "dataset")

# 팀원 라벨이 있는 날짜만. (미라벨 6개 + 내 담당 2개 raw 는 건드리지 않는다)
DATES = [
    "20220916", "20220920", "20221005", "20221017", "20221019",   # 2022
    "20230904", "20230907", "20230910", "20230914", "20230919", "20230922",   # 2023
]
# valid 불일치 허용치. 실제 정합 오류는 (a) 불일치가 크거나 (b) 유효비율 자체가 어긋나
# 나타난다. 임계 경계의 산발적 픽셀 흔들림(면적 0.4% 이내, 유효비율 차 0.2%p 이내)은 정상.
MAX_VALID_MISMATCH_FRAC = 0.01     # 캡처당 불일치 픽셀 비율 상한
MAX_COVERAGE_DELTA = 0.002         # 유효픽셀 비율 차 상한 (정합이 밀리면 여기서 걸린다)
MAX_UNLABELED_QUARANTINE = 5       # 팀원이 라벨을 안 만든 캡처를 격리해줄 최대 개수


def free_gb():
    return shutil.disk_usage("C:\\").free / 1024 ** 3


def preprocess(date):
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "preprocess.py"), date,
         "--raw", RAW_ROOT, "--out", DATA_ROOT, "--stride", "1"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode == 0, (r.stdout or "") + (r.stderr or "")


def verify(date):
    """캡처 ID·valid 대조. (ok, 메시지)"""
    ours_dir, theirs_dir = os.path.join(DATA_ROOT, date), os.path.join(LABEL_ROOT, date)
    ours = sorted(os.path.basename(f)[:-6] for f in glob.glob(os.path.join(ours_dir, "IMG_*_x.npy")))
    theirs = sorted(os.path.basename(f)[:-10] for f in glob.glob(os.path.join(theirs_dir, "IMG_*_label.npy")))
    if not ours:
        return False, "전처리 출력 없음"
    only_ours, only_theirs = sorted(set(ours) - set(theirs)), sorted(set(theirs) - set(ours))
    if only_theirs:
        return False, f"팀원에만 있는 캡처 {len(only_theirs)}개 예: {only_theirs[:3]}"
    if only_ours:
        # 팀원이 라벨을 안 만든 캡처. 라벨 없이는 학습이 못 읽으므로 dataset 밖으로 옮긴다
        # (find_captures가 dataset 아래를 재귀 탐색하므로 하위 폴더로는 못 옮긴다).
        if len(only_ours) > MAX_UNLABELED_QUARANTINE:
            return False, f"라벨 없는 캡처가 너무 많다 ({len(only_ours)}개) 예: {only_ours[:3]}"
        q = os.path.join(ROOT, "data", "unlabeled_captures", date)
        os.makedirs(q, exist_ok=True)
        for c in only_ours:
            for f in glob.glob(os.path.join(ours_dir, c + "_*.npy")) + \
                     glob.glob(os.path.join(ours_dir, c + "_*.json")):
                shutil.move(f, os.path.join(q, os.path.basename(f)))
        print(f"  라벨 없는 캡처 {len(only_ours)}개 격리 → data/unlabeled_captures/{date}/ ({only_ours})",
              flush=True)
        ours = [c for c in ours if c not in set(only_ours)]

    worst_frac, worst_cov, bad = 0.0, 0.0, []
    for c in ours:
        v1 = np.load(os.path.join(ours_dir, c + "_valid.npy")).astype(bool)
        v2 = np.load(os.path.join(theirs_dir, c + "_valid.npy")).astype(bool)
        if v1.shape != v2.shape:
            return False, f"{c}: shape 다름 {v1.shape} vs {v2.shape}"
        frac = float((v1 != v2).mean())
        cov = abs(float(v1.mean()) - float(v2.mean()))
        worst_frac, worst_cov = max(worst_frac, frac), max(worst_cov, cov)
        if frac > MAX_VALID_MISMATCH_FRAC or cov > MAX_COVERAGE_DELTA:
            bad.append(f"{c}(차이 {100*frac:.2f}%, 유효비율차 {100*cov:.2f}%p)")
    if bad:
        return False, f"valid 어긋난 캡처 {len(bad)}개 예: {bad[:3]}"
    return True, f"{len(ours)}캡처 · valid 최대차 {100*worst_frac:.3f}%, 유효비율차 {100*worst_cov:.3f}%p"


def merge_and_relabel(date, thresh):
    ours_dir, theirs_dir = os.path.join(DATA_ROOT, date), os.path.join(LABEL_ROOT, date)
    n_edit = 0
    for src in glob.glob(os.path.join(theirs_dir, "IMG_*_edit.npy")):
        shutil.copy2(src, os.path.join(ours_dir, os.path.basename(src)))
        n_edit += 1
    yes = ig = px = 0
    files = sorted(glob.glob(os.path.join(ours_dir, "IMG_*_x.npy")))
    for f in files:
        label, _ = relabel_capture(f, thresh)
        yes += int((label == 1).sum()); ig += int((label == 255).sum()); px += label.size
    return n_edit, len(files), 100.0 * yes / max(px - ig, 1), 100.0 * ig / px


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--thresh", type=float, default=-0.03)
    ap.add_argument("--dates", nargs="*", default=DATES)
    ap.add_argument("--keep-raw", action="store_true", help="검증 통과해도 raw 삭제 안 함")
    ap.add_argument("--reuse", action="store_true", help="이미 전처리된 날짜는 전처리 건너뛰기")
    a = ap.parse_args()

    print(f"대상 {len(a.dates)}개 날짜 · thresh={a.thresh:+.3f} · 여유 {free_gb():.1f}GB\n", flush=True)
    done, failed = [], []
    for i, d in enumerate(a.dates, 1):
        t0 = time.time()
        raw_dir = os.path.join(RAW_ROOT, d)
        print(f"[{i}/{len(a.dates)}] {d} ...", flush=True)
        if not os.path.isdir(raw_dir):
            print(f"  [skip] raw 없음\n", flush=True); failed.append((d, "raw 없음")); continue

        have = glob.glob(os.path.join(DATA_ROOT, d, "IMG_*_x.npy"))
        if a.reuse and have:
            print(f"  전처리 재사용 ({len(have)}캡처)", flush=True)
        else:
            ok, log = preprocess(d)
            if not ok:
                print(f"  [실패] 전처리\n{log[-500:]}\n", flush=True)
                failed.append((d, "전처리 실패")); continue

        ok, msg = verify(d)
        if not ok:
            print(f"  [실패] 검증: {msg}  → raw 보존\n", flush=True); failed.append((d, msg)); continue
        print(f"  검증 OK: {msg}", flush=True)

        n_edit, n_cap, pct_yes, pct_ig = merge_and_relabel(d, a.thresh)
        print(f"  재라벨: {n_cap}캡처(edit {n_edit}개) → 녹조 {pct_yes:.2f}%, 제외 {pct_ig:.1f}%", flush=True)
        if n_edit != n_cap:
            print(f"  [경고] edit 수({n_edit}) != 캡처 수({n_cap}) → raw 보존\n", flush=True)
            failed.append((d, f"edit {n_edit}/{n_cap}")); continue

        if a.keep_raw:
            print(f"  raw 보존(--keep-raw)  [{time.time()-t0:.0f}s]\n", flush=True)
        else:
            shutil.rmtree(raw_dir)
            print(f"  raw 삭제 완료  [{time.time()-t0:.0f}s]  여유 {free_gb():.1f}GB\n", flush=True)
        done.append(d)

    print("=" * 60)
    print(f"완료 {len(done)}개: {done}")
    if failed:
        print(f"실패/보류 {len(failed)}개 (raw 보존됨):")
        for d, why in failed:
            print(f"  {d}: {why}")
    print(f"여유 공간: {free_gb():.1f}GB")


if __name__ == "__main__":
    main()
