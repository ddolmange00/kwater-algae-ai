# -*- coding: utf-8 -*-
"""물 마스크 — 화면(모델 › 후처리)이 묻고 시키는 것.

    GET  /api/mask                          마스크·위성 배경·초안·이력·촬영일별 후처리 상태
    GET  /api/mask/preview                  위성 배경 위에 마스크를 얹은 그림 (JPEG · 화면 미리보기)
    POST /api/mask/extent  {w,s,e,n}        마스킹 범위 (지도에서 그린 사각형 · WGS84) 저장
    POST /api/mask/cut                      위성에서 자르기 — 작업 러너 (배경 받기 → 절단 → 델타 · 진행이 로그로 흐른다)
    POST /api/mask/reset                    처음부터 — 범위·배경·마스크·이력 삭제 + 후처리 되돌리기(작업)
    POST /api/mask/recut                    (명령창과 같은 동기 절단 · 화면은 안 쓴다)

## 단계 — 서버가 정하고 화면은 그린다

    extent   범위가 없다                         → 범위 잡기
    cut      범위는 있는데 마스크가 없거나 격자가 다르다 → 위성에서 자르기
    apply    마스크는 있는데 반영 안 된 촬영일이 있다   → 2차 수정 · 후처리에 적용
    done     전 촬영일 반영됨                     → 관리 (2차 수정 · 범위 다시 · 다시 적용)

「반영됨」은 그 촬영일의 scum.tif 가 마스크보다 나중에 쓰였는가로 본다 — 마스크를 고치면
전부 「적용 필요」로 돌아간다. 화면이 따로 세지 않는다.
    GET  /api/mask/editor?mode=&date=       편집기 HTML (그 자리에서 만든다 · 저장은 POST /api/mask 로)
    POST /api/mask        {png, date}       편집기가 그린 PNG → 스냅숏 · 저장 · 검출 델타
    POST /api/mask/restore {which}          스냅숏으로 되돌린다 (델타 포함)
    POST /api/mask/bake    {force}          위성 배경 영상 생성 (작업 러너 · 네트워크)
    POST /api/mask/apply                    스컴 후처리 전체 재적용 (작업 러너) → 현황 「AI + 스컴 후처리」

로직은 전부 `greenalgae/scum/` 에 있다 (`mask.py` · `basemap.py` · `delta.py`). 여기는 그것을
HTTP 로 감싸기만 한다 — 명령창으로 한 것과 화면으로 한 것이 갈리면 안 된다.
"""
from __future__ import annotations

import base64
import json
import os
import time

from greenalgae import paths, raster
from greenalgae.scum import basemap, delta as _delta, mask
from web.api import jobs
from web.paths import ROOT

UPLOAD = os.path.join(mask.EDITOR_DIR, "%s_upload.png")


def _rel(p):
    return os.path.relpath(p, ROOT) if os.path.abspath(p).startswith(os.path.abspath(ROOT)) else p


def status(scum_dates=None):
    p = paths.mask_tif("lake")
    ok = os.path.exists(p)
    lake = {"ok": ok, "path": _rel(p)}
    mask_mtime = os.path.getmtime(p) if ok else 0.0
    if ok:
        st = os.stat(p)
        lake.update(ha=mask._ha(p), at=time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)))
    # 촬영일별 반영 여부 — scum.tif 가 마스크보다 나중이면 반영됨
    dates = []
    for d in (scum_dates or []):
        sp = paths.scum_tif(d["date"])
        t = os.path.getmtime(sp) if os.path.exists(sp) else 0.0
        done = t > 0                      # 후처리가 실제로 심어져 있나 — scum.tif 가 있다 (되돌리면 지워진다)
        applied = done and t >= mask_mtime and ok
        dates.append(dict(d, done=done, applied=applied, stale=done and not applied,
                          applied_at=time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else None))
    draft = None
    dp = os.path.join(mask.fixed_dir(), "lake_draft.json")
    if os.path.exists(dp):
        try:
            with open(dp, encoding="utf-8") as f:
                draft = json.load(f)
        except (OSError, ValueError):
            draft = None
    ext = basemap.load_extent()
    grid = None
    try:
        g = basemap.extent_grid(ext) if ext else raster.grid(basemap.basemap_tif())
        grid = {"W": g[4], "H": g[3], "res": g[0], "km2": round(g[3] * g[4] * g[0] * g[0] / 1e6, 2)}
    except Exception:
        grid = None
    if not ext:
        stage = "extent"
    elif not ok or not basemap.same_grid(p, basemap.extent_grid(ext)):
        stage = "cut"
    elif any(d["can"] and not d["applied"] for d in dates):
        stage = "apply"
    else:
        stage = "done"
    return {
        "stage": stage,
        "region": {"id": paths.REGION, "name": paths.REGION_NAME,
                   "center": paths.REGION_CENTER, "zoom": paths.REGION_ZOOM},
        "extent": ext,
        "grid": grid,
        "lake": lake,
        "basemap": dict(basemap.status(), cite=basemap.SOURCES[basemap.DEFAULT_SOURCE]["cite"],
                        bounds=basemap.bounds_wgs84(),
                        current=(bool(ext) and basemap.same_grid(basemap.basemap_tif(), basemap.extent_grid(ext)))
                                if ext else os.path.exists(basemap.basemap_tif())),
        "draft": draft,
        "history": mask.history(),
        "records": mask.records(),
        "delta_dates": _delta.dates_available(),
        "dates": dates,
        "scum": {"white": paths.SCUM_WHITE, "exg": paths.SCUM_EXG, "value": paths.SCUM_VALUE},
        "job": jobs.status(),
    }


def editor_html(mode="current", date=None):
    """편집기를 만들어 그 HTML 을 돌려준다. 배경이 없으면 생성한다 (네트워크 · 15초)."""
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


def set_extent(body):
    """지도에서 그린 사각형을 범위로 저장한다. 다음 「위성에서 자르기」가 이 격자로 배경 영상을 생성한다."""
    try:
        vals = [float(body.get(k)) for k in ("w", "s", "e", "n")]
    except (TypeError, ValueError):
        return {"error": "w · s · e · n 이 필요합니다"}
    try:
        g = basemap.save_extent(*vals)
    except SystemExit as e:
        return {"error": str(e)}
    return {"ok": True, "extent": basemap.load_extent(),
            "grid": {"W": g[4], "H": g[3], "res": g[0], "km2": round(g[3] * g[4] * g[0] * g[0] / 1e6, 2)}}


def cut():
    """위성에서 자르기를 작업 러너로 — 배경 받기(타일 n/N) → 절단 ①~⑦ → 델타가 로그로 흐른다."""
    if not basemap.load_extent():
        return {"error": "범위가 없습니다 — 먼저 지도에서 사각형을 그리십시오"}
    cmd = [jobs.python(), os.path.join(ROOT, "greenalgae", "scum", "mask.py"), "--recut"]
    return jobs.start_cmd("mask_cut", "위성에서 자르기", paths.REGION, cmd)


def reset():
    """처음부터 — 범위·배경·마스크·초안·이력·편집기 캐시를 지우고, 후처리를 되돌린다 (작업)."""
    import shutil
    if jobs.status()["state"] == "running":
        return {"error": "다른 작업 진행 중 · 끝난 뒤 실행"}
    fd = mask.fixed_dir()
    gone = []
    for name in ("extent.json", "lake_mask.tif", "lake_draft.json", "esri_base.tif",
                 "esri_base.tif.json", "ATTRIBUTION.txt"):
        q = os.path.join(fd, name)
        if os.path.exists(q):
            os.remove(q); gone.append(name)
    for d in (mask.history_dir(), mask.EDITOR_DIR):
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True); gone.append(os.path.basename(d) + "/")
    # 후처리 되돌리기 + 색인 재빌드 — 판정이 있는 촬영일이 없으면 작업 없이 끝
    if not any(os.path.exists(paths.ai_tif(d)) for d in _delta.dates_available()):
        return {"ok": True, "removed": gone, "job": None}
    cmd = [jobs.python(), os.path.join(ROOT, "greenalgae", "scum", "apply.py"), "--all", "--restore"]
    r = jobs.start_cmd("mask_reset", "처음부터 · 후처리 되돌리기", paths.REGION, cmd)
    return {"ok": True, "removed": gone, "job": r}


def recut():
    """위성 배경에서 자동으로 잘라 마스크로 앉힌다 — 사람은 그 위에서 2차 수정만 한다."""
    if jobs.status()["state"] == "running":
        return {"error": "다른 작업 진행 중 · 끝난 뒤 실행"}
    logs = []
    try:
        r = mask.recut(delta=True, log=logs.append)
    except SystemExit as e:
        return {"error": str(e), "log": logs}
    return {"ok": True, "ha": r["ha"], "prev": r["prev"], "delta": r["delta"], "log": logs}


def preview(maxdim=1400):
    """위성 배경 + 마스크(파랑 반투명 · 윤곽) → JPEG bytes. 배경이 없으면 None.

    마스크가 무엇인지 말로 설명하는 것보다 그림 한 장이 빠르다 — 화면 첫 자리에 놓는다.
    마스크·배경 수정시각으로 캐시한다 (8 MB 배경을 매번 줄이지 않게).
    """
    import numpy as np
    from PIL import Image

    bp = basemap.basemap_tif()
    mp = paths.mask_tif("lake")
    if not os.path.exists(bp):
        return None
    sig = "%d_%d" % (int(os.path.getmtime(bp)), int(os.path.getmtime(mp)) if os.path.exists(mp) else 0)
    cp = os.path.join(mask.EDITOR_DIR, "preview_%s_%s.jpg" % (paths.REGION, sig))
    if os.path.exists(cp):
        with open(cp, "rb") as f:
            return f.read()

    from scipy.ndimage import binary_dilation, binary_erosion, zoom

    rgb = basemap.load()
    H, W = rgb.shape[:2]
    s = min(1.0, maxdim / float(max(H, W)))
    img = Image.fromarray(rgb)
    if s < 1.0:
        img = img.resize((int(W * s), int(H * s)), Image.BILINEAR)
    a = np.array(img).astype(np.float32)
    if os.path.exists(mp):
        m = mask.load("lake", raster.grid(bp))
        if s < 1.0:
            m = zoom(m.astype(np.float32), s, order=1) > 0.5
        m = m[:a.shape[0], :a.shape[1]]
        fill = np.zeros_like(m); fill[:m.shape[0], :m.shape[1]] = m
        edge = binary_dilation(fill ^ binary_erosion(fill), iterations=1)
        blue = np.array([30, 120, 255], np.float32)
        a[fill] = a[fill] * 0.62 + blue * 0.38
        a[edge] = blue
    out = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    os.makedirs(mask.EDITOR_DIR, exist_ok=True)
    for old in os.listdir(mask.EDITOR_DIR):
        if old.startswith("preview_%s_" % paths.REGION) and old != os.path.basename(cp):
            try:
                os.remove(os.path.join(mask.EDITOR_DIR, old))
            except OSError:
                pass
    out.save(cp, "JPEG", quality=82)
    with open(cp, "rb") as f:
        return f.read()


def restore(which):
    logs = []
    try:
        r = mask.restore(which or "last", delta=True, log=logs.append)
    except SystemExit as e:
        return {"error": str(e), "log": logs}
    return {"ok": True, "ha": r["ha"], "file": r["file"], "delta": r["delta"], "log": logs}


def bake(force=False):
    """위성 배경 영상을 작업 러너로 생성한다 — 네트워크를 타서 오래 걸릴 수 있다."""
    cmd = [jobs.python(), os.path.join(ROOT, "greenalgae", "scum", "basemap.py")]
    try:
        cmd += ["--tif", mask.ref_tif()]
    except SystemExit:
        ds = _delta.dates_available()
        if not ds:
            return {"error": "격자를 정할 것이 없습니다 — 촬영일 하나를 먼저 합성하십시오"}
        cmd.append(ds[0])
    if force:
        cmd.append("--force")
    return jobs.start_cmd("mask_bake", "위성 배경 영상 생성", paths.REGION, cmd)


def apply_all():
    """스컴 후처리를 AI 판정이 있는 촬영일 전부에 다시 적용한다 (색인 재빌드 포함)."""
    cmd = [jobs.python(), os.path.join(ROOT, "greenalgae", "scum", "apply.py"), "--all"]
    return jobs.start_cmd("scum_all", "스컴 후처리 (전체)", "전체", cmd)
