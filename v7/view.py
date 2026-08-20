# -*- coding: utf-8 -*-
"""v5 보기 — v5 결과를 v3 뷰어에 **한 벌 더** 얹는다.

    python v5/serve.py            →  http://127.0.0.1:8011/
    python v5/serve.py --port 9000 --no-open

v3 화면을 갈아치우지 않는다. 레이어 목록에 v5 네 장을 더할 뿐이라, 같은 지도 위에서
v3(map-tool 반사율)와 v5(v1 반사율)를 켜고 끄며 대조할 수 있다 — 자세도 겹침 규칙도
같으므로 **차이는 오직 반사율과 테두리 처리**다.

레지스트리에 더하는 방식이라 v3 파일을 고치지 않는다 (v3/overlay/layers.py 머리말의 안내대로).
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v3.overlay import layers, serve                     # noqa: E402
from v3.paths import use_stdout_utf8                     # noqa: E402
from v5.paths import OUT_DIR, PORT                       # noqa: E402

V5_RULE = ("v1 반사율(BandSensitivity · 비네팅 생략) + v3 매핑 — "
           "테두리는 자르지 않고 화소별 NaN")


def install():
    """v5 출처를 v3 레이어 레지스트리에 더한다. 이미 있으면 아무 일도 안 한다."""
    if "v5" in layers.SOURCES:
        return
    layers.SOURCES["v5"] = OUT_DIR
    layers.LAYERS.extend(layers.composite("v5", "v5 (v1 반사율)", V5_RULE))
    layers.BY_ID.update({ly["id"]: ly for ly in layers.LAYERS})


def main():
    ap = argparse.ArgumentParser(description="녹조 오버레이 뷰어 (v3 + v5)")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    a = ap.parse_args()

    use_stdout_utf8()
    install()
    print(f"v5 출처 추가 — {OUT_DIR}")
    serve(port=a.port, open_browser=not a.no_open)


if __name__ == "__main__":
    main()
