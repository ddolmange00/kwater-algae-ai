#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""물·육지·제외 영역 라벨러 (웹) — 팀원 region_editor 파이프라인 호환, UI 재설계판.

정답지(북극성): /Users/ljm/Downloads/labeling/region_editor.py
  - 출력 계약 동일: {name}_region.png (L, 값 0=물 1=육지 2=제외) → make_target.py 가 그대로 소비
  - 배경 RGB↔NDCI 전환, 채우기 누출 감지, 선/채우기, 저장/이동 동일 동작
개선점:
  - 팀원이 '폐기'한 자동 초안(draft)을 실제로 작동시킴: 방사보정+밴드정렬+형태학 정리한 NDWI 물마스크로 시작
    (scripts/water_labeler.py 의 검증된 primitive 재사용 — 로직 이원화 없음)
  - 선긋기(폴리곤)·이전 복사·되돌리기/다시·클래스별 보기 등 편의 추가
  - UI 전면 재설계(정밀 도구 지향)

입력 폴더 두 방식 자동 감지:
  (A) 원본 프레임:   <root>/IMG_<cid>_1..5.tif   → 앱이 정렬·RGB·NDWI 초안을 직접 생성
  (B) 팀원 전처리:   <root>/*_rgb.png (+ _ndci.tif, _refl.tif)  → 그대로 사용

사용:
  .venv/bin/python region_labeler/app.py --root 20220812 --port 5001
  브라우저: http://127.0.0.1:5001
"""
import os
import io
import sys
import glob
import shutil
import base64
import argparse

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
sys.path.insert(0, HERE)
# 자립형 밴드 처리(같은 폴더 bands.py) — 팀원이 이 폴더만 받아도 실행됨
from bands import (  # noqa: E402
    build_frame, load_rad_flat, _align, list_cids, ORDER, EDIT_WATER,
)

import tifffile   # _refl.tif 저장 — make_target.py 의 tifffile.imread 와 정확히 맞춤((5,H,W))

try:
    import rasterio  # _ndci.tif / _refl.tif 읽기(전처리 모드)
except Exception:
    rasterio = None

from flask import Flask, Response, request, jsonify, send_file  # noqa: E402

app = Flask(__name__)

# 라벨값 규약(팀원과 동일) — 0=물 1=육지 2=제외
WATER, LAND, IGNORE = 0, 1, 2

STATE = {"items": [], "mode": None, "root": None, "out": None}
CACHE = {}   # idx -> {"rgb":bytes, "ndci":bytes|None, "draft":bytes, "wh":(w,h)}


# ────────────────────────── 데이터 소스 스캔 ──────────────────────────
def scan(root):
    """폴더를 보고 모드를 정한다. 원본 프레임(IMG_*_1.tif)을 먼저 확인 —
    내보낸 _rgb.png 가 생겨도 원본 폴더는 계속 raw 모드로 유지된다."""
    cids = list_cids(root)                            # 원본 IMG_<cid>_1.tif (flat)
    if cids:
        items = [{"name": f"IMG_{c}", "cid": c, "dir": root,
                  "region": os.path.join(root, f"IMG_{c}_region.png")} for c in cids]
        return items, "raw"
    rgbs = sorted(glob.glob(os.path.join(root, "**", "*_rgb.png"), recursive=True))
    if rgbs:
        items = []
        for p in rgbs:
            name = os.path.basename(p)[:-8]          # 'IMG_0098_rgb.png' -> 'IMG_0098'
            d = os.path.dirname(p)
            items.append({"name": name, "dir": d, "rgb": p,
                          "ndci": os.path.join(d, f"{name}_ndci.tif"),
                          "refl": os.path.join(d, f"{name}_refl.tif"),
                          "region": os.path.join(d, f"{name}_region.png")})
        return items, "prep"
    return [], None


# ────────────────────────── 배열 계산(모드별) ──────────────────────────
def _png(arr_uint8):
    buf = io.BytesIO()
    Image.fromarray(arr_uint8).save(buf, "PNG")
    return buf.getvalue()


def _ndci_heat(ndci):
    """NDCI → 어두운 배경에서 녹조가 밝은 청록~노랑으로 뜨는 히트맵."""
    v = np.clip((np.nan_to_num(ndci, nan=-1.0)) / 0.4, 0, 1)
    h, w = v.shape
    out = np.zeros((h, w, 3), np.uint8)
    out[..., 1] = (v * 235).astype(np.uint8)                       # 초록
    out[..., 2] = (np.clip(0.5 - v, 0, 1) * 120).astype(np.uint8)  # 낮은 곳 약한 청
    out[..., 0] = (np.clip(v * 2 - 1, 0, 1) * 230).astype(np.uint8)  # 강한 곳 노랑
    return out


def _compute_raw(item):
    cid, d = item["cid"], item["dir"]
    res = build_frame(d, cid)                          # rgb01, editmask(EDIT), ndwi (정렬+정리 완료)
    if res is None:
        return None
    rgb01, editmask, _ndwi = res
    h, w = editmask.shape
    draft = np.where(editmask == EDIT_WATER, WATER, LAND).astype(np.uint8)  # 0물 1육지
    # NDCI 배경: 정렬된 RedEdge/Red 로 계산
    G = load_rad_flat(d, cid, "Green")
    R = _align(load_rad_flat(d, cid, "Red"), G)
    RE = _align(load_rad_flat(d, cid, "Rededge"), G)
    with np.errstate(divide="ignore", invalid="ignore"):
        ndci = np.where((RE + R) != 0, (RE - R) / (RE + R), np.nan)
    return {"rgb": _png((rgb01 * 255).astype(np.uint8)),
            "ndci": _png(_ndci_heat(ndci)),
            "draft": draft.tobytes(), "wh": (w, h)}


def _read_refl_ndwi(refl_path):
    """전처리 _refl.tif(5밴드 반사율 [B,G,R,RE,NIR]) → NDWI 물마스크 초안."""
    if rasterio is None or not os.path.exists(refl_path):
        return None
    with rasterio.open(refl_path) as s:
        arr = s.read().astype(np.float32)              # (5,H,W)
    G, NIR = arr[1], arr[4]
    with np.errstate(divide="ignore", invalid="ignore"):
        ndwi = np.where((G + NIR) != 0, (G - NIR) / (G + NIR), -1.0)
    return ndwi > 0


def _compute_prep(item):
    im = Image.open(item["rgb"]).convert("RGB")
    w, h = im.size
    water = _read_refl_ndwi(item.get("refl", ""))
    if water is not None and water.shape == (h, w):
        from skimage.morphology import remove_small_objects, remove_small_holes
        water = remove_small_objects(water, max_size=300)
        water = remove_small_holes(water, max_size=300)
        draft = np.where(water, WATER, LAND).astype(np.uint8)
    else:
        draft = np.full((h, w), WATER, np.uint8)       # 초안 없으면 전부 물
    ndci = None
    if rasterio is not None and os.path.exists(item.get("ndci", "")):
        with rasterio.open(item["ndci"]) as s:
            ndci = _png(_ndci_heat(s.read(1).astype(np.float32)))
    return {"rgb": _png(np.array(im)), "ndci": ndci,
            "draft": draft.tobytes(), "wh": (w, h)}


def frame(idx):
    if idx in CACHE:
        return CACHE[idx]
    item = STATE["items"][idx]
    data = _compute_raw(item) if STATE["mode"] == "raw" else _compute_prep(item)
    if data is None:
        data = {"rgb": _png(np.zeros((8, 8, 3), np.uint8)), "ndci": None,
                "draft": (np.zeros(64, np.uint8)).tobytes(), "wh": (8, 8)}
    CACHE[idx] = data
    return data


# ────────────────────────── 파이프라인 내보내기(_rgb.png + _refl.tif) ──────────────────────────
def _aligned_stack(item):
    """원본 프레임 → 정렬된 5밴드 [Blue,Green,Red,RedEdge,NIR] (5,H,W) float32.
    make_target.py 는 밴드1(G)·4(NIR)로 NDWI, 밴드3(RE)·2(R)로 NDCI 를 계산한다."""
    d, cid = item["dir"], item["cid"]
    G = load_rad_flat(d, cid, "Green")               # 정렬 기준
    if G is None:
        return None
    al = {}
    for name in ("Blue", "Red", "Rededge", "Nir"):
        b = load_rad_flat(d, cid, name)
        if b is None:
            return None
        al[name] = _align(b, G)
    return np.stack([al["Blue"], G, al["Red"], al["Rededge"], al["Nir"]]).astype(np.float32)


def write_exports(idx):
    """저장 시 함께 호출 — make_target.py 가 소비할 _rgb.png(프레임 탐색용) + _refl.tif 생성.
    출력은 원본과 분리된 STATE['out'] 폴더로 나간다(원본 사진 폴더를 더럽히지 않음).
    ※ 반사율은 DLS 보정판이 아니라 방사보정 radiance 스케일 — 임계는 make_target --preview 로 고른다."""
    if STATE["mode"] != "raw":
        return None
    it = STATE["items"][idx]
    cid, out = it["cid"], STATE["out"]
    rgb_path = os.path.join(out, f"IMG_{cid}_rgb.png")
    refl_path = os.path.join(out, f"IMG_{cid}_refl.tif")
    if os.path.exists(rgb_path) and os.path.exists(refl_path):
        return refl_path
    stack = _aligned_stack(it)
    if stack is None:
        return None
    tifffile.imwrite(refl_path, stack)               # (5,H,W) — tifffile.imread 로 그대로 (5,H,W)
    if not os.path.exists(rgb_path):
        with open(rgb_path, "wb") as f:              # 캐시된 정렬 RGB PNG 재사용
            f.write(frame(idx)["rgb"])
    return refl_path


# ────────────────────────── 라우트 ──────────────────────────
@app.route("/")
def index():
    return send_file(os.path.join(HERE, "index.html"))


@app.route("/api/list")
def api_list():
    its = STATE["items"]
    return jsonify({
        "count": len(its),
        "names": [it["name"] for it in its],
        "done": [os.path.exists(it["region"]) for it in its],
        "mode": STATE["mode"],
    })


@app.route("/api/base/<int:idx>")
def api_base(idx):
    bg = request.args.get("bg", "rgb")
    f = frame(idx)
    data = f["ndci"] if (bg == "ndci" and f["ndci"]) else f["rgb"]
    return Response(data, mimetype="image/png")


@app.route("/api/region/<int:idx>")
def api_region(idx):
    """저장본 있으면 그것, 없으면 초안(draft). 원시 uint8 바이트(H*W, 0/1/2)로 반환."""
    f = frame(idx)
    w, h = f["wh"]
    it = STATE["items"][idx]
    if os.path.exists(it["region"]):
        arr = np.array(Image.open(it["region"]).convert("L"), np.uint8)
        if arr.shape == (h, w):
            body = arr.tobytes()
        else:
            body = f["draft"]
    else:
        body = f["draft"]
    return Response(body, mimetype="application/octet-stream",
                    headers={"X-W": str(w), "X-H": str(h)})


@app.route("/api/save", methods=["POST"])
def api_save():
    j = request.get_json(force=True)
    idx = int(j["idx"]); w = int(j["w"]); h = int(j["h"])
    raw = base64.b64decode(j["mask"])
    arr = np.frombuffer(raw, np.uint8)
    if arr.size != w * h:
        return jsonify({"ok": False, "err": f"크기 불일치 {arr.size}!={w*h}"}), 400
    arr = arr.reshape(h, w).copy()
    arr[(arr != WATER) & (arr != LAND) & (arr != IGNORE)] = IGNORE
    Image.fromarray(arr, "L").save(STATE["items"][idx]["region"])
    refl = write_exports(idx)                         # make_target 용 _rgb.png + _refl.tif 함께 내보내기
    frac = [float((arr == v).mean()) for v in (WATER, LAND, IGNORE)]
    return jsonify({"ok": True, "frac": frac, "refl": bool(refl)})


def main():
    ap = argparse.ArgumentParser(description="물·육지·제외 영역 라벨러 (웹)")
    ap.add_argument("--root", required=True, help="원본 프레임 폴더 또는 전처리 폴더")
    ap.add_argument("--out", default=None,
                    help="라벨/파생물 저장 폴더 (기본: <root>_labels — 원본 폴더와 분리)")
    ap.add_argument("--port", type=int, default=5001)
    ap.add_argument("--export-all", action="store_true",
                    help="라벨링 없이 모든 프레임의 _rgb.png+_refl.tif 만 미리 생성하고 종료")
    ap.add_argument("--extract-raw", metavar="DST",
                    help="폴더에서 원본 프레임(IMG_*_1~5.tif)만 DST 로 복사하고 종료(라벨 섞인 폴더 정리용)")
    a = ap.parse_args()
    root = os.path.abspath(a.root)                 # 상대경로는 실행 위치(cwd) 기준
    if not os.path.isdir(root):
        raise SystemExit(f"[에러] 폴더 없음: {root}")

    # 원본만 추출(라벨 파생물이 섞인 폴더에서 IMG_*_[1-5].tif 만 뽑아냄)
    if a.extract_raw:
        dst = os.path.abspath(a.extract_raw)
        os.makedirs(dst, exist_ok=True)
        srcs = sorted(glob.glob(os.path.join(root, "**", "IMG_*_[1-5].tif"), recursive=True))
        for p in srcs:
            shutil.copy2(p, os.path.join(dst, os.path.basename(p)))
        print(f"원본 프레임 {len(srcs)}개 → {dst}  (라벨·파생물 제외)")
        return

    STATE["items"], STATE["mode"] = scan(root)
    STATE["root"] = root
    if not STATE["items"]:
        raise SystemExit(f"[에러] 프레임 없음(IMG_*_1.tif 또는 *_rgb.png): {root}")

    # 출력 폴더(원본과 분리) — 라벨/파생물은 여기에만 쌓인다
    out = os.path.abspath(a.out) if a.out else (root.rstrip("/") + "_labels")
    os.makedirs(out, exist_ok=True)
    STATE["out"] = out
    for it in STATE["items"]:
        it["region"] = os.path.join(out, f"{it['name']}_region.png")

    if a.export_all:
        if STATE["mode"] != "raw":
            raise SystemExit("[알림] 전처리(prep) 폴더엔 이미 _refl.tif 가 있어 내보낼 것이 없습니다.")
        print(f"_rgb.png + _refl.tif 내보내기 — {len(STATE['items'])}개 프레임")
        ok = 0
        for i in range(len(STATE["items"])):
            r = write_exports(i)
            ok += bool(r)
            print(f"  {i+1}/{len(STATE['items'])} {STATE['items'][i]['name']} {'OK' if r else '실패'}")
        print(f"완료 {ok}개 → 이제 make_target.py --input {out} --preview 로 임계 선택")
        return

    done = sum(os.path.exists(it["region"]) for it in STATE["items"])
    print(f"[{STATE['mode']} 모드] 프레임 {len(STATE['items'])}개 (저장됨 {done}개)")
    print(f"  원본: {root}")
    print(f"  출력: {out}   (라벨·_refl·_rgb 는 여기에만 — 원본은 그대로)")
    print(f"  → http://127.0.0.1:{a.port}")
    app.run(host="127.0.0.1", port=a.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
