# -*- coding: utf-8 -*-
"""서비스 진입점.

    python v4/serve.py                  →  http://127.0.0.1:8012/
    python v4/serve.py --port 9000 --no-open
    python v4/serve.py --host 0.0.0.0   →  ⚠ 인증이 아직 없습니다
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v4.api.server import serve                     # noqa: E402
from v4.paths import PORT, use_stdout_utf8          # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="녹조 대응 모니터링")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    a = ap.parse_args()
    use_stdout_utf8()
    if a.host != "127.0.0.1":
        print("  ⚠ 인증이 없습니다 — 사내망 안에서만 여십시오.")
    serve(port=a.port, host=a.host, open_browser=not a.no_open)


if __name__ == "__main__":
    main()
