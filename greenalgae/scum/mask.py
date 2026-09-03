# -*- coding: utf-8 -*-
"""물 마스크 — 위성 배경에서 초안을 뽑고, 사람이 다듬고, 좌표로 박아 둔다.

    python greenalgae/scum/mask.py                         편집기 — 지금 마스크(없으면 초안)를 위성 배경에 얹어 연다
    python greenalgae/scum/mask.py --extent W S E N        마스킹 범위 (WGS84 사각형) 를 정한다 — 화면에서는 지도에 그린다
    python greenalgae/scum/mask.py --recut                 위성에서 자동으로 잘라 **그대로 마스크로 저장**한다 (2차 수정은 편집기에서)
    python greenalgae/scum/mask.py --draft                 편집기를 지금 마스크 대신 위성 초안에서 연다
    python greenalgae/scum/mask.py --date 20220831         그날 굽기 그림도 같이 얹는다 (편집기에서 배경 토글)
    python greenalgae/scum/mask.py --load lake_mask_edited.png     그린 것을 되받는다 — 이력을 뜨고 검출 델타를 낸다
    python greenalgae/scum/mask.py --history               편집 이력
    python greenalgae/scum/mask.py --restore last          직전 판으로 되돌린다 (이름을 주면 그 판으로)

## 왜 초안인가

회남 하나가 81 ha 다. 빈 종이에 그리게 하면 사람이 물가선을 대충 긋고, 그 대충이
**물가 5~15 m 띠**를 깎는다 — 매트가 사는 자리다. 2026-08-24 에 실제로 2.88 ha 가
깎여 매트가 통째로 안 잡혔고 아무 화면도 알려주지 않았다.

위성 배경(`basemap.py`)에서 색·질감으로 뽑은 초안(`automask.py`)이 승인본의 99.0 % 를
덮는다. 사람 일이 「81 ha 그리기」에서 **「2~3 ha 손질」** 로 바뀐다. 다듬는 것도 같은
위성 그림 위에서 한다 — 초안이 왜 그렇게 나왔는지가 눈에 보여야 한다.

## 물 마스크 한 장이 전부다

물 마스크 **밖은 전부 육지**다. 둑·도로·다리 — 스컴과 같은 흰색인 고정물은 전부
마스크에서 지우면 된다. 도로 마스크를 따로 두던 적이 있는데 물 마스크 안에 남는 도로가
0.05 ha 라 없앴다 (`detect.find` 머리말). 편집기의 붓은 둘이다: **칠하기 = 물**,
**지우기 = 육지**.

## 저장은 곧 시험이다

되받을 때(`--load`) 두 가지를 반드시 한다:

- 직전 판을 `fixed/<수역>/history/` 에 스냅숏으로 뜬다 — `--restore` 로 되돌린다.
- **검출 델타**(`delta.py`)를 낸다 — 이 마스크로 바꾸면 촬영일마다 스컴·매트가 얼마나
  늘고 주나. 줄어든 날이 있으면 빨갛게 말한다. 마스크가 관문이라 마스크를 바꾸면 검출이
  바뀌는데, 그걸 안 보고 넘어가면 8/24 가 반복된다.

## 좌표로 만난다

굽기 격자는 촬영일마다 다르다 (그날 비행 범위로 잘린다). 마스크는 고정물이라 한 벌이다.
둘을 화소로 맞추면 틀리고 **좌표로** 맞추면 맞는다 — 읽기는 `raster.read_mask` 가
최근접 재투영으로 처리하고, 쓰기는 그린 격자를 그대로 박는다. 편집기는 기본으로 위성
배경의 격자에서 열리고, `--date` 를 주면 그날 굽기 격자에서 열린다 (배경이 거기로 온다).
"""
from __future__ import annotations

import base64
import datetime
import io as _io
import json
import os
import shutil
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from greenalgae import paths, raster                             # noqa: E402
from greenalgae.console import use_stdout_utf8                   # noqa: E402
from greenalgae.scum import automask, basemap                    # noqa: E402
from greenalgae.scum.detect import whiteness                     # noqa: E402

KIND = "lake"
WHAT = "물"
COLOR = "rgba(30,120,255,1)"          # 붓 색 — 물
MASK_RGB = (30, 120, 255)             # 얹는 마스크도 같은 색 — 그린 것과 원래 것이 한 색이어야 한다
EXPORT = "lake_mask_edited.png"       # 편집기가 내려주는 파일 이름
KST = "+09:00"

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "web", "editor.html")
EDITOR_DIR = os.path.join(paths.HERE, "cache", "editor")    # 편집기 HTML — 파생물 (.gitignore)


# ══════════════════════════════════════════════════════════════════════
# 읽기 — 후처리가 부른다
# ══════════════════════════════════════════════════════════════════════
def load(kind, ref, region=None, log=None):
    """고정 마스크를 기준 격자 위에서 bool 로. 없으면 None (부르는 쪽이 없는 대로 돈다)."""
    p = paths.mask_tif(kind, region)
    if not os.path.exists(p):
        return None
    return raster.read_mask(p, ref, log=log)


def fixed_dir(region=None):
    return os.path.dirname(paths.mask_tif(KIND, region))


# ══════════════════════════════════════════════════════════════════════
# 격자 — 어디에 그리나
# ══════════════════════════════════════════════════════════════════════
def ref_tif(region=None, date=None):
    """편집기가 설 격자를 가진 GeoTIFF.

    `date` 를 주면 그날 굽기다. 아니면 위성 배경 → 지금 마스크 순서로 있는 것을 쓴다 —
    마스크를 다시 그릴 때 격자를 안 흔들려는 것이다. 아무것도 없으면 촬영일이 필요하다.
    """
    if date:
        p = os.path.join(paths.out_dir(date), "map_rgb.tif")
        if not os.path.exists(p):
            raise SystemExit("없음: %s\n  → 이 촬영일을 먼저 구우십시오 (python greenalgae/build.py %s)"
                             % (p, date))
        return p
    for p in (basemap.basemap_tif(region), paths.mask_tif(KIND, region)):
        if os.path.exists(p):
            return p
    raise SystemExit(
        "격자를 정할 것이 없습니다 — 위성 배경도 마스크도 없습니다.\n"
        "  → 촬영일을 주십시오:  python greenalgae/scum/mask.py --date <YYYYMMDD>")


def ref_grid(region=None, date=None):
    """편집기·초안이 설 격자 (res, e0, n1, H, W).

    `date` 를 주면 그날 굽기 격자. 아니면 **사람이 그린 범위**(`extent.json`) 의 격자,
    그것도 없으면 위성 배경 → 지금 마스크 → 촬영일 합집합 순.
    """
    if date:
        return raster.grid(ref_tif(region, date))
    ext = basemap.load_extent(region)
    if ext:
        return basemap.extent_grid(ext)
    return raster.grid(ref_tif(region))


def _esri(region, ref, date, log):
    """위성 배경을 기준 격자 위 (H,W,3) 으로. 없거나 범위가 바뀌었으면 굽는다 (네트워크 · 15~40초)."""
    bp = basemap.basemap_tif(region)
    need = not os.path.exists(bp)
    if not need and basemap.load_extent(region):
        need = not basemap.same_grid(bp, basemap.extent_grid(basemap.load_extent(region)))
    if need:
        log("  위성 배경이 없거나 범위가 바뀌었습니다 — 지금 굽습니다 (네트워크가 필요합니다)")
        basemap.bake(region=region, log=log)
    return basemap.load(region, ref=ref)


# ══════════════════════════════════════════════════════════════════════
# 초안
# ══════════════════════════════════════════════════════════════════════
def draft(region=None, ref=None, date=None, log=print, **kw):
    """위성 배경 → 호수 초안 (bool (H,W)) 과 경위. 경위는 `lake_draft.json` 에 남긴다."""
    ref = ref or ref_grid(region, date)
    rgb = _esri(region, ref, date, log)
    log("  초안 만들기 (위성 배경 · 색 + 질감)")
    m, rep = automask.draft(rgb, ref[0], log=log, **kw)
    rep["at"] = _now()
    rep["grid"] = {"res": ref[0], "e0": ref[1], "n1": ref[2], "H": ref[3], "W": ref[4]}
    p = os.path.join(fixed_dir(region), "lake_draft.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    return m, rep


# ══════════════════════════════════════════════════════════════════════
# 편집기
# ══════════════════════════════════════════════════════════════════════
def _png_uri(arr):
    """(H,W,3) uint8 · (H,W) uint8 회색 · (H,W) bool → data:image/png;base64,…"""
    from PIL import Image

    if arr.dtype == bool:                   # 마스크 — 칠한 곳만 불투명하게 (편집기가 그대로 얹는다)
        rgba = np.zeros(arr.shape + (4,), np.uint8)
        rgba[..., :3] = MASK_RGB
        rgba[..., 3] = np.where(arr, 255, 0)
        img = Image.fromarray(rgba, "RGBA")
    elif arr.ndim == 2:
        img = Image.fromarray(arr, "L")
    else:
        img = Image.fromarray(arr, "RGB")
    buf = _io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _bake_rgb(date, ref):
    """그날 굽기 RGB 를 스컴을 찾을 때와 **같은 스트레치**로 (H,W,3) uint8 (기준 격자 위).

    같은 자로 봐야 「왜 여기가 스컴으로 잡혔나」를 편집기에서 되짚을 수 있다.
    """
    import tifffile

    p = os.path.join(paths.out_dir(date), "map_rgb.tif")
    rgb = tifffile.imread(p).astype(np.float32)
    valid = np.isfinite(rgb[..., :3]).all(-1)
    if rgb.shape[-1] >= 4:
        valid &= rgb[..., 3] > 0
    S, _ = whiteness(rgb, valid)                 # (H,W,3) · 채널별 2~98 % 스트레치
    S[~valid] = 1.0
    g = (np.clip(S, 0, 1) * 255).astype(np.uint8)
    res, e0, n1, H, W = ref
    if g.shape[:2] == (H, W):
        return g
    # 다른 격자면 좌표로 옮긴다 (연속값 · 쌍선형)
    from rasterio.transform import Affine
    from rasterio.warp import Resampling, reproject

    src = raster.grid(p)
    dst = np.full((3, H, W), 255, np.uint8)
    for i in range(3):
        reproject(np.ascontiguousarray(g[..., i]), dst[i],
                  src_transform=Affine(src[0], 0, src[1], 0, -src[0], src[2]), src_crs=paths.UTM,
                  dst_transform=Affine(res, 0, e0, 0, -res, n1), dst_crs=paths.UTM,
                  resampling=Resampling.bilinear)
    return dst.transpose(1, 2, 0)


def editor(region=None, date=None, use_draft=False, out=None, post_url="", log=print):
    """위성 배경에 마스크(없으면 초안)를 얹은 편집기 HTML 을 만든다. → 경로

    `post_url` 을 주면 [저장] 이 PNG 를 내려받는 대신 거기로 POST 한다 — 녹조누리가
    `/api/mask` 로 받아 `ingest` 를 부른다. 명령창에서는 비워 두고 내려받는다.
    """
    ref = ref_grid(region, date)
    res, e0, n1, H, W = ref
    px_ha = res * res / 1e4
    region_id = region or paths.REGION

    esri = _esri(region, ref, date, log)
    cur = load(KIND, ref, region)
    start, origin = cur, "지금 마스크"
    if cur is None or use_draft:
        m, rep = draft(region, ref, date, log)
        if cur is not None:
            from greenalgae.scum import evaluate
            r = evaluate.compare(m, cur, res)
            log("  초안 %.2f ha vs 지금 마스크 %.2f ha — 초안이 지금 것을 %.1f %% 덮고 %.2f ha 를 놓칩니다"
                % (r["auto_ha"], r["ref_ha"], 100 * r["coverage"], r["miss_ha"]))
        else:
            log("  지금 %s 마스크 없음 — 초안 %.2f ha 에서 시작합니다." % (WHAT, rep["area_ha"]))
        start, origin = m, "위성 초안"

    bg2 = _png_uri(_bake_rgb(date, ref)) if date else ""
    title = "%s · %s%s" % (paths.REGION_NAME if region is None else region_id, origin,
                           " · 굽기 %s" % date if date else "")
    hint = ("배경 위성(Esri)%s · 물 = 남길 곳 · 육지 = 지울 곳(둑·도로·다리·딸려온 밭) · 저장 → 녹조누리에서 「후처리에 적용」"
            % (" · T 굽기 전환" if date else ""))

    html = _io.open(TEMPLATE, encoding="utf-8").read()
    for k, v in (("{{WHAT}}", WHAT), ("{{COLOR}}", COLOR), ("{{FILE}}", EXPORT),
                 ("{{TITLE}}", title), ("{{HINT}}", hint), ("{{W}}", str(W)), ("{{H}}", str(H)),
                 ("{{POST}}", post_url or ""), ("{{DATEQ}}", date or ""),
                 ("{{AREA}}", "%.2f" % (start.sum() * px_ha)), ("{{PX_HA}}", "%.8f" % px_ha),
                 ("{{BG}}", _png_uri(esri)), ("{{BG2}}", bg2), ("{{MK}}", _png_uri(start))):
        html = html.replace(k, v)

    out = out or os.path.join(EDITOR_DIR, "%s_lake_editor.html" % region_id)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    _io.open(out, "w", encoding="utf-8", newline="\n").write(html)
    log("  편집기: %s  (%.1f MB · %dx%d · %s)" % (out, os.path.getsize(out) / 1e6, W, H, origin))
    return out


# ══════════════════════════════════════════════════════════════════════
# 되받기 — 이력을 뜨고, 저장하고, 델타를 낸다
# ══════════════════════════════════════════════════════════════════════
def _grid_for_png(shape, region, date):
    """PNG 크기와 맞는 격자를 찾는다 — 위성 배경 · 지금 마스크 · 그날 굽기 순."""
    cands = [basemap.basemap_tif(region), paths.mask_tif(KIND, region)]
    if date:
        cands.insert(0, os.path.join(paths.out_dir(date), "map_rgb.tif"))
    ext = basemap.load_extent(region)
    if ext:
        g = basemap.extent_grid(ext)
        if (g[3], g[4]) == shape:
            return g
    seen = []
    for p in cands:
        if not os.path.exists(p):
            continue
        g = raster.grid(p)
        if (g[3], g[4]) == shape:
            return g
        seen.append("%s %dx%d" % (os.path.basename(p), g[4], g[3]))
    raise SystemExit("PNG %dx%d 와 맞는 격자가 없습니다 (%s)\n"
                     "  → 편집기를 만든 그 조건(--date 등)으로 되받으십시오."
                     % (shape[1], shape[0], " · ".join(seen) or "후보 없음"))


def ingest(png, region=None, date=None, delta=True, log=print):
    """편집기가 내보낸 PNG(사람의 2차 수정) 를 좌표로 박아 물 마스크에 넣는다."""
    from PIL import Image

    a = np.array(Image.open(png).convert("L"))
    ref = _grid_for_png(a.shape, region, date)
    return commit(a > 127, ref, region, what="save", note="2차 수정 전",
                  src=os.path.basename(png), delta=delta, log=log)


def recut(region=None, date=None, delta=True, log=print, **kw):
    """위성 배경에서 자동으로 잘라 **그대로** 물 마스크로 저장한다.

    사람이 그린 것을 바탕으로 쓰지 않는다 — 손그림은 위성과 몇 m 어긋나고 비행 범위에서
    직선으로 잘려 있다. 위성 절단이 바탕이고 사람은 그 위에서 2차 수정만 한다
    (`ingest`). 직전 판은 이력에 남고 델타를 낸다.
    """
    ref = ref_grid(region, date)
    m, rep = draft(region, ref, date, log, **kw)
    return commit(m, ref, region, what="recut", note="위성 재절단 전",
                  src="esri:%s" % rep.get("at", ""), delta=delta, log=log)


def commit(m, ref, region=None, what="save", note="", src="", delta=True, log=print):
    """마스크 한 판을 정식으로 앉힌다 — 스냅숏 → 저장 → 검출 델타 → 기록.

    되받기(`ingest`)와 위성 재절단(`recut`)이 같은 문을 지난다. 마스크가 바뀌는 길이
    둘이면 안전장치도 둘이어야 하는데, 문이 하나면 하나로 된다 (머리말 「저장은 곧
    시험이다」). 델타는 굽기가 있는 촬영일에서만 잰다 — 없으면 그렇다고 말한다.
    """
    res, e0, n1, H, W = ref
    px_ha = res * res / 1e4
    dst = paths.mask_tif(KIND, region)

    prev = None
    if os.path.exists(dst):
        prev = snapshot(region, note=note, log=log)
    raster.write_mask(dst, m, e0, n1, res)
    ha = round(float(m.sum()) * px_ha, 3)
    log("  %s 마스크 저장: %s  (%.2f ha)" % (WHAT, dst, ha))

    out = {"path": dst, "ha": ha, "prev": prev and os.path.basename(prev), "delta": None}
    if delta and prev:
        from greenalgae.scum import delta as _delta
        out["delta"] = _delta.compare(prev, dst, region=region, log=log)
    elif delta:
        log("  첫 마스크라 견줄 직전 판이 없습니다 — 검출 델타 생략.")
    _log_add(region, {"at": _now(), "what": what, "ha": ha, "src": src,
                      "prev": out["prev"], "delta": out["delta"]})
    return out


# ══════════════════════════════════════════════════════════════════════
# 이력
# ══════════════════════════════════════════════════════════════════════
def _now():
    return datetime.datetime.now().replace(microsecond=0).isoformat() + KST


def history_dir(region=None):
    return os.path.join(fixed_dir(region), "history")


def _log_path(region=None):
    return os.path.join(history_dir(region), "log.json")


def _log_read(region=None):
    p = _log_path(region)
    if not os.path.exists(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _log_add(region, rec):
    rows = _log_read(region)
    rows.append(rec)
    os.makedirs(history_dir(region), exist_ok=True)
    with open(_log_path(region), "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)


def snapshot(region=None, note="", log=print):
    """지금 마스크를 `history/lake_mask_<시각>.tif` 로. → 경로 (마스크가 없으면 None)"""
    src = paths.mask_tif(KIND, region)
    if not os.path.exists(src):
        return None
    os.makedirs(history_dir(region), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = os.path.join(history_dir(region), "lake_mask_%s.tif" % stamp)
    shutil.copy(src, dst)
    _log_add(region, {"at": _now(), "what": "snapshot", "file": os.path.basename(dst),
                      "ha": _ha(dst), "note": note})
    log("  직전 판 스냅숏: %s" % dst)
    return dst


def _ha(path):
    import rasterio

    with rasterio.open(path) as s:
        return round(float((s.read(1) > 0).sum()) * abs(s.transform.a) ** 2 / 1e4, 3)


def records(region=None, n=10):
    """저장·되돌리기 기록 (최근 것 먼저, 델타 포함) — 화면의 「최근 저장」이 먹는다."""
    rows = [r for r in _log_read(region) if r.get("what") in ("save", "restore", "recut")]
    rows.sort(key=lambda r: r.get("at") or "", reverse=True)
    return rows[:n]


def history(region=None):
    """스냅숏 목록 (최근 것 먼저) — [{file, at, ha, note}]"""
    d = history_dir(region)
    if not os.path.isdir(d):
        return []
    notes = {r.get("file"): r for r in _log_read(region) if r.get("what") == "snapshot"}
    out = []
    for f in sorted(os.listdir(d), reverse=True):
        if f.startswith("lake_mask_") and f.endswith(".tif"):
            r = notes.get(f, {})
            out.append({"file": f, "at": r.get("at", ""), "ha": r.get("ha", _ha(os.path.join(d, f))),
                        "note": r.get("note", "")})
    return out


def restore(which="last", region=None, delta=True, log=print):
    """스냅숏으로 되돌린다. 되돌리기 전 판도 스냅숏으로 남기므로 되돌린 것을 또 되돌릴 수 있다."""
    rows = history(region)
    if not rows:
        raise SystemExit("이력이 없습니다: %s" % history_dir(region))
    if which == "last":
        pick = rows[0]["file"]
    else:
        hits = [r["file"] for r in rows if which in r["file"]]
        if len(hits) != 1:
            raise SystemExit("어느 판인지 못 정합니다 (%s): %s" % (which, ", ".join(r["file"] for r in rows)))
        pick = hits[0]
    src = os.path.join(history_dir(region), pick)
    dst = paths.mask_tif(KIND, region)
    prev = snapshot(region, note="되돌리기 전", log=log)
    shutil.copy(src, dst)
    log("  되돌렸습니다: %s → lake_mask.tif (%.2f ha)" % (pick, _ha(dst)))
    out = {"path": dst, "ha": _ha(dst), "file": pick, "prev": prev and os.path.basename(prev), "delta": None}
    if delta and prev:
        from greenalgae.scum import delta as _delta
        out["delta"] = _delta.compare(prev, dst, region=region, log=log)
    _log_add(region, {"at": _now(), "what": "restore", "file": pick, "ha": out["ha"],
                      "prev": out["prev"], "delta": out["delta"]})
    return out


# ══════════════════════════════════════════════════════════════════════
def main():
    import argparse
    import webbrowser

    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="물 마스크 — 위성 초안을 사람이 다듬는다")
    ap.add_argument("--region", default=None, help="수역 (기본 %s)" % paths.REGION)
    ap.add_argument("--date", default=None, help="그날 굽기 격자에서 열고 그림도 같이 얹는다 (YYYYMMDD)")
    ap.add_argument("--extent", nargs=4, type=float, metavar=("W", "S", "E", "N"),
                    help="마스킹 범위 — WGS84 사각형 (서 남 동 북)")
    ap.add_argument("--recut", action="store_true", help="위성에서 자동으로 잘라 그대로 마스크로 저장한다")
    ap.add_argument("--draft", action="store_true", help="편집기를 지금 마스크 대신 위성 초안에서 연다")
    ap.add_argument("--load", metavar="PNG", help="편집기가 내보낸 PNG 를 마스크로 넣는다")
    ap.add_argument("--no-delta", action="store_true", help="되받을 때 검출 델타를 생략한다")
    ap.add_argument("--history", action="store_true", help="편집 이력을 보인다")
    ap.add_argument("--restore", metavar="WHICH", help="스냅숏으로 되돌린다 — last 또는 파일명 일부")
    ap.add_argument("--out", default=None, help="편집기 HTML 경로")
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    a = ap.parse_args()

    if a.history:
        rows = history(a.region)
        if not rows:
            print("  이력이 없습니다.")
        for r in rows:
            print("  %-32s %8.2f ha  %s  %s" % (r["file"], r["ha"], r["at"], r["note"]))
        return
    if a.restore:
        restore(a.restore, a.region, delta=not a.no_delta)
        return
    if a.extent:
        g = basemap.save_extent(*a.extent, region=a.region)
        print("  범위 저장: %s  → 격자 %dx%d @ %.1f m (%.1f km²)"
              % (basemap.extent_path(a.region), g[4], g[3], g[0], g[3] * g[4] * g[0] * g[0] / 1e6))
        if not a.recut:
            return
    if a.load:
        ingest(a.load, a.region, a.date, delta=not a.no_delta)
        return
    if a.recut:
        recut(a.region, a.date, delta=not a.no_delta)
        return

    p = editor(a.region, a.date, a.draft, a.out)
    print("  그린 뒤 [💾 저장] → 내려받은 PNG 로:")
    print("      python greenalgae/scum/mask.py --load <내려받은.png>%s" % (" --date %s" % a.date if a.date else ""))
    if not a.no_open:
        webbrowser.open("file:///" + os.path.abspath(p).replace("\\", "/"))


if __name__ == "__main__":
    main()
