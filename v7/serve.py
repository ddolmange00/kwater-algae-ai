# -*- coding: utf-8 -*-
"""④ 서비스 — 현장에서 배를 띄우는 사람이 보는 화면.

    python v7/serve.py                    규칙식 판정  →  http://127.0.0.1:8012/
    python v7/serve.py --primary ai       AI 판정      →  http://127.0.0.1:8013/
    python v7/serve.py --port 9000 --no-open
    python v7/serve.py --host 0.0.0.0     →  ⚠ 인증이 아직 없습니다

예전에는 이 둘이 폴더 둘이었다 (v4 = 규칙식 · v6 = AI). 코드는 이미 한 벌이었고 다른
것은 손잡이 둘(`ALGAE_PRIMARY` · `ALGAE_OPS_DATA`)뿐이라, v7 은 손잡이만 남겼다.
**나란히 띄울 수 있다** — 포트도 산출 폴더도 판정마다 다르다.

굽기 → 판정 → 색인 → 서비스 순서다:

    python v7/build.py 20230831              ① 굽기
    python v7/detect/infer.py 20230831       ② AI 판정 (--primary ai 로 볼 때만)
    python v7/index.py --primary ai          ③ 색인·경보
    python v7/serve.py --primary ai          ④ 화면
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v7.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()


def main():
    ap = argparse.ArgumentParser(description="녹조 대응 모니터링")
    ap.add_argument("--primary", default=None, choices=("ndci", "ai"),
                    help="경보·지시가 따르는 판정 (기본 ndci · 포트와 자료 폴더가 갈린다)")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    a = ap.parse_args()

    # ★ paths·methods 는 임포트 시점에 환경변수를 한 번 읽는다. **임포트보다 먼저** 정한다.
    if a.primary:
        os.environ["ALGAE_PRIMARY"] = a.primary

    from v7.paths import DATA, PORT
    from v7.service import methods
    from v7.service.api.server import serve

    print("  주 판정 — %s" % methods.get(methods.PRIMARY)["label"])
    print("  자료     — %s" % DATA)
    if a.host != "127.0.0.1":
        print("  ⚠ 인증이 없습니다 — 사내망 안에서만 여십시오.")
    serve(port=a.port or PORT, host=a.host, open_browser=not a.no_open)


if __name__ == "__main__":
    main()
