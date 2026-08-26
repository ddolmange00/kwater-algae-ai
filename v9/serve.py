# -*- coding: utf-8 -*-
"""녹조누리 — 화면 하나 · 서버 하나.

    python v9/serve.py                    규칙식 판정  →  http://127.0.0.1:8014/
    python v9/serve.py --primary ai       AI 판정      →  http://127.0.0.1:8015/
    python v9/serve.py --port 9000 --no-open
    python v9/serve.py --host 0.0.0.0     →  ⚠ 인증이 아직 없습니다

    python v9/serve.py --label-root ./dataset ./dataset_pending   라벨링이 읽을 폴더
    python v9/serve.py --raw D:/원본/daecheong_2023               원본 촬영일 폴더

한 서버에 화면 넷이 다 있다 — 현장(현황·경보·대응·이력) · 산출 · 모델(라벨링·학습·
진단 뷰어) · 설정. 2026-08-26 이전에는 라벨링.bat(:8765) · 학습.bat(:8770) ·
진단뷰어.bat(:8011) 이 따로 있었고, 그 셋의 화면 폴더와 서버 껍데기는 물러났다.
라우팅은 각 모듈의 `dispatch()` 로 남아 이 서버가 `/api/label|train|viewer/…` 로 넘긴다.

산출·판정·눈금·경보는 전부 v8 을 그대로 부른다 — 이 파일이 갖는 것은 화면 한 겹뿐이다.

산출 → 판정 → 색인 → 화면 순서다. 명령으로도, 화면(산출 › 촬영일)에서도 돌릴 수 있다:

    python v8/build.py 20221013              ① 산출
    python v8/detect/infer.py 20221013       ② AI 판정 (--primary ai 로 볼 때만)
    python v8/index.py --primary ai          ③ 색인·경보
    python v9/serve.py --primary ai          ④ 화면

산출이 하나도 없으면 **표본**으로 뜬다 (`python v9/demo/make.py`). 화면이 비어 있으면
만든 사람조차 무엇을 만들었는지 볼 수 없기 때문이고, 지어낸 값은 전부 「표본」 배지가 붙는다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v8.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()


def main():
    ap = argparse.ArgumentParser(description="녹조누리 — 드론 다중분광 녹조 대응 화면 (서버 하나)")
    ap.add_argument("--primary", default=None, choices=("ndci", "ai"),
                    help="경보·지시가 따르는 판정 (기본 ndci · 포트와 자료 폴더가 갈린다)")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    ap.add_argument("--demo", action="store_true",
                    help="표본을 다시 만든 뒤 띄운다 (진짜 색인이 있으면 그쪽이 이긴다)")
    ap.add_argument("--label-root", nargs="+", default=None, metavar="폴더",
                    help="라벨링·학습이 읽을 학습셋 폴더들 (첫 번째가 새 전처리 결과를 쓸 곳)")
    ap.add_argument("--raw", default=None, help="원본 촬영일 폴더들이 있는 경로 (라벨링 전처리용)")
    a = ap.parse_args()

    # ★ paths·methods 는 임포트 시점에 환경변수를 한 번 읽는다. **임포트보다 먼저** 정한다.
    if a.primary:
        os.environ["ALGAE_PRIMARY"] = a.primary

    from v9.api import payload

    # 산출도 표본도 없으면 화면이 빈 껍데기가 된다. 표본은 make.py 가 언제든 다시
    # 만들 수 있으므로 git 에서 뺐고(.gitignore), 없으면 여기서 한 번 만든다.
    if a.demo or payload.source_of()[0] == "none":
        from v9.demo import make
        if not a.demo:
            print("  색인도 표본도 없습니다 — 표본을 먼저 만듭니다.")
        make.main()

    from v8.learn import trainapp, webapp
    from v8.service import methods
    from v8.viewer import server as viewer
    from v9.api.server import serve
    from v9.paths import DATA, PORT

    print("  주 판정 — %s" % methods.get(methods.PRIMARY)["label"])
    print("  자료     — %s" % DATA)
    # 곁 화면 셋의 폴더 설정 — 예전 .bat 인자가 하던 일
    webapp.init(roots=a.label_root, raw=a.raw)
    trainapp.init(roots=a.label_root)
    viewer.init()
    if a.host != "127.0.0.1":
        print("  ⚠ 인증이 없습니다 — 사내망 안에서만 여십시오.")
    serve(port=a.port or PORT, host=a.host, open_browser=not a.no_open)


if __name__ == "__main__":
    main()
