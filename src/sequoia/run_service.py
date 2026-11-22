# -*- coding: utf-8 -*-
"""서비스(greenalgae) 단계를 Sequoia 변환본에 그대로 돌리는 얇은 실행기.

서비스 코드는 고치지 않는다. 바꾸는 것은 **실행 시점 상수 하나**뿐이다.

    MIN_FLIGHT_ALT  (capture.py · pose/mosaic.py = 300 m)
        대청호 비행(GPS 고도 ~478 m)에 맞춘 "지상 프레임" 기준이다. 낙동강 비행은 GPS 고도가
        145~162 m 라 그대로 두면 전 프레임이 지상으로 버려진다. --min-alt 로 바꾼다.

나머지(수면 높이 --water-h, 경로 --raw/--out, 단계 --stage)는 서비스 CLI 인자로 넘긴다.

    python src/sequoia/run_service.py --min-alt 100 sfm -- 20261007 --raw <변환 루트> --out <sfm> --stage track
    python src/sequoia/run_service.py --min-alt 100 build -- 20261007 --sfm-dir <sfm> --out <out>

환경변수 ALGAE_TEAM_ROOT 로 서비스 저장소 위치를 바꿀 수 있다 (기본 .worktrees/team-final).
"""
from __future__ import annotations

import argparse
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TEAM = os.environ.get("ALGAE_TEAM_ROOT", os.path.join(ROOT, ".worktrees", "team-final"))

STEPS = {
    "sfm": "greenalgae/pose/sfm.py",
    "build": "greenalgae/build.py",
    "infer": "greenalgae/detect/infer.py",
    "preprocess": "greenalgae/learn/preprocess.py",
}


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-alt", type=float, required=True,
                    help="지상 프레임 기준 GPS 고도 (m). 비행 고도 분포를 보고 정한다")
    ap.add_argument("step", choices=sorted(STEPS))
    ap.add_argument("rest", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    rest = a.rest[1:] if a.rest[:1] == ["--"] else a.rest

    sys.path.insert(0, TEAM)
    sys.path.insert(0, os.path.join(TEAM, "greenalgae", "pose"))
    import greenalgae.capture as capture
    capture.MIN_FLIGHT_ALT = a.min_alt
    import mosaic                                  # sfm.py 가 `import mosaic as M` 로 쓰는 사본
    mosaic.MIN_FLIGHT_ALT = a.min_alt
    print("[run_service] MIN_FLIGHT_ALT = %.1f m (서비스 기본 300)" % a.min_alt)

    script = os.path.join(TEAM, STEPS[a.step])
    sys.argv = [script] + rest
    os.chdir(TEAM)
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
