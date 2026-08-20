# -*- coding: utf-8 -*-
"""서비스 진입점 (AI 판정).

    python v6/serve.py                  →  http://127.0.0.1:8013/
    python v6/serve.py --port 9000 --no-open
    python v6/serve.py --host 0.0.0.0   →  ⚠ 인증이 아직 없습니다

v4(8012)와 **같이 띄울 수 있다.** 같은 굽기를 규칙식으로 보는 화면과 AI 로 보는 화면을
나란히 두고, 어디가 갈리는지 눈으로 대조하기 위해서다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v6 import paths                                  # noqa: E402

paths.use_v4()          # ★ v4 임포트 전에

from v4.api.server import serve                       # noqa: E402
from v4.paths import PORT                             # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="녹조 대응 모니터링 (AI 판정)")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    a = ap.parse_args()
    paths.use_stdout_utf8()
    if a.host != "127.0.0.1":
        print("  ⚠ 인증이 없습니다 — 사내망 안에서만 여십시오.")
    serve(port=a.port, host=a.host, open_browser=not a.no_open)


if __name__ == "__main__":
    main()
