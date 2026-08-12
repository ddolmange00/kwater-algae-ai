# -*- coding: utf-8 -*-
"""보기 진입점 — 구운 정사영상을 위성지도 위에 얹는다.

    python v3/serve.py            →  http://127.0.0.1:8011/
    python v3/serve.py --port 9000 --no-open

레이어·색·라우팅은 `v3/overlay/` 안에 파일별로 있다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v3.overlay import serve            # noqa: E402
from v3.paths import PORT, use_stdout_utf8  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="녹조 오버레이 뷰어")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    a = ap.parse_args()

    use_stdout_utf8()
    serve(port=a.port, open_browser=not a.no_open)


if __name__ == "__main__":
    main()
