# -*- coding: utf-8 -*-
"""미리보기 — 색인 PNG(드론 RGB + 판정 레이어)를 한 장으로 합쳐 자른다.

경보 카드·이력 카드에 얹는 작은 그림이다. 여기서 새로 판정하지 않는다 — 색인이
구워 둔 `<날짜>_rgb.png` 와 `<날짜>_<방법>.png` 를 경계(bounds)로 맞춰 겹치고,
목표 좌표가 있으면 그 둘레(r m)를, 없으면 전체를 잘라 w×h JPEG 로 낸다.

    render(idx, method, lat, lon, r_m, w, h) -> bytes | None

같은 인자는 메모리에 캐시한다 (색인 파일 mtime 이 바뀌면 버린다).
"""
import io
import math
import os
import threading

from greenalgae import paths

_cache = {}
_lock = threading.Lock()
_MAX_CACHE = 200


def _open(name):
    from PIL import Image
    if not name:
        return None
    p = os.path.join(paths.INDEX_DIR, name)
    if not os.path.isfile(p):
        return None
    return Image.open(p).convert("RGBA"), os.path.getmtime(p)


def render(idx, method="ai", lat=None, lon=None, r_m=250, w=480, h=300):
    from PIL import Image, ImageDraw

    date = idx.get("date")
    m = (idx.get("methods") or {}).get(method) or {}
    ov_name = (m.get("png") or {}).get("0")
    key = (date, method, lat, lon, r_m, w, h)

    rgb = _open(idx.get("rgb_png"))
    ov = _open(ov_name)
    if rgb is None and ov is None:
        return None
    stamp = tuple(x[1] for x in (rgb, ov) if x)
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == stamp:
            return hit[1]

    if rgb is not None:
        base, base_b = rgb[0], idx.get("rgb_bounds")
    else:
        base, base_b = Image.new("RGBA", ov[0].size, (226, 230, 236, 255)), idx.get("bounds")
    if not base_b:
        return None
    W, H = base.size

    def px(lo, la):
        return ((lo - base_b[0]) / (base_b[2] - base_b[0]) * W,
                (base_b[3] - la) / (base_b[3] - base_b[1]) * H)

    if ov is not None and idx.get("bounds"):
        ob = idx["bounds"]
        x0, y0 = px(ob[0], ob[3])
        x1, y1 = px(ob[2], ob[1])
        ow, oh = max(1, int(round(x1 - x0))), max(1, int(round(y1 - y0)))
        layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        layer.paste(ov[0].resize((ow, oh), Image.BILINEAR), (int(round(x0)), int(round(y0))))
        base = Image.alpha_composite(base, layer)

    mark = None
    if lat is not None and lon is not None:
        dlat = r_m / 111320.0
        dlon = r_m / (111320.0 * max(0.2, math.cos(math.radians(lat))))
        cx, cy = px(lon, lat)
        rx = dlon / (base_b[2] - base_b[0]) * W
        ry = dlat / (base_b[3] - base_b[1]) * H
        hw = max(rx, ry * w / float(h))
        hh = hw * h / float(w)
        box = tuple(int(round(v)) for v in (cx - hw, cy - hh, cx + hw, cy + hh))
        img = base.crop(box)
        mark = ((cx - box[0]) * w / float(img.size[0]), (cy - box[1]) * h / float(img.size[1]))
    else:
        img = base

    # w×h 로 덮어 채운다 (cover) — 비율이 다르면 가운데를 남긴다
    sc = max(w / float(img.size[0]), h / float(img.size[1]))
    nw, nh = max(1, int(round(img.size[0] * sc))), max(1, int(round(img.size[1] * sc)))
    img = img.resize((nw, nh), Image.LANCZOS)
    ox, oy = (nw - w) // 2, (nh - h) // 2
    img = img.crop((ox, oy, ox + w, oy + h))
    if mark:
        mark = (mark[0] * (nw / float(w)) - ox if False else mark[0], mark[1])  # 자른 뒤 좌표는 그대로다 (crop 이 w×h 기준)

    out = Image.new("RGB", (w, h), (226, 230, 236))
    out.paste(img, mask=img.split()[3])
    if mark:
        d = ImageDraw.Draw(out)
        x, y = mark
        d.ellipse((x - 11, y - 11, x + 11, y + 11), outline=(255, 255, 255), width=4)
        d.ellipse((x - 11, y - 11, x + 11, y + 11), outline=(220, 38, 38), width=2)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=82, optimize=True)
    data = buf.getvalue()
    with _lock:
        if len(_cache) >= _MAX_CACHE:
            _cache.clear()
        _cache[key] = (stamp, data)
    return data
