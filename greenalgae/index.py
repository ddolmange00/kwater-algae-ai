# -*- coding: utf-8 -*-
"""③ 색인·경보 — 구운 정사영상 → 화면이 읽을 한 파일.

    python greenalgae/index.py                    새로 구운 촬영일만
    python greenalgae/index.py --all              전부 다시 (눈금·경보 규칙을 바꿨을 때)
    python greenalgae/index.py 20230831
    python greenalgae/index.py --primary ai       AI 를 주 판정으로 (greenalgae/data/ai/)
    python greenalgae/index.py --relink           촬영일을 뺀 뒤 — 굽지 않고 직전 비행만 다시 잇고 바뀐 날의 경보만 다시
    python greenalgae/index.py --keep-orphans     굽기 없는 색인을 지우지 않고 경고만

**정합성** — 어느 모드든 맨 먼저 「굽기 없는 색인」을 걷어낸다. 색인은 굽기의
요약본이라, 굽기가 사라졌는데 색인만 남으면 화면이 근거 없는 면적·경보를 그린다.

주 판정은 **경보와 출동 지시가 따르는 판정 하나**다. 둘 다 울리면 상황실이 어느 쪽을
따를지 정할 수 없어서 하나로 못 박는다. 나머지 판정은 대조용으로 화면에만 뜬다.

`--primary` 는 산출 폴더도 함께 가른다 (`greenalgae/data/ndci` · `greenalgae/data/ai`). 경보와 현장
상태가 서로 다른 판정을 따르므로 섞이면 안 된다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from greenalgae.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()


def main():
    ap = argparse.ArgumentParser(description="녹조 대응 색인·경보 굽기")
    ap.add_argument("dates", nargs="*", help="촬영일 (없으면 새 것만)")
    ap.add_argument("--all", action="store_true", help="이미 구운 것도 다시")
    ap.add_argument("--primary", default=None, choices=("ndci", "ai"),
                    help="경보·지시가 따르는 판정 (기본 ai)")
    ap.add_argument("--seed", action="store_true", help="샘플 현장자료를 덮어쓴다")
    ap.add_argument("--keep-orphans", action="store_true",
                    help="굽기 없는 색인을 지우지 않고 경고만 (기본은 정리)")
    ap.add_argument("--relink", action="store_true",
                    help="굽지 않고 색인끼리 직전 비행만 다시 잇고 바뀐 날의 경보를 다시 판정한다 (촬영일을 뺐을 때)")
    a = ap.parse_args()

    # ★ paths·methods 는 임포트 시점에 환경변수를 한 번 읽는다. 그래서 **임포트보다 먼저** 정한다.
    if a.primary:
        os.environ["ALGAE_PRIMARY"] = a.primary

    from greenalgae.paths import bakeable_dates, indexed_dates
    from greenalgae.service import methods
    from greenalgae.service.alert import rules
    from greenalgae.service.index import build as index_build
    from greenalgae.service.ops import seed

    print("  주 판정 — %s" % methods.get(methods.PRIMARY)["label"])

    # ── 정합성 먼저 ────────────────────────────────────────────────
    # 색인은 굽기의 요약본이다. 굽기가 없는데 색인만 남아 있으면 화면은 그 날을
    # 정상으로 그리지만 눌러도 원본이 없다 — 면적·핫스팟·경보가 근거 없이 뜬다.
    # 녹조누리는 뜰 때마다 색인을 돌리므로 여기서 걷어내면 늘 맞아떨어진다.
    gone = index_build.prune(dry=a.keep_orphans)
    if gone:
        if a.keep_orphans:
            print("  ⚠ 굽기 없는 색인 %d일 (그대로 둠): %s" % (len(gone), " ".join(gone)))
        else:
            print("  굽기 없는 색인 %d일 정리: %s" % (len(gone), " ".join(gone)))
            changed = index_build.relink()      # 직전 비행 연결이 끊겼으니 다시 잇는다
            if changed:
                rules.run(changed)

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
            print("  먼저 구워야 합니다:  python greenalgae/build.py <YYYYMMDD>")
            if methods.PRIMARY == "ai":
                print("  AI 판정도 필요합니다:  python greenalgae/detect/infer.py <YYYYMMDD>")
        return

    print("  색인 %d일" % len(dates))
    done = index_build.run(dates)
    print("  경보 판정")
    rules.run(done)
    tail = "" if methods.PRIMARY == "ai" else " --primary %s" % methods.PRIMARY
    print("\n  됐습니다 —  python web/serve.py%s" % tail)


if __name__ == "__main__":
    main()
