# -*- coding: utf-8 -*-
"""학습용 dataset/ → Hugging Face dataset repo 업로드.

    python v1/tools/upload_dataset_hf.py --dry-run              # 올라갈 목록/용량만
    python v1/tools/upload_dataset_hf.py --freeze-as legacy-v1  # 기존 박제 후 업로드

학습에 필요한 것만 올린다: IMG_*_{x,valid,edit,label}.npy + _meta.json + README.md.
 - _draft.npy(NDCI 초안)는 라벨링 UI 전용 → 제외 (약 14GB 절약)
 - edit.npy 는 포함한다. 서버에서 임계값만 바꿔 relabel.py 로 재라벨하려면 필요하다.

--freeze-as 는 **올리기 전에** 현재 main 을 같은 이름의 브랜치+태그로 고정한다.
기존 라벨을 지우지 않고 남기는 방법이다. 파일을 옮기거나 복사하지 않으므로 용량이
늘지 않고, 나중에 언제든 이렇게 꺼낼 수 있다:

    snapshot_download(REPO, repo_type="dataset", revision="legacy-v1")

박제해 두면 main 은 마음 놓고 최신 라벨로 덮어쓸 수 있다. 학습 코드는 main 만 보므로
경로도 로더도 그대로다.
"""
import argparse
import os

REPO = "Haejyn/kwater-drone-multispectral-chla-mapping"
ALLOW = ["*/IMG_*_x.npy", "*/IMG_*_valid.npy", "*/IMG_*_edit.npy",
         "*/IMG_*_label.npy", "*/_meta.json",   # _meta.json 은 캡처별이 아니라 촬영일별로 1개다
         "README.md", "_relabel_manifest.json"]
IGNORE = ["*_draft.npy", "*/_labeler.json"]


def freeze(api, repo, name):
    """현재 main HEAD 를 브랜치+태그로 고정. 이미 있으면 건드리지 않는다."""
    sha = api.repo_info(repo, repo_type="dataset").sha
    print(f"현재 main = {sha[:8]} → '{name}' 으로 박제")
    for label, fn, kw in (("브랜치", api.create_branch, {"branch": name}),
                          ("태그", api.create_tag, {"tag": name})):
        try:
            fn(repo, repo_type="dataset", revision=sha, **kw)
            print(f"  {label} '{name}' 생성")
        except Exception as e:
            if "already exists" in str(e).lower() or "409" in str(e):
                print(f"  {label} '{name}' 이미 있음 — 그대로 둔다")
            else:
                raise
    return sha


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))), "dataset"))
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--freeze-as", default=None, metavar="이름",
                    help="업로드 전에 현재 main 을 이 이름의 브랜치+태그로 고정 (예: legacy-v1)")
    ap.add_argument("--workers", type=int, default=4, help="동시 업로드 스레드")
    a = ap.parse_args()

    import fnmatch
    sel, total = [], 0
    for r, _, fs in os.walk(a.data):
        for f in fs:
            full = os.path.join(r, f)
            rel = os.path.relpath(full, a.data).replace(os.sep, "/")
            if any(fnmatch.fnmatch(rel, p) for p in ALLOW) and \
               not any(fnmatch.fnmatch(rel, p) for p in IGNORE):
                sz = os.path.getsize(full)
                sel.append((rel, sz)); total += sz
    dates = sorted({p.split("/")[0] for p, _ in sel})
    print(f"업로드 대상: {len(sel):,}파일 / {total/1024**3:.1f} GB / {len(dates)}개 날짜")
    print(" ", dates)
    if a.dry_run:
        print("\n--dry-run: 실제 업로드는 하지 않았다.")
        return

    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")   # Windows hf_xet DLL 차단 우회
    from huggingface_hub import HfApi
    api = HfApi()
    api.create_repo(a.repo, repo_type="dataset", exist_ok=True)
    if a.freeze_as:
        freeze(api, a.repo, a.freeze_as)
    # 44GB·1만4천 파일을 한 커밋으로 올리면 실패한다. upload_large_folder 는 여러 커밋으로
    # 나눠 올리고 중단돼도 같은 명령으로 재개된다(이미 올라간 파일은 건너뜀).
    api.upload_large_folder(repo_id=a.repo, repo_type="dataset", folder_path=a.data,
                            allow_patterns=ALLOW, ignore_patterns=IGNORE,
                            num_workers=a.workers, print_report=True)
    print(f"완료: https://huggingface.co/datasets/{a.repo}")


if __name__ == "__main__":
    main()
