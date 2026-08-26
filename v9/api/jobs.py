# -*- coding: utf-8 -*-
"""오래 걸리는 작업 — 산출 · AI 판정 · 색인 · 스컴 후처리.

화면이 눌러서 시작하고, 진행을 물어보고, 끝나면 색인이 새로 구워져 있게 한다.

## 왜 화면에 붙였나

예전에는 스컴 후처리만 화면에서 돌릴 수 있었고, 산출(`v8/build.py`)·AI 판정
(`v8/detect/infer.py`)·색인(`v8/index.py`)은 명령창이었다. 현장 PC 에서는 촬영일
폴더를 넣은 사람이 그 자리에서 산출까지 돌려야 한다 — 명령창을 따로 열게 하면
그 순간에 안 돌린다. 그래서 넷을 같은 자리(사이드바 「산출 › 촬영일」)에서 돌린다.

## 무엇을 하는가 — 스크립트를 **하위 프로세스로 그대로** 부른다

    sfm       v8/pose/sfm.py <날짜> --raw <원본> --out <sfm>   ⓪ 자세 (poses.npz · 약 1분 · torch GPU/CPU)
    build     v8/build.py <날짜>            ① 산출 (정사영상 · 지수 · 보기용 RGB)
    rgbview   v8/compose/rgbview.py <날짜>   ①' 보기용 RGB 만 다시 (옛 굽기에 없을 때 · 3~5분)
    infer     v8/detect/infer.py <날짜>     ② AI 판정
    index     v8/index.py <날짜>            ③ 색인 · 경보
    scum      v8/scum/apply.py <날짜>       ④ 스컴 후처리 (색인 재빌드 포함)
    restore   v8/scum/apply.py <날짜> --restore

로직을 여기로 옮기지 않는다 — 명령창으로 돌린 결과와 화면으로 돌린 결과가 갈리면
안 되기 때문이다 (학습앱이 `train.py` 를 하위 프로세스로 부르는 것과 같은 태도).
주 판정(`ALGAE_PRIMARY`)은 환경변수로 하위 프로세스에 그대로 내려간다.

## 원클릭 (`auto`) — 없는 단계만 골라 순서대로 (2026-08-27)

    plan(date)   →  ["sfm", "build", "infer", "index", "scum"] 중 필요한 것
                    sfm 이 없으면 sfm 부터 · 앞 단계를 새로 하면 뒤 단계도 다시
                    스컴 후처리는 **지역 호수 마스크가 있을 때만** 끼운다 (없으면 화면이 마스킹 화면으로 안내)
    start_auto(date)  같은 러너에서 하위 프로세스를 차례로 — 하나가 실패하면 거기서 멈춘다

## 한 번에 하나만

산출·색인이 같은 파일을 만지므로 동시에 두 개가 돌면 산출이 섞인다.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading

from v8 import paths
from v8.paths import RAW_ROOT, SFM_DIR
from v9.paths import ROOT

KINDS = {
    "sfm":     ("SfM 자세",      ("v8", "pose", "sfm.py")),
    "build":   ("합성",          ("v8", "build.py")),
    "rgbview": ("보기용 RGB",     ("v8", "compose", "rgbview.py")),
    "infer":   ("AI 판정",       ("v8", "detect", "infer.py")),
    "index":   ("색인",          ("v8", "index.py")),
    "scum":    ("스컴 보정",     ("v8", "scum", "apply.py")),
    "restore": ("스컴 되돌리기", ("v8", "scum", "apply.py")),
}

AUTO_ORDER = ("sfm", "build", "infer", "index", "scum")
STEP_NOTE = {                                    # 화면 확인 창에 쓰는 소요 시간
    "sfm":   "SfM 자세 — 특징점 매칭 · 번들조정 · 확인용 지도 (약 1분 · GPU 있으면 GPU, 없어도 비슷)",
    "build": "합성 — 정사영상 · 지수 · 보기용 RGB (수십 분)",
    "infer": "AI 판정 (1.5~3분 · GPU)",
    "index": "색인 · 경보 (수 초)",
    "scum":  "스컴 후처리 — 호수 마스크로 흰 스컴 되찾기 (수 초 ~ 1분)",
}

_LOCK = threading.Lock()
_JOB = {"state": "idle", "kind": None, "label": None, "date": None,
        "log": [], "rc": None, "steps": [], "step": 0}
_MAX_LOG = 400


def python():
    """설치.bat 이 만든 .venv 가 있으면 그것 — torch·rasterio 가 거기 들어 있다."""
    v = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
    return v if os.path.exists(v) else sys.executable


def status():
    with _LOCK:
        j = dict(_JOB)
        j["log"] = list(_JOB["log"])
        return j


def _push(line):
    with _LOCK:
        _JOB["log"].append(line)
        if len(_JOB["log"]) > _MAX_LOG:
            del _JOB["log"][:len(_JOB["log"]) - _MAX_LOG]


def command(kind, date):
    label, rel = KINDS[kind]
    cmd = [python(), os.path.join(ROOT, *rel), date]
    if kind == "restore":
        cmd.append("--restore")
    if kind == "sfm":
        # sfm.py 의 기본 경로(./sfm · mosaic.DEFAULT_RAW)는 지역 프로필을 모른다 — 활성 지역 것을 준다
        cmd += ["--raw", RAW_ROOT, "--out", SFM_DIR]
    return label, cmd


def has_mask():
    """활성 지역의 호수 마스크가 있나 — 스컴 후처리의 전제."""
    return os.path.exists(paths.mask_tif("lake"))


def plan(date):
    """원클릭이 돌릴 단계 — 없는 것만, 순서대로. 앞 단계를 새로 하면 그 뒤도 다시 한다."""
    o = os.path.join(paths.OUT_DIR, date)
    have = {
        "sfm":   os.path.exists(os.path.join(SFM_DIR, date, "poses.npz")),
        "build": os.path.exists(os.path.join(o, "score.tif")),
        "infer": os.path.exists(os.path.join(o, "ai.tif")),
        "index": os.path.exists(paths.index_json(date)),
        "scum":  os.path.exists(os.path.join(o, "ai_orig.tif")),
    }
    steps, redo = [], False
    for k in ("sfm", "build", "infer"):
        if k == "infer" and paths.PRIMARY != "ai":
            continue
        if redo or not have[k]:
            steps.append(k); redo = True
    steps.append("index")                              # 색인은 늘 다시 — 수 초다
    if paths.PRIMARY == "ai" and has_mask() and (redo or not have["scum"]):
        steps.append("scum")
    return steps


def start(kind, date):
    """산출 작업을 하위 프로세스로 시작. 이미 돌고 있으면 그대로 둔다."""
    if kind == "auto":
        return start_auto(date)
    if kind not in KINDS:
        return dict(status(), error="모르는 작업 — %s" % kind)
    label, cmd = command(kind, date)
    return start_cmd(kind, label, date, cmd)


def start_auto(date):
    """원클릭 — plan(date) 의 단계를 한 러너에서 차례로."""
    steps = plan(date)
    if not os.path.isdir(os.path.join(RAW_ROOT, date)) and "sfm" in steps:
        return dict(status(), error="%s — 원본 폴더가 없다" % date)
    seq = [(KINDS[k][0], command(k, date)[1]) for k in steps]
    return start_cmd("auto", "원클릭 " + " → ".join(KINDS[k][0] for k in steps), date, seq, steps=steps)


def start_cmd(kind, label, target, cmd, steps=None):
    """임의 명령을 같은 러너로 — 설치 마법사의 pip 가 쓴다 (한 번에 하나 · 로그 · 레일 표시).

    `cmd` 가 [(라벨, 명령), …] 이면 차례로 돌린다 (원클릭). 하나가 실패하면 거기서 멈춘다.
    """
    seq = cmd if (cmd and isinstance(cmd[0], (tuple, list))) else [(label, cmd)]
    with _LOCK:
        if _JOB["state"] == "running":
            return dict(_JOB, log=list(_JOB["log"]),
                        error="%s %s 진행 중 · 끝난 뒤 실행" % (_JOB["date"], _JOB["label"]))
        _JOB.update(state="running", kind=kind, label=label, date=target, log=[], rc=None,
                    steps=list(steps or []), step=0)

    def run():
        try:
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
            rc = 0
            for si, (lb, c) in enumerate(seq, 1):
                if len(seq) > 1:
                    _push("")
                    _push("━━ %d/%d %s ━━" % (si, len(seq), lb))
                    with _LOCK:
                        _JOB.update(step=si, label="원클릭 %d/%d %s" % (si, len(seq), lb))
                _push("$ " + " ".join(os.path.relpath(x, ROOT) if os.path.isabs(x) and x.startswith(ROOT) else x
                                      for x in c))
                p = subprocess.Popen(c, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", bufsize=1)
                for line in p.stdout:
                    _push(line.rstrip())
                rc = p.wait()
                _push("끝 · 종료 코드 %d" % rc if rc else "끝")
                if rc:
                    if len(seq) > 1:
                        _push("⚠ %s 실패 — 뒤 단계(%s)는 돌리지 않는다"
                              % (lb, " → ".join(x[0] for x in seq[si:]) or "없음"))
                    break
            with _LOCK:
                _JOB.update(state="done" if rc == 0 else "error", rc=rc)
        except Exception as e:                      # 화면이 영영 「진행 중」에 머물지 않게
            _push("실행 실패 — %s" % e)
            with _LOCK:
                _JOB.update(state="error", rc=-1)

    threading.Thread(target=run, daemon=True).start()
    return status()


def scummable(dates, index_of):
    """스컴을 돌릴 수 있는 촬영일 — **AI 판정이 있어야 한다.**

    후처리는 `ai.tif` 의 흰 구멍을 채우는 일이라, AI 판정을 아직 안 구운 날에는
    채울 대상이 없다. 화면이 그 사유를 그대로 보여 준다.
    """
    from v9.paths import OUT_DIR
    out = []
    for d in dates:
        idx = index_of(d) or {}
        has_ai = os.path.exists(os.path.join(OUT_DIR, d, "ai.tif"))
        done = os.path.exists(os.path.join(OUT_DIR, d, "ai_orig.tif"))
        out.append({
            "date": d,
            "can": has_ai,
            "done": done,
            "why": None if has_ai else "AI 판정 미산출 (산출 › 촬영일 에서 실행)",
        })
    return out
