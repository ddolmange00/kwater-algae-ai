# -*- coding: utf-8 -*-
"""콘솔 출력 — cp949 창에서 한글·기호에 죽지 않게.

`paths.py` 가 아니라 자기 파일에 있는 이유: 진입점은 `--primary` 를 읽기 **전에**
이것을 켜야 하는데(argparse 의 `--help` 가 그 전에 출력된다), `paths.py` 는 임포트
시점에 환경변수를 읽어 버린다. 순서를 지키려면 환경을 안 읽는 모듈이어야 한다.
"""
from __future__ import annotations

import sys


def use_stdout_utf8():
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
