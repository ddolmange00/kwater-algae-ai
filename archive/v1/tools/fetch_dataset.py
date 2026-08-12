# -*- coding: utf-8 -*-
"""HF 데이터셋에서 **학습에 쓸 촬영일만** 내려받는다.

    python v1/tools/fetch_dataset.py --out-path .data_path
    python v1/tools/fetch_dataset.py --groups reviewed new_unreviewed   # 임시로 더 받기

어느 촬영일을 쓸지는 repo 안의 `_label_provenance.json` 이 정한다.
그래서 촬영일 구성을 바꿀 때 노트북이나 이 파일을 고칠 필요가 없다 —
`_label_provenance.json` 만 다시 올리면 서버가 알아서 그만큼 받는다.

두 번에 나눠 받는다:
  ① 작은 메타 파일(*.json, *.md)만 받아서 어느 촬영일이 필요한지 읽는다
  ② 그 촬영일만 받는다

전부 받으면 59.7 GiB 지만, 재검수된 12일만 쓰면 34.2 GiB 다. 나머지는 repo 에
그대로 남아 있고 안 받을 뿐이다 (지운 게 아니다).
"""
import argparse
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REPO = "Haejyn/kwater-drone-multispectral-chla-mapping"
META = ["*.json", "*.md"]          # _label_provenance.json · _relabel_manifest.json · README.md
PROV = "_label_provenance.json"


def main():
    ap = argparse.ArgumentParser(description="학습용 촬영일만 내려받기")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--revision", default="main")
    ap.add_argument("--groups", nargs="*", default=None,
                    help="쓸 그룹 (기본: provenance 의 training.use_groups)")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out-path", default=None, help="받은 경로를 적을 파일")
    ap.add_argument("--dry-run", action="store_true",
                    help="어느 촬영일을 받을지만 보고 멈춘다 (메타 몇 KB 만 받는다)")
    a = ap.parse_args()

    from huggingface_hub import snapshot_download

    # ① 메타만 먼저 — 몇 KB 라 순식간이다
    root = snapshot_download(a.repo, repo_type="dataset", revision=a.revision,
                             allow_patterns=META, max_workers=4)
    pp = os.path.join(root, PROV)
    if not os.path.exists(pp):
        sys.exit(f"{PROV} 가 repo 에 없다. v1/tools/upload_dataset_hf.py 로 먼저 올릴 것.")
    prov = json.load(open(pp, encoding="utf-8"))

    groups = a.groups or prov["training"]["use_groups"]
    unknown = [g for g in groups if g not in prov["groups"]]
    if unknown:
        sys.exit(f"모르는 그룹: {unknown} (있는 것: {sorted(prov['groups'])})")

    dates, caps = [], 0
    print("=== 라벨 이력 ===")
    for name, g in prov["groups"].items():
        use = name in groups
        print(f"  {'[받는다]' if use else '[건너뜀]'} {name:16s} "
              f"{len(g['dates']):2d}일 {g['captures']:5d}캡처")
        print(f"             {g['desc']}")
        if use:
            dates += g["dates"]; caps += g["captures"]
    dates = sorted(set(dates))

    val, test = prov["training"]["val"], prov["training"]["test"]
    train = [d for d in dates if d not in set(val) | set(test)]
    miss = [d for d in val + test if d not in dates]
    if miss:
        sys.exit(f"val/test 촬영일이 선택 그룹에 없다: {miss}")

    print(f"\n받을 촬영일 {len(dates)}일 · {caps:,}캡처 · 약 {caps * 13.1 / 1024:.1f} GiB")
    print(f"  train {len(train)}일 {train}")
    print(f"  val   {val}")
    print(f"  test  {test}")
    print(f"\n임계값 {prov['threshold']:+.2f} · {prov['training']['why']}\n")

    if a.dry_run:
        print("--dry-run: 여기까지. 실제 데이터는 받지 않았다.")
        return

    # ② 고른 촬영일만
    path = snapshot_download(a.repo, repo_type="dataset", revision=a.revision,
                             allow_patterns=[f"{d}/*" for d in dates] + META,
                             max_workers=a.workers)
    got = sorted(d for d in os.listdir(path) if d.isdigit() and len(d) == 8)
    print(f"\n완료: {len(got)}일 → {path}")
    if set(got) != set(dates):
        print(f"  [!] 기대와 다르다. 남는 것: {sorted(set(got) - set(dates))}")
    if a.out_path:
        open(a.out_path, "w", encoding="utf-8").write(path)
    print("DATA=" + path)


if __name__ == "__main__":
    main()
