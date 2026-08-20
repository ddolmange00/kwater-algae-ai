# -*- coding: utf-8 -*-
"""HF 에서 받는다. 두 가지를 받을 수 있고, 쓰는 자리가 다르다.

    python v3/learn/fetch.py labels      # 로컬에서 학습재료를 만들 때 (build.py 의 입력)
    python v3/learn/fetch.py dataset     # 서버에서 학습만 할 때 (train.py 의 입력)

labels   `main` 리비전의 `edit` · `valid` · `label` (7.9 GiB).
         사람이 칠한 판단이다. `x` 는 받지 않는다 — raw 에서 v3 방사보정으로
         다시 만들 것이기 때문이다 (26 GiB 절약).

dataset  `v3-radiometry` 리비전의 `x` · `valid` · `label` (31.5 GiB).
         build.py 가 만들어 올려 둔 완성품. 서버에는 raw 가 없으므로 이걸 받는다.

★ 두 리비전은 **같은 경로 · 같은 파일명**이다. 잘못 잡으면 오류 없이 다른 정답지로
  학습하게 된다. 그래서 `dataset` 은 v3 에만 있는 `_build.json` 을 확인하고,
  `labels` 는 v1 에만 있는 `_relabel_manifest.json` 을 확인한다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from v3.paths import DATASET_DIR, LABEL_DIR, REVIEWED_DATES, use_stdout_utf8

REPO = "Haejyn/kwater-drone-multispectral-chla-mapping"
V3_REV = "v3-radiometry"       # build.py 산출을 올려 두는 브랜치

WHAT = {
    #  what      리비전    받을 것                   있어야 하는 표식        내려받을 곳
    "labels":  ("main",   ("edit", "valid", "label"), "_relabel_manifest.json", LABEL_DIR),
    "dataset": (V3_REV,   ("x", "valid", "label"),    "_build.json",            DATASET_DIR),
}


def main():
    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="학습 재료를 HF 에서 받는다")
    ap.add_argument("what", nargs="?", default="labels", choices=sorted(WHAT))
    ap.add_argument("--revision", default=None, help="리비전을 직접 지정 (기본은 what 이 정한다)")
    ap.add_argument("--out", default=None, help="받을 위치를 직접 지정")
    ap.add_argument("--out-path", default=None, help="받은 경로를 이 파일에 적는다 (노트북용)")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()

    from huggingface_hub import HfApi, snapshot_download

    rev, kinds, marker, dest = WHAT[a.what]
    rev = a.revision or rev
    dest = a.out or dest

    pats = [f"{d}/*_{k}.npy" for d in REVIEWED_DATES for k in kinds]
    pats += [f"{d}/_meta.json" for d in REVIEWED_DATES]
    pats += ["_label_provenance.json", marker]

    print(f"{a.what}  ·  리비전 {rev}  ·  {', '.join(kinds)}")
    print(f"재검수 {len(REVIEWED_DATES)}일  →  {dest}\n")
    snapshot_download(REPO, repo_type="dataset", revision=rev, local_dir=dest,
                      allow_patterns=pats, max_workers=a.workers)

    mp = os.path.join(dest, marker)
    if not os.path.exists(mp):
        raise SystemExit(f"표식이 없다: {marker}\n  리비전을 잘못 잡았다 (지금 {rev}).")

    # ★ 저장소 목록과 대조한다. snapshot_download 가 **exit 0 으로 끝나고도** 파일을
    #   빠뜨린 적이 있다 (20230922 뒤쪽 68개). 개수만 세면 그대로 학습에 흘러간다.
    want = {}
    for f in HfApi().list_repo_files(REPO, repo_type="dataset", revision=rev):
        d, _, base = f.partition("/")
        if d in set(REVIEWED_DATES) and base.endswith(".npy") \
                and base.rsplit("_", 1)[1][:-4] in kinds:
            want.setdefault(d, set()).add(base)

    miss = {}
    for d, names in want.items():
        here = set(os.listdir(os.path.join(dest, d))) if os.path.isdir(os.path.join(dest, d)) else set()
        gone = sorted(names - here)
        if gone:
            miss[d] = gone
    if miss:
        for d, g in miss.items():
            print(f"  {d}: {len(g)}개 없음  {g[:4]}")
        raise SystemExit(f"\n{sum(len(g) for g in miss.values())}개 파일이 빠졌다 — "
                         "이 명령을 다시 실행하면 이어받는다.")

    n = sum(len([f for f in os.listdir(os.path.join(dest, d)) if f.endswith(f"_{kinds[0]}.npy")])
            for d in REVIEWED_DATES if os.path.isdir(os.path.join(dest, d)))
    print(f"\n완료 — 촬영일 {len(REVIEWED_DATES)}개 · 캡처 {n}개 · 표식 {marker} 확인 · "
          f"저장소 목록 대조 통과 ({sum(len(v) for v in want.values())}개 파일)")
    if a.out_path:
        with open(a.out_path, "w", encoding="utf-8") as f:
            f.write(dest)
        print("경로 기록 →", a.out_path)


if __name__ == "__main__":
    main()
