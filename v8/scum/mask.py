# -*- coding: utf-8 -*-
"""고정물 마스크 — 사람이 그리고, 좌표로 박아 두고, 그 지역에서 계속 쓴다.

    python v8/scum/mask.py 20220831 road          편집기를 만들어 연다
    python v8/scum/mask.py 20220831 road --load road_mask_edited.png   그린 것을 되받는다

도로·다리와 호수 경계는 색이나 형태로 갈리지 않는다 (도로는 스컴과 같은 흰색이다).
대신 **영구 고정물**이라 한 번 그으면 재사용할 수 있다 — 그래서 사람이 그린다.

## 왜 편집기를 그때그때 만드나

배경(그날 굽기의 RGB)과 현재 마스크를 박아 넣은 **한 파일**이라야 브라우저로 열린다.
받은 판은 회남 2022 배경이 박힌 5.8 MB HTML 두 개였는데, 그러면 촬영일도 수역도 그
한 벌에 묶인다. 여기서는 틀(`web/editor.html`, 4 KB)만 두고 배경·마스크를 만들 때
끼운다 — 어느 날짜, 어느 수역이든 같은 편집기가 나온다.

## 좌표로 만난다

굽기 격자는 촬영일마다 다르다 (그날 비행 범위로 잘린다). 마스크는 고정물이라 한 벌이다.
둘을 화소로 맞추면 틀리고 **좌표로** 맞추면 맞는다 — 읽기는 `raster.read_mask` 가
최근접 재투영으로 처리하고, 쓰기는 그린 날의 격자를 그대로 박는다.
"""
from __future__ import annotations

import base64
import io as _io
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from v8 import paths, raster                             # noqa: E402
from v8.console import use_stdout_utf8                   # noqa: E402
from v8.scum.detect import whiteness                     # noqa: E402

KINDS = {
    #                무엇      붓 색                   내보낼 파일 이름
    "road": ("도로", "rgba(255,20,20,1)", "road_mask_edited.png"),
    "lake": ("호수", "rgba(30,120,255,1)", "lake_mask_edited.png"),
}

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "web", "editor.html")


def load(kind, ref, region=None, log=None):
    """고정 마스크를 기준 격자 위에서 bool 로. 없으면 None (부르는 쪽이 없는 대로 돈다)."""
    p = paths.mask_tif(kind, region)
    if not os.path.exists(p):
        return None
    return raster.read_mask(p, ref, log=log)


def _png_uri(arr):
    """(H,W,3) uint8 또는 (H,W) bool → data:image/png;base64,…"""
    from PIL import Image

    if arr.ndim == 2:                       # 마스크 — 칠한 곳만 불투명하게 (편집기가 그대로 얹는다)
        rgba = np.zeros(arr.shape + (4,), np.uint8)
        rgba[..., :3] = 255
        rgba[..., 3] = np.where(arr, 255, 0)
        img = Image.fromarray(rgba, "RGBA")
    else:
        img = Image.fromarray(arr, "RGB")
    buf = _io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def editor(date, kind, out=None, region=None, log=print):
    """그날 굽기 RGB 를 배경에 깔고 현재 마스크를 얹은 편집기 HTML 을 만든다."""
    import tifffile

    what, color, fname = KINDS[kind]
    rgb_path = os.path.join(paths.out_dir(date), "map_rgb.tif")
    if not os.path.exists(rgb_path):
        raise SystemExit("없음: %s\n  → 이 촬영일을 먼저 구우십시오 (python v8/build.py %s)"
                         % (rgb_path, date))

    rgb = tifffile.imread(rgb_path).astype(np.float32)
    valid = np.isfinite(rgb[..., :3]).all(-1)
    if rgb.shape[-1] >= 4:
        valid &= rgb[..., 3] > 0
    S, _ = whiteness(rgb, valid)            # 스컴을 찾을 때와 **같은 스트레치**로 본다
    S[~valid] = 1.0
    bg = (np.clip(S, 0, 1) * 255).astype(np.uint8)

    H, W = valid.shape
    cur = load(kind, raster.grid(rgb_path), region)
    if cur is None:
        cur = np.zeros((H, W), bool)
        log("  현재 %s 마스크 없음 — 빈 종이에서 시작합니다." % what)

    html = _io.open(TEMPLATE, encoding="utf-8").read()
    for k, v in (("{{WHAT}}", what), ("{{COLOR}}", color), ("{{FILE}}", fname),
                 ("{{DATE}}", date), ("{{W}}", str(W)), ("{{H}}", str(H)),
                 ("{{BG}}", _png_uri(bg)), ("{{MK}}", _png_uri(cur))):
        html = html.replace(k, v)

    out = out or os.path.join(paths.out_dir(date), "%s_editor.html" % kind)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    _io.open(out, "w", encoding="utf-8", newline="\n").write(html)
    log("  편집기: %s  (%.1f MB · %dx%d)" % (out, os.path.getsize(out) / 1e6, W, H))
    return out


def ingest(png, date, kind, region=None, log=print):
    """편집기가 내보낸 PNG 를 **그 날짜 격자의 좌표**로 박아 고정 마스크에 넣는다.

    받은 판은 여기가 끊겨 있었다 — 그린 PNG 를 "담당자에게 주면 좌표 tif 로 변환" 이었다.
    격자를 아는 것은 그린 배경(그 촬영일 굽기)이므로 여기서 닫는다.
    """
    from PIL import Image

    ref = raster.grid(os.path.join(paths.out_dir(date), "map_rgb.tif"))
    res, e0, n1, H, W = ref
    a = np.array(Image.open(png).convert("L"))
    if a.shape != (H, W):
        raise SystemExit("격자가 다릅니다: PNG %dx%d ≠ %s 굽기 %dx%d\n"
                         "  → 편집기를 만든 그 촬영일의 PNG 여야 합니다."
                         % (a.shape[1], a.shape[0], date, W, H))
    m = a > 127
    dst = paths.mask_tif(kind, region)
    raster.write_mask(dst, m, e0, n1, res)
    log("  %s 마스크 저장: %s  (%.1f ha)" % (KINDS[kind][0], dst, m.sum() * res * res / 1e4))
    return dst


def main():
    import argparse
    import webbrowser

    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="고정물 마스크 — 편집기 만들기 · 그린 것 되받기")
    ap.add_argument("date", help="배경으로 쓸 촬영일 YYYYMMDD (구워져 있어야 한다)")
    ap.add_argument("kind", choices=tuple(KINDS), help="road (도로·다리) · lake (호수영역)")
    ap.add_argument("--load", metavar="PNG", help="편집기가 내보낸 PNG 를 고정 마스크로 넣는다")
    ap.add_argument("--region", default=None, help="고정마스크 지역 (기본 %s)" % paths.REGION)
    ap.add_argument("--out", default=None, help="편집기 HTML 경로")
    ap.add_argument("--no-open", action="store_true", help="브라우저를 열지 않는다")
    a = ap.parse_args()

    if a.load:
        ingest(a.load, a.date, a.kind, a.region)
        return
    p = editor(a.date, a.kind, a.out, a.region)
    print("  그린 뒤 [💾 저장] → 내려받은 PNG 로:")
    print("      python v8/scum/mask.py %s %s --load <내려받은.png>" % (a.date, a.kind))
    if not a.no_open:
        webbrowser.open("file:///" + os.path.abspath(p).replace("\\", "/"))


if __name__ == "__main__":
    main()
