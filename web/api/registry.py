# -*- coding: utf-8 -*-
"""작업 목록 — 서버 안에서 돌고 있는 것 전부를 한 모양으로.

    전처리 · AI 사전 라벨    greenalgae/learn/webapp.py   (_jobs · _aijobs)
    학습                     greenalgae/learn/trainapp.py (JOB)
    산출 · AI 판정 · 색인 · 스컴   web/api/jobs.py  (_JOB)

앱이 넷이던 때는 작업이 네 서버에 흩어져 있어서, 학습을 걸어 두고 녹조누리로 오면
학습이 도는지 화면 어디에도 없었다. 서버를 하나로 합친 뒤에는 작업이 **원래부터 한
프로세스 안**이라 남는 일은 보여 주는 것뿐이다 — 레일 맨 아래 「진행 중 N」 이 이
목록 하나를 3초마다 읽는다 (web/app/js/jobsui.js).

한 줄의 모양:
    {id, kind, label, target, state, done, total, msg, page, cancel}
      state   running · done · error · idle · stopped · busy
      page    끝나면 어디로 가나 (label · train · dates)
      cancel  지금 중단할 수 있나
"""
from __future__ import annotations

from greenalgae.learn import trainapp, webapp
from web.api import jobs


def _page(kind):
    """끝나면 어디로 가나 — 산출 작업은 촬영일 표, 마스크·설치는 제 화면."""
    return ("wizard" if kind == "pip"
            else "mask" if kind in ("mask_bake", "mask_cut", "mask_reset", "scum_all") else "dates")


def _pipeline():
    """산출 쪽 줄 — **먼저 끝난 것 · 지금 도는 것 · 대기 중인 것** 셋을 다 낸다.

    대기열이 생기면서 「도는 것 하나」만 내면 배치 도중 3번째가 실패한 것을 화면이
    영영 못 본다 (다음 촬영일이 _JOB 을 덮어쓴다). 그래서 이력도 같이 낸다 —
    사람이 「지우기」로 지울 때까지 남는다.
    """
    j = jobs.status()
    rows = []
    for h in j.get("history") or []:
        rows.append({"id": h["id"], "kind": h["kind"], "label": h["label"], "target": h["target"],
                     "state": h["state"], "done": 0, "total": 0, "msg": h.get("msg") or "",
                     "page": _page(h["kind"]), "cancel": False})
    if j["state"] != "idle":
        n = len(j["log"])
        tail = next((l for l in reversed(j["log"]) if l.strip()), "")
        rows.append({"id": j["id"], "kind": j["kind"], "label": j["label"], "target": j["date"],
                     "state": j["state"], "done": 0, "total": 0,
                     "msg": tail if j["state"] != "running" or n else "시작…",
                     "page": _page(j["kind"]), "cancel": False})
    for i, q in enumerate(j.get("queue") or [], 1):
        rows.append({"id": q["id"], "kind": q["kind"], "label": q["label"], "target": q["target"],
                     "state": "busy", "done": 0, "total": 0, "msg": "대기 %d번째" % i,
                     "page": _page(q["kind"]), "cancel": True})
    return rows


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
    if job_id.startswith("pipe:"):
        return jobs.cancel(job_id)          # 대기 중인 것만 뺀다 (도는 것은 못 뺀다)
    return {"error": "중단 불가 · 산출 작업은 끝날 때까지 대기"}
