# -*- coding: utf-8 -*-
"""호수 마스크 — 화면(모델 › 후처리)이 묻고 시키는 것.

    GET  /api/mask                          마스크·위성 배경·초안·이력·촬영일별 후처리 상태
    GET  /api/mask/editor?mode=&date=       편집기 HTML (그 자리에서 만든다 · 저장은 POST /api/mask 로)
    POST /api/mask        {png, date}       편집기가 그린 PNG → 스냅숏 · 저장 · 검출 델타
    POST /api/mask/restore {which}          스냅숏으로 되돌린다 (델타 포함)
    POST /api/mask/bake    {force}          위성 배경 굽기 (작업 러너 · 네트워크)
    POST /api/mask/apply                    스컴 후처리 전체 재적용 (작업 러너) → 현황 「AI + 스컴 후처리」

로직은 전부 `v8/scum/` 에 있다 (`mask.py` · `basemap.py` · `delta.py`). 여기는 그것을
HTTP 로 감싸기만 한다 — 명령창으로 한 것과 화면으로 한 것이 갈리면 안 된다.
"""
from __future__ import annotations

import base64
import json
import os
import time

from v8 import paths
from v8.scum import basemap, delta as _delta, mask
from v9.api import jobs
from v9.paths import ROOT

UPLOAD = os.path.join(mask.EDITOR_DIR, "%s_upload.png")


def _rel(p):
    return os.path.relpath(p, ROOT) if os.path.abspath(p).startswith(os.path.abspath(ROOT)) else p


def status(scum_dates=None):
    p = paths.mask_tif("lake")
    ok = os.path.exists(p)
    lake = {"ok": ok, "path": _rel(p)}
    if ok:
        st = os.stat(p)
        lake.update(ha=mask._ha(p), at=time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)))
    draft = None
    dp = os.path.join(mask.fixed_dir(), "lake_draft.json")
    if os.path.exists(dp):
        try:
            with open(dp, encoding="utf-8") as f:
                draft = json.load(f)
        except (OSError, ValueError):
            draft = None
    return {
        "region": {"id": paths.REGION, "name": paths.REGION_NAME},
        "lake": lake,
        "basemap": basemap.status(),
        "draft": draft,
        "history": mask.history(),
        "records": mask.records(),
        "delta_dates": _delta.dates_available(),
        "dates": scum_dates or [],
        "scum": {"white": paths.SCUM_WHITE, "exg": paths.SCUM_EXG, "value": paths.SCUM_VALUE},
        "job": jobs.status(),
    }


def editor_html(mode="current", date=None):
    """편집기를 만들어 그 HTML 을 돌려준다. 배경이 없으면 굽는다 (네트워크 · 15초)."""
    out = mask.editor(date=date or None, use_draft=(mode == "draft"),
                      post_url="/api/mask", log=lambda *a: None)
    with open(out, encoding="utf-8") as f:
        return f.read()


def save(body):
    """편집기가 보낸 PNG(data URL) → `mask.ingest`. 스냅숏 · 저장 · 검출 델타."""
    png = str(body.get("png") or "")
    if "," in png:
        png = png.split(",", 1)[1]
    if not png:
        return {"error": "PNG 가 없습니다"}
    try:
        raw = base64.b64decode(png)
    except ValueError:
        return {"error": "PNG 를 못 읽었습니다"}
    if jobs.status()["state"] == "running":
        return {"error": "다른 작업 진행 중 · 끝난 뒤 저장"}
    os.makedirs(mask.EDITOR_DIR, exist_ok=True)
    p = UPLOAD % paths.REGION
    with open(p, "wb") as f:
        f.write(raw)
    logs = []
    try:
        r = mask.ingest(p, date=body.get("date") or None, delta=True, log=logs.append)
    except SystemExit as e:
        return {"error": str(e), "log": logs}
    return {"ok": True, "ha": r["ha"], "prev": r["prev"], "delta": r["delta"], "log": logs}


def restore(which):
    logs = []
    try:
        r = mask.restore(which or "last", delta=True, log=logs.append)
    except SystemExit as e:
        return {"error": str(e), "log": logs}
    return {"ok": True, "ha": r["ha"], "file": r["file"], "delta": r["delta"], "log": logs}


def bake(force=False):
    """위성 배경을 작업 러너로 굽는다 — 네트워크를 타서 오래 걸릴 수 있다."""
    cmd = [jobs.python(), os.path.join(ROOT, "v8", "scum", "basemap.py")]
    try:
        cmd += ["--tif", mask.ref_tif()]
    except SystemExit:
        ds = _delta.dates_available()
        if not ds:
            return {"error": "격자를 정할 것이 없습니다 — 촬영일 하나를 먼저 합성하십시오"}
        cmd.append(ds[0])
    if force:
        cmd.append("--force")
    return jobs.start_cmd("mask_bake", "위성 배경 굽기", paths.REGION, cmd)


def apply_all():
    """스컴 후처리를 AI 판정이 있는 촬영일 전부에 다시 적용한다 (색인 재빌드 포함)."""
    cmd = [jobs.python(), os.path.join(ROOT, "v8", "scum", "apply.py"), "--all"]
    return jobs.start_cmd("scum_all", "스컴 후처리 (전체)", "전체", cmd)
