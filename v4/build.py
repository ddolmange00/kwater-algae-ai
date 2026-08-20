# -*- coding: utf-8 -*-
"""색인 굽기 진입점 — v3 산출물 → 서비스 색인 + 경보.

    python v4/build.py              새로 구운 날짜만
    python v4/build.py --all        전부 다시 (눈금·규칙을 바꿨을 때)
    python v4/build.py 20230831
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v4.alert import rules                                        # noqa: E402
from v4.index import build as index_build                         # noqa: E402
from v4.ops import seed                                           # noqa: E402
from v4.paths import bakeable_dates, indexed_dates, use_stdout_utf8  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="녹조 대응 색인 굽기")
    ap.add_argument("dates", nargs="*", help="촬영일 (없으면 새 것만)")
    ap.add_argument("--all", action="store_true", help="이미 구운 것도 다시")
    ap.add_argument("--seed", action="store_true", help="샘플 현장자료를 덮어쓴다")
    a = ap.parse_args()
    use_stdout_utf8()

    seed.run(force=a.seed)

    have = set(indexed_dates())
    dates = a.dates or [d for d in bakeable_dates() if a.all or d not in have]
    if not dates:
        print("  새로 구울 촬영일이 없습니다 (--all 로 전부 다시).")
        if not have:
            print("  v3 가 먼저 구워야 합니다:  python v3/build.py <YYYYMMDD>")
        return

    print("  색인 %d일" % len(dates))
    done = index_build.run(dates)
    print("  경보 판정")
    rules.run(done)
    print("\n  됐습니다 —  python v4/serve.py")


if __name__ == "__main__":
    main()
