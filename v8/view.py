# -*- coding: utf-8 -*-
"""진단 뷰어 — 위성지도 위에 굽기를 그대로 얹어 본다.

    python v8/view.py             →  http://127.0.0.1:8011/
    python v8/view.py --port 9000 --no-open

**서비스 화면(`serve.py`)과 목적이 다르다.**

| | 진단 뷰어 (여기) | 서비스 (`serve.py`) |
|---|---|---|
| 색 구간 | 그날 물화소 2~98% 분위수 | **고정** |
| 쓸모 | 한 장을 잘 보이게 — 판정을 뜯어보는 사람 | 날짜 간 비교 — 현장에서 배를 띄우는 사람 |

분위수로 잡으면 **날짜 간 비교가 안 된다** (매일 다시 정규화하면 어느 날이든 비슷해
보인다). 모니터링은 그것이 본질이라 서비스는 눈금을 못 박았다 — `service/grade.py`.

레이어는 `viewer/layers.py` 의 레지스트리가 정한다. 변형을 나란히 켜 보려면 거기
한 줄이면 된다 (파일이 없으면 조용히 빠진다).
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v8.paths import OUT_DIR, VIEW_PORT   # noqa: E402
from v8.viewer import serve                                # noqa: E402

from v8.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()



def main():
    ap = argparse.ArgumentParser(description="녹조 오버레이 — 위성지도 위에 정사영상")
    ap.add_argument("--port", type=int, default=VIEW_PORT)
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    a = ap.parse_args()
    print(f"  굽기 — {OUT_DIR}")
    serve(port=a.port, open_browser=not a.no_open)


if __name__ == "__main__":
    main()
