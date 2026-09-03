# -*- coding: utf-8 -*-
"""녹조누리 — 화면 하나 · 서버 하나.

    python web/serve.py                    AI 판정      →  http://127.0.0.1:8014/
    python web/serve.py --primary ndci     규칙식 (legacy) →  http://127.0.0.1:8015/
    python web/serve.py --port 9000 --no-open
    python web/serve.py --host 0.0.0.0     →  ⚠ 인증이 아직 없습니다

    python web/serve.py --label-root ./dataset ./dataset_pending   라벨링이 읽을 폴더 (기본: 지역 프로필)
    python web/serve.py --raw D:/원본/daecheong_2023               원본 촬영일 폴더 (기본: 지역 프로필)
    ALGAE_REGION=nakdong python web/serve.py                      지역 프로필 무시하고 그 지역으로

지역(수역)은 config/regions.json 이 정한다 (greenalgae/regions.py). 화면 상단의 지역 칩이나 설정 › 지역에서
바꾸면 서버가 종료 코드 3 으로 나가고, 이 파일의 감독 루프가 같은 창에서 다시 띄운다 —
경로가 import 시점 상수라서 그것이 유일하게 깨끗한 길이다.

한 서버에 화면 넷이 다 있다 — 현장(현황·경보·대응·이력) · 산출 · 모델(라벨링·학습·
진단 뷰어) · 설정. 2026-08-26 이전에는 라벨링.bat(:8765) · 학습.bat(:8770) ·
진단뷰어.bat(:8011) 이 따로 있었고, 그 셋의 화면 폴더와 서버 껍데기는 물러났다.
라우팅은 각 모듈의 `dispatch()` 로 남아 이 서버가 `/api/label|train|viewer/…` 로 넘긴다.

산출·판정·눈금·경보는 전부 greenalgae 을 그대로 부른다 — 이 파일이 갖는 것은 화면 한 겹뿐이다.

산출 → 판정 → 색인 → 화면 순서다. 명령으로도, 화면(산출 › 촬영일)에서도 돌릴 수 있다:

    python greenalgae/build.py 20221013              ① 산출
    python greenalgae/detect/infer.py 20221013       ② AI 판정 (--primary ai 로 볼 때만)
    python greenalgae/index.py --primary ai          ③ 색인·경보
    python web/serve.py --primary ai          ④ 화면

산출이 하나도 없으면 **빈 상태**로 뜬다 — 표본(지어낸 값)은 두지 않는다 (2026-08-27).
화면은 산출 › 촬영일로 착지하고, 거기서 구우면 채워진다.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from greenalgae.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()


RESTART_CODE = 3


def supervise():
    """감독 루프 — 실제 서버는 자식 프로세스다. 자식이 종료 코드 3 으로 나오면(지역 전환·경로
    수정) 같은 인자로 다시 띄운다. 같은 콘솔·같은 .bat 창 안에서 돈다."""
    env = dict(os.environ, ALGAE_SUPERVISED="1")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    first = True
    while True:
        if not first:
            env["ALGAE_NO_OPEN"] = "1"          # 다시 뜰 때 브라우저 탭을 또 열지 않는다
        try:
            rc = subprocess.call([sys.executable] + sys.argv, env=env, cwd=root)
        except KeyboardInterrupt:
            return 0
        if rc != RESTART_CODE:
            return rc
        print("\n  지역 전환 — 다시 띄웁니다.\n")
        first = False


def main():
    if os.environ.get("ALGAE_SUPERVISED") != "1":
        sys.exit(supervise())

    ap = argparse.ArgumentParser(description="녹조누리 — 드론 다중분광 녹조 대응 화면 (서버 하나)")
    ap.add_argument("--primary", default=None, choices=("ndci", "ai"),
                    help="경보·지시가 따르는 판정 (기본 ai · 포트와 자료 폴더가 갈린다)")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    ap.add_argument("--label-root", nargs="+", default=None, metavar="폴더",
                    help="라벨링·학습이 읽을 학습셋 폴더들 (첫 번째가 새 전처리 결과를 쓸 곳)")
    ap.add_argument("--raw", default=None, help="원본 촬영일 폴더들이 있는 경로 (라벨링 전처리용)")
    a = ap.parse_args()

    # ★ paths·methods 는 임포트 시점에 환경변수를 한 번 읽는다. **임포트보다 먼저** 정한다.
    if a.primary:
        os.environ["ALGAE_PRIMARY"] = a.primary

    from greenalgae import regions
    regions.ensure()                 # config/regions.json · 저장 폴더(root) — 없으면 첫 실행 때 만든다

    from web.api import payload

    # 색인이 없으면 빈 상태 — 화면이 산출 › 촬영일로 착지한다 (web/app/js/app.js:boot)
    if payload.source_of()[0] == "none":
        print("  색인이 없습니다 — 빈 상태로 띄웁니다 (산출 › 촬영일에서 구우십시오).")

    from greenalgae import paths as gpaths
    from greenalgae.learn import trainapp, webapp
    from greenalgae.service import methods
    from greenalgae.viewer import server as viewer
    from web.api.server import serve
    from web.paths import DATA, PORT

    print("  지역     — %s (%s)" % (gpaths.REGION_NAME, gpaths.REGION))
    print("  주 판정 — %s" % methods.get(methods.PRIMARY)["label"])
    print("  자료     — %s" % DATA)
    # 곁 화면 셋의 폴더 — 지역 프로필이 기본, 인자가 있으면 그것
    webapp.init(roots=a.label_root or gpaths.REGION_DATASET, raw=a.raw or gpaths.RAW_ROOT)
    trainapp.init(roots=a.label_root)
    viewer.init()
    if a.host != "127.0.0.1":
        print("  ⚠ 인증이 없습니다 — 사내망 안에서만 여십시오.")
    serve(port=a.port or PORT, host=a.host,
          open_browser=not a.no_open and not os.environ.get("ALGAE_NO_OPEN"))


if __name__ == "__main__":
    main()
