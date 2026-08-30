# -*- coding: utf-8 -*-
"""③ 색인·경보 — 구운 정사영상 → 화면이 읽을 한 파일.

    python v8/index.py                    새로 구운 촬영일만
    python v8/index.py --all              전부 다시 (눈금·경보 규칙을 바꿨을 때)
    python v8/index.py 20230831
    python v8/index.py --primary ai       AI 를 주 판정으로 (v8/data/ai/)
    python v8/index.py --relink           촬영일을 뺀 뒤 — 굽지 않고 직전 비행만 다시 잇고 바뀐 날의 경보만 다시

주 판정은 **경보와 출동 지시가 따르는 판정 하나**다. 둘 다 울리면 상황실이 어느 쪽을
따를지 정할 수 없어서 하나로 못 박는다. 나머지 판정은 대조용으로 화면에만 뜬다.

`--primary` 는 산출 폴더도 함께 가른다 (`v8/data/ndci` · `v8/data/ai`). 경보와 현장
상태가 서로 다른 판정을 따르므로 섞이면 안 된다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v8.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()


def main():
    ap = argparse.ArgumentParser(description="녹조 대응 색인·경보 굽기")
    ap.add_argument("dates", nargs="*", help="촬영일 (없으면 새 것만)")
    ap.add_argument("--all", action="store_true", help="이미 구운 것도 다시")
    ap.add_argument("--primary", default=None, choices=("ndci", "ai"),
                    help="경보·지시가 따르는 판정 (기본 ai)")
    ap.add_argument("--seed", action="store_true", help="샘플 현장자료를 덮어쓴다")
    ap.add_argument("--relink", action="store_true",
                    help="굽지 않고 색인끼리 직전 비행만 다시 잇고 바뀐 날의 경보를 다시 판정한다 (촬영일을 뺐을 때)")
    a = ap.parse_args()

    # ★ paths·methods 는 임포트 시점에 환경변수를 한 번 읽는다. 그래서 **임포트보다 먼저** 정한다.
    if a.primary:
        os.environ["ALGAE_PRIMARY"] = a.primary

    from v8.paths import bakeable_dates, indexed_dates
    from v8.service import methods
    from v8.service.alert import rules
    from v8.service.index import build as index_build
    from v8.service.ops import seed

    print("  주 판정 — %s" % methods.get(methods.PRIMARY)["label"])

    if a.relink:
        changed = index_build.relink()
        print("  직전 비행 다시 이음 — 바뀐 날 %d%s" % (len(changed), (": " + " ".join(changed)) if changed else ""))
        if changed:
            print("  경보 판정")
            rules.run(changed)
        return

    seed.run(force=a.seed)

    have = set(indexed_dates())
    dates = a.dates or [d for d in bakeable_dates() if a.all or d not in have]
    if not dates:
        print("  새로 구울 촬영일이 없습니다 (--all 로 전부 다시).")
        if not have:
            print("  먼저 구워야 합니다:  python v8/build.py <YYYYMMDD>")
            if methods.PRIMARY == "ai":
                print("  AI 판정도 필요합니다:  python v8/detect/infer.py <YYYYMMDD>")
        return

    print("  색인 %d일" % len(dates))
    done = index_build.run(dates)
    print("  경보 판정")
    rules.run(done)
    tail = "" if methods.PRIMARY == "ai" else " --primary %s" % methods.PRIMARY
    print("\n  됐습니다 —  python v9/serve.py%s" % tail)


if __name__ == "__main__":
    main()
