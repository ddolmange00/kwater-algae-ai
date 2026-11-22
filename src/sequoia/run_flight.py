# -*- coding: utf-8 -*-
"""Sequoia 비행 하나를 서비스 경로 끝까지: 변환 → SfM(track·solve) → 굽기 → AI 추론 → 요약 그림.

비행마다 루트를 따로 둔다(서비스 키가 YYYYMMDD 라 같은 날 비행끼리 섞이지 않게).

    data/07_sequoia/conv/<비행>/<날짜>/...   변환본
    data/07_sequoia/sfm/<비행>/<날짜>/...    자세
    data/07_sequoia/out/<비행>/<날짜>/...    산출물
    data/07_sequoia/logs/<비행>_<단계>.log

    python src/sequoia/run_flight.py 2026100715 --water-h 30 --min-alt 100
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TEAM = os.environ.get("ALGAE_TEAM_ROOT", os.path.join(ROOT, ".worktrees", "team-final"))
PY = os.path.join(TEAM, ".venv", "Scripts", "python.exe")
SEQ = os.path.join(ROOT, "data", "07_sequoia")


def run(cmd, log, env=None):
    print(">>", " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd)), flush=True)
    e = dict(os.environ, PYTHONIOENCODING="utf-8", **(env or {}))
    with open(log, "a", encoding="utf-8") as fp:
        r = subprocess.run(cmd, stdout=fp, stderr=subprocess.STDOUT, env=e)
    if r.returncode:
        raise SystemExit("실패 (%d): %s — %s" % (r.returncode, cmd[1:3], log))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("flight", help="비행 폴더 이름 YYYYMMDDHH (data/07_sequoia/raw/<이름>)")
    ap.add_argument("--water-h", type=float, required=True)
    ap.add_argument("--min-alt", type=float, required=True)
    ap.add_argument("--from", dest="start", default="convert",
                    choices=["convert", "sfm", "build", "infer", "look"])
    a = ap.parse_args()
    fl, date = a.flight, a.flight[:8]
    raw = os.path.join(SEQ, "raw", fl)
    conv, sfm, out = (os.path.join(SEQ, d, fl) for d in ("conv", "sfm", "out"))
    logs = os.path.join(SEQ, "logs")
    os.makedirs(logs, exist_ok=True)
    L = lambda s: os.path.join(logs, "%s_%s.log" % (fl, s))
    steps = ["convert", "sfm", "build", "infer", "look"]
    todo = steps[steps.index(a.start):]
    # 서비스의 밴드 정합 캐시는 날짜로만 키를 잡는다 → 같은 날 다른 비행이 남의 캐시를 쓴다. 매번 지운다.
    warp_cache = os.path.join(TEAM, "greenalgae", "reflect", "cache", "%s_warps.json" % date)

    def drop_cache():
        if os.path.exists(warp_cache):
            os.remove(warp_cache)
    drop_cache()
    svc = [PY, os.path.join(HERE, "run_service.py"), "--min-alt", str(a.min_alt)]
    env = {"ALGAE_RAW": conv}
    if "convert" in todo:
        run([PY, "-I", os.path.join(HERE, "convert.py"), raw, "--out", conv, "--date", date], L("convert"))
    if "sfm" in todo:
        for st in ("track", "solve"):
            run(svc + ["sfm", "--", date, "--raw", conv, "--out", sfm, "--water-h", str(a.water_h),
                       "--stage", st], L("sfm"))
    if "build" in todo:
        run(svc + ["build", "--", date, "--sfm-dir", sfm, "--out", out], L("build"), env)
    if "infer" in todo:
        run(svc + ["infer", "--", date, "--ckpt", os.path.join(TEAM, "runs", "unet-s42", "best.pt"),
                   "--no-cache", "--sfm-dir", sfm, "--out", out], L("infer"), env)
    if "look" in todo:
        run([PY, os.path.join(HERE, "quicklook.py"), os.path.join(out, date),
             os.path.join(out, "quicklook.png"), "%s 비행 · K %s" % (fl, "v0")], L("look"))
    drop_cache()
    print("완료:", os.path.join(out, date))


if __name__ == "__main__":
    main()
