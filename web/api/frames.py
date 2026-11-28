# -*- coding: utf-8 -*-
"""드론 원본 — 정사영상이 아니라 **사진 한 장**을 낸다.

## 왜 있나 — 합성한 원본은 수면에서 눈으로 못 가린다

「드론 원본」 레이어(`<날짜>_rgb.png`)는 판정과 같은 규칙으로 합친 정사영상이다. 육지는
멀쩡한데 **수면이 뭉개진다** — 한 화소를 덮는 12~18장이 4~5분에 걸쳐 찍힌 것이라 물결·
스컴·부유물이 평균되어 지워지고(`greenalgae/compose/rgbbest.py` 머리말: 수면 국소대비가 육지의
1/27), 자세가 조금만 틀리면 그 어긋남이 번짐으로 남는다. 판정에는 그 거래가 맞지만
"저기 실제로 무엇이 떠 있나" 를 눈으로 확인하는 데는 쓸 수 없다.

그래서 여기서는 **합치지 않는다.** 지도에서 누른 자리를 찍은 프레임들을 자세로 찾아,
그중 가장 정면에서 찍은 것부터 **원본 한 장을 그대로** 보여 준다. 왜곡보정과 밴드정합
(판정이 읽는 것과 같은 `source.open_frames(…, "v1")`)만 하고 투영·평균·이음은 없다.

    GET /api/frames?date=                     자세 있는 프레임 목록 + 발자국(위경도 네 모서리)
    GET /api/frames/at?date=&lat=&lon=        그 지점을 덮는 프레임 (정면순) + 사진 속 화소 (u, v)
    GET /api/frame?date=&name=&kind=rgb|ai    사진 JPEG · 그 프레임에 대한 AI 확률 PNG(RGBA)

## AI 겹치기 — 판정은 그대로, 보는 것만 사진 위로

`kind=ai` 는 `greenalgae/cache/prob/<날짜>/<태그>/<프레임>.npy` — 판정 굽기(`detect/infer.py`)가
프레임마다 남긴 확률 캐시를 그대로 색칠한 것이다. **새로 추론하지 않고** 문턱 τ 도
굽기의 `ai_meta.json` 것을 쓴다. 그래서 사진 위의 AI 칠은 지도의 판정과 같은 모델·같은
문턱이되, 합성(가중평균·클리핑) 전의 한 장짜리 판정이다 — 지도와 조금 다를 수 있고,
그 차이가 바로 "합성이 무엇을 바꿨나" 다.

## 좌표 — 사진 속 화소는 자세로 푼다

클릭한 위경도 → UTM(굽기 crs) → `ortho.project` (수면 평면 z 는 굽기 `meta.json`) →
왜곡보정 좌표계의 (u, v). 사진도 같은 좌표계(`source.undistorted`)라 그대로 겹친다.

## 캐시

촬영일 문맥(자세·프레임 리더)은 메모리에, 목록 JSON 과 사진·AI PNG 는
`web/_cache/frames/<날짜>/` 에 둔다. 첫 사진은 밴드정합 워프 추정으로 10초쯤 걸리고
그다음부터는 0.1초다. 자세(`poses.npz`)나 굽기 meta 가 바뀌면 목록을 다시 만든다.
"""
from __future__ import annotations

import io
import json
import os
import threading

import numpy as np

from greenalgae import paths

CACHE_ROOT = os.path.join(paths.ROOT, "web", "_cache", "frames")
JPG_MAXDIM = 1280           # 원본이 1280×960 — 줄이지 않는다 (육안 확인용)
JPG_QUALITY = 88
RGB_GAMMA = 1.6             # 색인 `rgb_png` 와 같은 값

_ctx = {}
_lock = threading.Lock()


# ── 촬영일 문맥 ─────────────────────────────────────────────────────
def _meta(date):
    p = os.path.join(paths.OUT_DIR, date, "meta.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _stamp(date):
    """목록 캐시의 열쇠 — 자세·굽기 meta 의 mtime."""
    ps = [os.path.join(paths.SFM_DIR, date, "poses.npz"),
          os.path.join(paths.OUT_DIR, date, "meta.json")]
    return [round(os.path.getmtime(p), 3) if os.path.exists(p) else None for p in ps]


def context(date):
    """(shots, cam, intr, z, crs, frames_reader-lazy, by-name 메타). 없으면 None."""
    with _lock:
        c = _ctx.get(date)
        if c and c["stamp"] == _stamp(date):
            return c
    meta = _meta(date)
    if not meta or not os.path.exists(os.path.join(paths.SFM_DIR, date, "poses.npz")):
        return None
    from greenalgae import capture
    from greenalgae.compose import select
    from greenalgae.pose import load as pose

    # 원본 사진 폴더가 없으면 **여기서 조용히 물러난다** (2026-09-10).
    # 아래 둘이 원본을 읽는다 — `pose.load` 가 프레임 목록으로 자세 이름을 맞추고
    # (`pose/load.py:40`), `capture.list_flight_frames` 가 촬영시각·고도를 읽는다.
    # 둘 다 못 찾으면 **SystemExit** 을 던지는데, 그것이 요청 핸들러를 뚫고 나가
    # **응답 없이 연결이 끊겼다** (화면에는 원인 없는 오류). 원본은 지워질 수 있는
    # 것이다 — 굽기·색인만 남기고 원본을 걷어낸 PC 가 실제로 그렇다. None 을 주면
    # `/api/frames` 가 404 「no poses」로 깨끗이 답하고 사진 판만 접힌다.
    try:
        shots, cam, _X, intr = pose.load(date)
        z = float(meta["plane_z"])
        keep, _stat = select.select(shots, cam, z)      # 굽기·판정이 쓴 프레임만
        info = {m["name"]: m for m in capture.list_flight_frames(paths.RAW_ROOT, date)}
    except (SystemExit, OSError) as e:                  # noqa: BLE001
        print("      [프레임] %s 원본 없음 — 사진 기능 제외 (%s)" % (date, e), flush=True)
        return None
    c = {"date": date, "stamp": _stamp(date), "shots": keep, "all": shots, "cam": cam,
         "intr": intr, "z": z, "crs": meta.get("crs") or paths.UTM, "info": info,
         "frames": None, "tag": _tag(date), "tau": _tau(date)}
    with _lock:
        _ctx[date] = c
    # 첫 사진은 밴드정합 워프 추정으로 10초쯤 걸린다 — 목록을 부른 시점(칩을 켠 때)에 미리 데운다.
    # 사진을 누를 때쯤이면 끝나 있다. 실패해도 조용히 — 사진 요청이 다시 시도한다.
    def warm():
        try:
            fr = _reader(c)
            if c["shots"]:
                fr.read(next(iter(c["shots"])))
        except Exception:
            pass
    threading.Thread(target=warm, daemon=True).start()
    return c


def _reader(c):
    if c["frames"] is None:
        from greenalgae.compose import source
        with _lock:
            if c["frames"] is None:
                c["frames"] = source.open_frames(c["date"], c["intr"], source="v1")
    return c["frames"]


def _ai_meta(date):
    p = os.path.join(paths.OUT_DIR, date, "ai_meta.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _tag(date):
    am = _ai_meta(date)
    m = (am or {}).get("model") or {}
    if not m.get("run"):
        return None
    return "%s_t%d%s" % (m["run"], int(m.get("tile", 512)), "_tta" if m.get("tta") else "")


def _tau(date):
    am = _ai_meta(date) or {}
    g = am.get("gate") or {}
    v = g.get("tau", (am.get("model") or {}).get("tau_ckpt"))
    return float(v) if v is not None else None


def _stem(name):
    return name.rsplit("_", 1)[0]          # IMG_0114_2.tif → IMG_0114


def _when(c, name):
    m = c["info"].get(_stem(name)) or {}
    ts = m.get("ts") or ""
    return ts[11:19] if len(ts) >= 19 else ""      # "2023:08:31 07:34:26.123" → "07:34:26"


def _to_lonlat(c, e, n):
    from rasterio.warp import transform
    lon, lat = transform(c["crs"], "EPSG:4326", np.atleast_1d(e).tolist(), np.atleast_1d(n).tolist())
    return lon, lat


def _from_lonlat(c, lon, lat):
    from rasterio.warp import transform
    e, n = transform("EPSG:4326", c["crs"], [float(lon)], [float(lat)])
    return float(e[0]), float(n[0])


def _quad(c, name):
    """발자국 네 모서리 (lon, lat) — 시계 방향 TL·TR·BR·BL. 평면과 안 만나면 None."""
    from greenalgae.compose.maptool import ortho
    g = ortho.footprint(c["shots"][name], c["cam"], c["z"])
    if g is None or len(g) != 4:
        return None
    g = g[[0, 1, 3, 2]]                       # footprint 순서는 (0,0)(W,0)(0,H)(W,H)
    lon, lat = _to_lonlat(c, g[:, 0], g[:, 1])
    return [[round(float(x), 7), round(float(y), 7)] for x, y in zip(lon, lat)]


# ── 목록 ────────────────────────────────────────────────────────────
def listing(date):
    """자세가 풀린(굽기가 쓴) 프레임 전부 — 발자국·시각·중심. 디스크 캐시."""
    c = context(date)
    if not c:
        return None
    os.makedirs(os.path.join(CACHE_ROOT, date), exist_ok=True)
    cp = os.path.join(CACHE_ROOT, date, "list.json")
    if os.path.exists(cp):
        try:
            with open(cp, encoding="utf-8") as f:
                j = json.load(f)
            if j.get("stamp") == c["stamp"]:
                return j
        except Exception:
            pass
    rows = []
    for nm in sorted(c["shots"], key=lambda n: (c["info"].get(_stem(n)) or {}).get("t", 0)):
        q = _quad(c, nm)
        if not q:
            continue
        cx = sum(p[0] for p in q) / 4.0
        cy = sum(p[1] for p in q) / 4.0
        rows.append({"name": nm, "t": _when(c, nm), "quad": q, "c": [round(cx, 7), round(cy, 7)]})
    j = {"date": date, "stamp": c["stamp"], "n": len(rows), "z": round(c["z"], 2),
         "w": int(c["cam"]["width"]), "h": int(c["cam"]["height"]),
         "ai": bool(c["tag"] and os.path.isdir(os.path.join(paths.PROB_CACHE, date, c["tag"]))),
         "tau": c["tau"], "frames": rows}
    with open(cp, "w", encoding="utf-8") as f:
        json.dump(j, f, ensure_ascii=False)
    return j


# ── 지점 → 프레임 ───────────────────────────────────────────────────
def at(date, lat, lon, limit=24):
    """그 지점을 찍은 프레임들 — 사진 중심에 가까운(정면) 순. 각 항목에 사진 속 (u, v)."""
    c = context(date)
    if not c:
        return None
    from greenalgae.compose.maptool import ortho
    e, n = _from_lonlat(c, lon, lat)
    cam, W, H = c["cam"], c["cam"]["width"], c["cam"]["height"]
    hits = []
    for nm, s in c["shots"].items():
        u, v, ok, cosang = ortho.project(np.array([e]), np.array([n]), c["z"], s["R"], s["C"], cam)
        if not bool(ok[0]):
            continue
        u, v = float(u[0]), float(v[0])
        if not (0 <= u < W and 0 <= v < H):
            continue
        # 정면 정도 — 사진 중심에서의 거리(짧은 변 기준 0~1). 작을수록 그 지점을 똑바로 봤다
        d = float(np.hypot((u - (W - 1) * .5) / (H * .5), (v - (H - 1) * .5) / (H * .5)))
        hits.append({"name": nm, "u": round(u, 1), "v": round(v, 1), "t": _when(c, nm),
                     "center": round(d, 3), "view": round(float(cosang[0]), 3),
                     "quad": _quad(c, nm)})
    hits.sort(key=lambda h: h["center"])
    return {"date": date, "lat": lat, "lon": lon, "n": len(hits), "w": W, "h": H,
            "frames": hits[:limit]}


# ── 그림 ────────────────────────────────────────────────────────────
def _stretch(rgb, cov):
    q = np.array([np.percentile(rgb[i][cov], [2, 98]) for i in range(3)], np.float32)
    lo, hi = q[:, 0][:, None, None], q[:, 1][:, None, None]
    im = np.clip((rgb - lo) / np.maximum(hi - lo, 1e-9), 0, 1) ** (1.0 / RGB_GAMMA)
    return (im.transpose(1, 2, 0) * 255).astype(np.uint8)


def jpg(date, name):
    """프레임 한 장 → 자연색 JPEG. 밴드별 2~98% 스트레치(색인 rgb_png 와 같은 규칙)."""
    c = context(date)
    if not c or name not in c["shots"]:
        return None
    os.makedirs(os.path.join(CACHE_ROOT, date), exist_ok=True)
    cp = os.path.join(CACHE_ROOT, date, _stem(name) + ".jpg")
    if os.path.exists(cp):
        with open(cp, "rb") as f:
            return f.read()
    from PIL import Image
    fr = _reader(c)
    a = fr.read(name)
    if a is None:
        return None
    rgb = fr.rgb(a).astype(np.float32)
    cov = np.isfinite(rgb).all(0) & (rgb > 0).all(0)
    if cov.sum() < 50:
        return None
    im = _stretch(np.nan_to_num(rgb, nan=0.0), cov)
    im[~cov] = 0                                   # 왜곡보정 테두리 — 검정
    buf = io.BytesIO()
    Image.fromarray(im, "RGB").save(buf, "JPEG", quality=JPG_QUALITY, optimize=True)
    data = buf.getvalue()
    with open(cp, "wb") as f:
        f.write(data)
    return data


def composite_crop(date, lat, lon, size_m=150):
    """원본 한 장이 없을 때 대신 보여줄 사진 — 여러 장을 합친 「보기용 RGB」(map_rgb_view.tif)
    에서 그 지점 주변만 잘라 JPEG 로 낸다. 위 jpg() 와 달리 **합성**이라 수면 무늬는 흐려질
    수 있지만(머리말의 거래), 원본 사진 폴더가 이 PC 에 없어도(2026-09-10 디스크 정리) 낼 수
    있다 — 지도의 「드론 원본」 레이어(api/rgbtiles.py)와 같은 파일을 쓴다."""
    p = os.path.join(paths.OUT_DIR, date, "map_rgb_view.tif")
    if not os.path.exists(p):
        return None
    import rasterio
    from rasterio.warp import transform as rio_transform
    from rasterio.windows import from_bounds
    with rasterio.open(p) as ds:
        xs, ys = rio_transform("EPSG:4326", ds.crs, [float(lon)], [float(lat)])
        x, y = xs[0], ys[0]
        half = size_m / 2.0
        win = from_bounds(x - half, y - half, x + half, y + half, ds.transform)
        arr = ds.read(window=win, boundless=True, fill_value=0)
    if arr.shape[0] < 3 or not arr[:3].any():
        return None
    from PIL import Image
    rgb = np.transpose(arr[:3], (1, 2, 0))
    if rgb.dtype != np.uint8:
        rgb = np.clip(rgb, 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(rgb, "RGB").save(buf, "JPEG", quality=88, optimize=True)
    return buf.getvalue()


def composite_ai_crop(date, lat, lon, size_m=150):
    """composite_crop() 위에 겹칠 AI 판정 — 지도가 쓰는 것과 같은 구운 PNG
    (greenalgae/data/ai/index/<날짜>_ai.png, web/api/payload.index_of())에서 이 지점
    주변만 잘라낸다. 여기서 새로 칠하지 않는다 — 새로 칠하면 "합성 사진의 판정"과
    "지도의 판정"이 어긋날 수 있다. 그 PNG 는 격자가 아니라 위경도 bounds 로만
    화면에 걸리므로(mapview.js L.imageOverlay), 자르기도 같은 선형 매핑을 쓴다."""
    import math

    from web.api import payload
    from web.paths import INDEX_DIR
    idx = payload.index_of(date)
    if not idx:
        return None
    blk = (idx.get("methods") or {}).get(idx.get("primary") or "") or {}
    nm = (blk.get("png") or {}).get("0")
    bounds = idx.get("bounds")
    if not nm or not bounds:
        return None
    p = os.path.join(INDEX_DIR, nm)
    if not os.path.exists(p):
        return None
    from PIL import Image
    im = Image.open(p).convert("RGBA")
    w_px, h_px = im.size
    west, south, east, north = bounds
    if east <= west or north <= south:
        return None
    m_per_px_x = (east - west) / w_px * 111320.0 * math.cos(math.radians(lat))
    m_per_px_y = (north - south) / h_px * 111320.0
    if m_per_px_x <= 0 or m_per_px_y <= 0:
        return None
    cx = (lon - west) / (east - west) * w_px
    cy = (north - lat) / (north - south) * h_px
    hx, hy = (size_m / 2.0) / m_per_px_x, (size_m / 2.0) / m_per_px_y
    box = (int(round(cx - hx)), int(round(cy - hy)), int(round(cx + hx)), int(round(cy + hy)))
    crop = im.crop(box)                 # 밖으로 나간 부분은 투명(0,0,0,0)으로 채워진다
    if crop.getbbox() is None:          # 통째로 투명 — 이 지점은 판정 그림 밖(육지 등)
        return None
    buf = io.BytesIO()
    crop.save(buf, "PNG", optimize=True)
    return buf.getvalue()


_models = {}                 # 체크포인트 경로 → detect.infer.Model (서버가 사는 동안 한 번만 싣는다)
_model_lock = threading.Lock()


def _model(c):
    """캐시가 없는 프레임 한 장을 추론할 모델 — **지도를 만든 것과 같은 체크포인트**(ai_meta.json).

    없으면 활성 체크포인트(runs/active.txt)로 내려간다. 싣는 데 1~2초, 그 뒤 장당 0.3초(GPU).
    """
    am = _ai_meta(c["date"]) or {}
    m = am.get("model") or {}
    ckpt = m.get("ckpt")
    if not ckpt or not os.path.exists(ckpt):
        from web.api.jobs import active_ckpt
        ckpt = active_ckpt()
    key = os.path.normpath(ckpt)
    mdl = _models.get(key)
    if mdl is None:
        from greenalgae.detect.infer import Model
        mdl = Model(ckpt, tta=bool(m.get("tta")), tile=int(m.get("tile", 512)),
                    date=c["date"], cache=True, log=lambda *a, **k: None)
        _models[key] = mdl
    return mdl


def _m2_per_px(c, name):
    """이 프레임 한 화소가 덮는 지상 면적(m²) — 발자국 넓이 / 화소 수. 스컴 덩어리 크기 문턱 환산용."""
    from greenalgae.compose.maptool.ortho import footprint
    cs = footprint(c["shots"][name], c["cam"], c["z"])
    if cs is None or len(cs) < 3:
        return 0.01
    x, y = cs[:, 0], cs[:, 1]
    area = 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))
    return max(area / float(c["cam"]["width"] * c["cam"]["height"]), 1e-4)


AI_PNG_VER = "v2"           # 그리는 규칙이 바뀌면 올린다 — 옛 캐시 PNG 를 안 쓰게


def ai_png(date, name):
    """그 프레임의 AI 판정 → RGBA PNG. **지도와 같은 그림 규칙**이다 (2026-09-07).

        칠하는 곳   AI 확률 ≥ τ (판정 게이트 · ai_meta.json 의 τ)
        색          그 자리의 NDCI 를 지도와 같은 고정 눈금(grade.SCALES["ai"] · 파랑→빨강)으로
        알파        지도와 같이 값이 낮을수록 옅게 (grade.ALPHA_LO~HI)
        스컴        지도의 스컴 레이어와 같은 기준(scum.detect.find · RedEdge/Green ≥ 0.15)으로
                    그 프레임 안에서 찾아 **보라**(지도 scum_png 와 같은 색)로 덮는다

    예전(한 색 빨강 · 알파 = 확률)에는 녹조가 넓게 깔린 날(20230904: 물 화소 90 % 가 p ≥ 0.9)
    사진이 통째로 빨개져 짙은 데와 옅은 데, 스컴과 그냥 녹조가 구분되지 않았다. 지도는
    NDCI 값으로 칠하는데 사진만 확률로 칠하니 같은 자리가 다른 그림이었다.

    확률은 판정 단계가 남긴 프레임 캐시(`greenalgae/cache/prob/<날짜>/<태그>/`)를 읽고,
    **캐시가 없으면 그 한 장을 여기서 추론해 캐시를 채운다** — 캐시는 "지워도 된다"(paths.py)고
    적힌 것이라 디스크 정리로 사라질 수 있고, 뷰어가 그 유무에 따라 죽으면 안 된다.
    같은 체크포인트·타일 규격이라 지도를 만든 확률과 같은 값이다.
    """
    c = context(date)
    if not c or not c["tag"] or name not in c["shots"]:
        return None
    src = os.path.join(paths.PROB_CACHE, date, c["tag"], name + ".npy")
    os.makedirs(os.path.join(CACHE_ROOT, date), exist_ok=True)
    cp = os.path.join(CACHE_ROOT, date, _stem(name) + "_ai_" + AI_PNG_VER + ".png")
    if os.path.exists(cp) and (not os.path.exists(src)
                               or os.path.getmtime(cp) >= os.path.getmtime(src)):
        with open(cp, "rb") as f:
            return f.read()

    from greenalgae.scum import detect as scum_detect
    from greenalgae.service import grade
    from greenalgae.viewer.render import png_bytes

    fr = _reader(c)
    arr = fr.read(name)
    if arr is None:
        return None
    if os.path.exists(src):
        p = np.load(src).astype(np.float32) / 255.0
    else:
        with _model_lock:                          # GPU 추론은 한 번에 하나
            mdl = _model(c)
            mdl.cache_dir = paths.cache_dir(date, mdl.tag)    # 이 날짜 캐시에 남긴다
            p = np.nan_to_num(mdl.prob(arr, name), nan=0.0).astype(np.float32)
        print("      [프레임 AI] %s %s — 캐시 없어 추론 (%s)" % (date, name, mdl.tag), flush=True)

    tau = c["tau"] if c["tau"] is not None else 0.5
    fin = np.isfinite(arr).all(0)
    on = (p >= tau) & fin
    if p.shape != fin.shape:
        return None
    # 사진이 검은 곳(왜곡보정 테두리)은 칠하지 않는다 — jpg() 가 cov 밖을 0 으로 둔 자리
    photo = jpg(date, name)
    if photo:
        from PIL import Image
        im = np.asarray(Image.open(io.BytesIO(photo)).convert("RGB"))
        if im.shape[:2] == p.shape:
            on &= im.max(axis=2) > 2

    ndci = np.asarray(fr.ndci(arr), np.float32)
    t = grade.norm(np.where(on, ndci, 0.0), "ai")
    rgb = grade.ramp_rgb(t)
    alpha = np.where(on, grade.ALPHA_LO + (grade.ALPHA_HI - grade.ALPHA_LO) * t, 0.0)

    # 스컴 — 지도 스컴 레이어와 같은 기준. 덩어리 문턱(m²)은 이 프레임의 화소 크기로 환산
    min_px = int(round(scum_detect.SCUM_MIN_PX / _m2_per_px(c, name)))
    scum = scum_detect.find(on, arr[2], arr[1], ndci, valid=fin, min_px=max(min_px, 1))
    if scum.any():
        rgb = np.where(scum[..., None], np.array([124, 77, 255], np.float32)[None, None] / 255.0, rgb)
        alpha = np.where(scum, 210 / 255.0, alpha)

    data = png_bytes(rgb, alpha)
    with open(cp, "wb") as f:
        f.write(data)
    return data
