# -*- coding: utf-8 -*-
"""색인 굽기 진입점 — ai.tif → 서비스 색인 + 경보. **주 판정이 AI 다.**

    python v6/build.py              새로 구운 날짜만
    python v6/build.py --all        전부 다시 (눈금·규칙을 바꿨을 때)
    python v6/build.py 20230831

색인·경보·화면 코드는 **v4 것을 그대로** 쓴다. v6 가 바꾸는 것은 둘뿐이다.

    ALGAE_PRIMARY=ai          경보·출동 지시가 AI 판정을 따른다 (v4 기본은 규칙식)
    ALGAE_OPS_DATA=v6/data    산출·현장상태를 v4/data 와 섞지 않는다

두 서비스는 **같은 굽기를 다른 판정으로** 본다. v4 를 열면 규칙식이 경보를 울리고
AI 가 대조로 그려지며, v6 를 열면 그 반대다. 코드가 한 벌이라 눈금이나 경보 규칙을
고치면 양쪽에 같이 반영된다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v6 import paths                                              # noqa: E402

paths.use_v4()          # ★ v4 를 임포트하기 전에 — v4 는 환경변수를 임포트 때 읽는다

from v4.alert import rules                                        # noqa: E402
from v4.index import build as index_build                         # noqa: E402
from v4.ops import seed                                           # noqa: E402
from v4.paths import bakeable_dates, indexed_dates                # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="녹조 대응 색인 굽기 (AI 판정)")
    ap.add_argument("dates", nargs="*", help="촬영일 (없으면 새 것만)")
    ap.add_argument("--all", action="store_true", help="이미 구운 것도 다시")
    ap.add_argument("--seed", action="store_true", help="샘플 현장자료를 덮어쓴다")
    a = ap.parse_args()
    paths.use_stdout_utf8()

    seed.run(force=a.seed)

    have = set(indexed_dates())
    dates = a.dates or [d for d in bakeable_dates() if a.all or d not in have]
    if not dates:
        print("  새로 구울 촬영일이 없습니다 (--all 로 전부 다시).")
        if not have:
            print("  v6 가 먼저 판정해야 합니다:  python v6/infer.py --all")
        return

    print("  색인 %d일  (주 판정 = AI · v1 1차 학습모델)" % len(dates))
    done = index_build.run(dates)
    print("  경보 판정")
    rules.run(done)
    print("\n  됐습니다 —  python v6/serve.py")


if __name__ == "__main__":
    main()
