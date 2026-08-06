# -*- coding: utf-8 -*-
"""HF 캐시에서 **지금 쓰는 리비전 말고** 나머지를 지운다.

    python v1/tools/clean_hf_cache.py --repo <id> --keep <커밋해시>
    python v1/tools/clean_hf_cache.py --repo <id> --keep <해시> --dry-run

라벨이 바뀐 파일의 옛 blob 이 캐시에 그대로 남아 자리를 차지한다. 지금 스냅샷은
건드리지 않고, 필요하면 언제든 다시 받을 수 있으므로 지워도 잃는 것이 없다.

★ 반드시 다운로드가 **끝난 뒤** 실행할 것. 먼저 지우면 재사용할 blob 이 없어져
  다음 다운로드가 처음부터 다시 받는다.
"""
import argparse
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--repo-type", default="dataset")
    ap.add_argument("--keep", required=True, help="남길 커밋 해시 (지금 쓰는 스냅샷)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    from huggingface_hub import scan_cache_dir
    ci = scan_cache_dir()
    repo = next((r for r in ci.repos
                 if r.repo_id == a.repo and r.repo_type == a.repo_type), None)
    if repo is None:
        print(f"캐시에 {a.repo} 없음 — 정리할 것 없다")
        return
    print("HF 캐시  %s  %.1f GB · 리비전 %d개"
          % (a.repo, repo.size_on_disk / 1024 ** 3, len(repo.revisions)))
    stale = [r.commit_hash for r in repo.revisions if not r.commit_hash.startswith(a.keep)]
    if not stale:
        print("  옛 리비전 없음")
        return
    st = ci.delete_revisions(*stale)
    print("  옛 리비전 %d개 → %.1f GB 확보 (필요하면 다시 받으면 된다)"
          % (len(stale), st.expected_freed_size / 1024 ** 3))
    if a.dry_run:
        print("  --dry-run: 지우지 않았다")
        return
    st.execute()
    print("  삭제 완료")


if __name__ == "__main__":
    main()
