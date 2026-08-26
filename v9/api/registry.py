# -*- coding: utf-8 -*-
"""작업 목록 — 서버 안에서 돌고 있는 것 전부를 한 모양으로.

    전처리 · AI 사전 라벨    v8/learn/webapp.py   (_jobs · _aijobs)
    학습                     v8/learn/trainapp.py (JOB)
    산출 · AI 판정 · 색인 · 스컴   v9/api/jobs.py  (_JOB)

앱이 넷이던 때는 작업이 네 서버에 흩어져 있어서, 학습을 걸어 두고 녹조누리로 오면
학습이 도는지 화면 어디에도 없었다. 서버를 하나로 합친 뒤에는 작업이 **원래부터 한
프로세스 안**이라 남는 일은 보여 주는 것뿐이다 — 레일 맨 아래 「진행 중 N」 이 이
목록 하나를 3초마다 읽는다 (v9/app/js/jobsui.js).

한 줄의 모양:
    {id, kind, label, target, state, done, total, msg, page, cancel}
      state   running · done · error · idle · stopped · busy
      page    끝나면 어디로 가나 (label · train · dates)
      cancel  지금 중단할 수 있나
"""
from __future__ import annotations

from v8.learn import trainapp, webapp
from v9.api import jobs


def _pipeline():
    j = jobs.status()
    if j["state"] == "idle":
        return []
    n = len(j["log"])
    tail = next((l for l in reversed(j["log"]) if l.strip()), "")
    return [{"id": "pipe:" + (j["kind"] or "") + ":" + (j["date"] or ""),
             "kind": j["kind"], "label": j["label"], "target": j["date"],
             "state": j["state"], "done": 0, "total": 0,
             "msg": tail if j["state"] != "running" or n else "시작…",
             "page": ("wizard" if j["kind"] == "pip"
                      else "mask" if j["kind"] in ("mask_bake", "mask_cut", "mask_reset", "scum_all") else "dates"),
             "cancel": False}]


def all_jobs():
    rows = []
    for fn in (webapp.jobs_all, trainapp.jobs_all, _pipeline):
        try:
            rows.extend(fn())
        except Exception as e:                  # 한 모듈이 죽어도 목록은 나와야 한다
            rows.append({"id": "err:" + fn.__module__, "kind": "err", "label": "작업 목록",
                         "target": fn.__module__, "state": "error", "done": 0, "total": 0,
                         "msg": str(e), "page": None, "cancel": False})
    for r in rows:
        t = r.get("total") or 0
        r["pct"] = round(100.0 * r.get("done", 0) / t, 1) if t else None
    running = [r for r in rows if r["state"] == "running"]
    return {"jobs": rows, "running": len(running)}


def cancel(job_id):
    if job_id.startswith("train:"):
        return trainapp.cancel(job_id)
    if job_id.startswith("ai:") or job_id.startswith("pre:"):
        return webapp.cancel(job_id)
    return {"error": "중단 불가 · 산출 작업은 끝날 때까지 대기"}
