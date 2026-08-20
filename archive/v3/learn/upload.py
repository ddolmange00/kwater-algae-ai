# -*- coding: utf-8 -*-
"""build.py 산출을 HF `v3-radiometry` 브랜치로 올린다 — 서버가 받아 갈 수 있게.

    python v3/learn/upload.py --dry     # 무엇이 올라가는지만 본다
    python v3/learn/upload.py

왜 올리나
    서버(클러스터)에는 raw 사진이 없다. 재검수 12일 raw 만 해도 50 GiB 라
    그걸 올리는 것보다 **완성된 학습재료 31.5 GiB** 를 올리는 편이 작다.

왜 브랜치인가
    v1 학습재료가 `main` 에 **같은 경로 · 같은 파일명**으로 있다. 덮어쓰면 v1 을 잃고,
    다른 이름을 쓰면 노트북이 갈라진다. 리비전만 갈아끼우면 둘 다 산다 —
    `legacy-v1` 태그를 쓴 것과 같은 방식이다.

    main            v1 방사보정 (1차 학습모델이 이 스케일로 학습됨)
    v3-radiometry   v3 방사보정 ← 여기
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from v3.paths import DATASET_DIR, REVIEWED_DATES, use_stdout_utf8

REPO = "Haejyn/kwater-drone-multispectral-chla-mapping"
BRANCH = "v3-radiometry"
ALLOW = ["*/IMG_*_x.npy", "*/IMG_*_valid.npy", "*/IMG_*_label.npy", "_build.json"]


def survey():
    tot = n = 0
    rows = []
    for d in REVIEWED_DATES:
        p = os.path.join(DATASET_DIR, d)
        if not os.path.isdir(p):
            rows.append((d, 0, 0)); continue
        fs = [f for f in os.listdir(p) if f.endswith(".npy")]
        s = sum(os.path.getsize(os.path.join(p, f)) for f in fs)
        c = len([f for f in fs if f.endswith("_x.npy")])
        rows.append((d, c, s)); tot += s; n += c
    return rows, n, tot


def main():
    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="v3 학습재료를 HF 브랜치로 올린다")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--branch", default=BRANCH)
    a = ap.parse_args()

    bp = os.path.join(DATASET_DIR, "_build.json")
    if not os.path.exists(bp):
        raise SystemExit(f"_build.json 이 없다 — v3/learn/build.py 를 먼저 돌린다\n  {DATASET_DIR}")
    meta = json.load(open(bp, encoding="utf-8"))

    rows, n, tot = survey()
    print(f"{DATASET_DIR}  →  {REPO} @ {a.branch}\n")
    print(f"{'촬영일':>10} {'캡처':>5} {'용량':>9}   {'임계값':>8}")
    th = {r["date"]: r["threshold"] for r in meta["dates"]}
    for d, c, s in rows:
        mark = "" if c else "   ← 없다"
        print(f"{d:>10} {c:5d} {s/2**30:8.2f}G   {th.get(d, float('nan')):+8.4f}{mark}")
    print(f"{'합계':>10} {n:5d} {tot/2**30:8.2f}G")
    missing = [d for d, c, _ in rows if not c]
    if missing:
        raise SystemExit(f"\n빠진 촬영일: {missing} — build.py 를 다시 돌린다")
    if n != 2673:
        print(f"\n⚠ 캡처가 2,673 이 아니다 ({n}) — 재검수 12일 전체가 맞는지 확인할 것")

    if a.dry:
        print("\n--dry 라 올리지 않았다")
        return

    from huggingface_hub import HfApi
    api = HfApi()
    api.create_branch(REPO, branch=a.branch, repo_type="dataset", exist_ok=True)
    print(f"\n브랜치 {a.branch} 준비됨 · 업로드 시작 (중단해도 이어서 올라간다)")
    api.upload_large_folder(repo_id=REPO, repo_type="dataset", revision=a.branch,
                            folder_path=DATASET_DIR, allow_patterns=ALLOW)
    print("\n업로드 완료 — 서버에서:  python v3/learn/fetch.py dataset")


if __name__ == "__main__":
    main()
