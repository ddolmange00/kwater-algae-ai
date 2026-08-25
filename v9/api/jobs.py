# -*- coding: utf-8 -*-
"""오래 걸리는 작업 — 스컴 후처리.

화면이 눌러서 시작하고, 진행을 물어보고, 끝나면 색인이 새로 구워져 있게 한다.

## 왜 화면에 붙였나

스컴 후처리는 `녹조스컴.bat` 으로만 돌릴 수 있었다. 그런데 이것은 **판정 산출물을
고치는 일**이라 대응 화면을 보다가 "이 날은 흰 스컴이 빠졌네" 를 알아차린 사람이
바로 돌려야 한다. 명령창을 따로 열게 하면 그 순간에 안 돌린다.

## 무엇을 하는가 — `v8/scum/apply.py` 를 그대로 부른다

    ① 굽기 읽기        v8/out/<날짜>/{map_rgb, score, ai}.tif
    ② 고정마스크 맞추기 도로·호수
    ③ 스컴 찾기        가시광 짙은흰색 ∩ 호수 − 도로
    ④ 판정에 심기      판정이 **비워 둔 흰 구멍만** 채운다
    ⑤ 색인·경보 재빌드

로직을 여기로 옮기지 않는다 — 명령창으로 돌린 결과와 화면으로 돌린 결과가 갈리면
안 되기 때문이다 (학습앱이 `train.py` 를 하위 프로세스로 부르는 것과 같은 태도).

## 한 번에 하나만

굽기·색인이 같은 파일을 만지므로 동시에 두 개가 돌면 산출이 섞인다.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading

from v9.paths import ROOT

_LOCK = threading.Lock()
_JOB = {"state": "idle", "date": None, "mode": None, "log": [], "rc": None}
_MAX_LOG = 400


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


def start(date, restore=False):
    """스컴 후처리를 하위 프로세스로 시작. 이미 돌고 있으면 그대로 둔다."""
    with _LOCK:
        if _JOB["state"] == "running":
            return dict(_JOB, error="이미 %s 를 처리하고 있습니다" % _JOB["date"])
        _JOB.update(state="running", date=date,
                    mode="restore" if restore else "apply", log=[], rc=None)

    cmd = [sys.executable, os.path.join(ROOT, "v8", "scum", "apply.py"), date]
    if restore:
        cmd.append("--restore")

    def run():
        try:
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
            p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True,
                                 encoding="utf-8", errors="replace", bufsize=1)
            for line in p.stdout:
                _push(line.rstrip())
            rc = p.wait()
            with _LOCK:
                _JOB.update(state="done" if rc == 0 else "error", rc=rc)
        except Exception as e:                      # 화면이 영영 「돌는 중」에 머물지 않게
            _push("실행하지 못했습니다 — %s" % e)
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
            "demo": bool(idx.get("demo")),
            "can": has_ai and not idx.get("demo"),
            "done": done,
            "why": ("표본에는 굽기가 없습니다" if idx.get("demo")
                    else None if has_ai
                    else "이 촬영일은 AI 판정을 아직 안 구웠습니다 (v8/detect/infer.py)"),
        })
    return out
