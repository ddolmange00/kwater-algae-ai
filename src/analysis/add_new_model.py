# -*- coding: utf-8 -*-
"""새로 학습한 모델의 판정 결과를 오탐 검수 도구(fp_marker)에 등록한다.

    python src/analysis/add_new_model.py                 # 전부
    python src/analysis/add_new_model.py --only unet3    # 한 모델만
    python src/analysis/add_new_model.py --list          # 등록된 것만 보기

무엇을 하나
-----------
팀원이 `data/03_derived/new_model/<모델키>/` 에 촬영일별 래스터를 떨궈 두면,
그것을 검수 도구가 읽는 격자로 맞춰 `baseline24/<촬영일>/view_<모델키>.f16` 로 굽고
`baseline24/judges.json` 에 등재한다. 그러면 fp_marker 가 **코드 수정 없이**
그 모델을 기존식(식②·식①)과 나란히 채점한다.

입력 규약 (자세한 것은 data/03_derived/new_model/읽어보세요.md)
--------------------------------------------------------------
    new_model/<모델키>/model.json      이름·임계값 (없어도 된다 — 기본값으로 돈다)
    new_model/<모델키>/<촬영일>.tif    확률(0~1) 또는 지수 래스터. .npy · .png 도 된다

    GeoTIFF 는 좌표계·경계를 읽어 그 촬영일 검수 격자로 재투영한다.
    .npy · .png 는 좌표 정보가 없으므로 배열 크기만 최근접 리샘플한다.

왜 f16 인가 — 검수 도구가 이미 그 형식을 읽는다(`build_baseline24.py` · `add_model_layers.py`).
새 형식을 만들면 읽는 쪽을 두 벌로 만들게 된다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _paths import DERIVED, RAW  # noqa: E402

BASE = os.path.join(DERIVED, "baseline24")
DROP = os.path.join(DERIVED, "new_model")
MANIFEST = os.path.join(BASE, "judges.json")

# 도구에 원래 있던 세 모델 — 매니페스트가 이것과 충돌하지 않게 막는다
RESERVED = {"rgb", "water", "vwater", "vbase", "vsat", "m2", "wline", "vdim",
            "ndci", "chla", "honam", "model", "model_att", "model_new"}

EXT = (".tif", ".tiff", ".npy", ".png")


# ── 래스터 읽기 ──────────────────────────────────────────────────────
def read_raster(path):
    """(H, W) float32 — 확률이든 지수든 값 그대로. 실패하면 None."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".npy":
        a = np.load(path, allow_pickle=False)
    elif ext in (".tif", ".tiff"):
        import tifffile
        a = tifffile.imread(path)
    else:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        im = Image.open(path)
        a = np.asarray(im.convert("F") if im.mode not in ("L", "I;16") else im)
        if im.mode == "L":                      # 8bit 로 저장했으면 0~1 로 되돌린다
            a = a.astype(np.float32) / 255.0
    a = np.asarray(a)
    if a.ndim == 3:
        # 밴드가 여럿이면 첫 밴드. (H,W,C) 와 (C,H,W) 를 모양으로 가른다
        a = a[..., 0] if a.shape[-1] <= 4 else a[0]
    if a.ndim != 2:
        return None
    return np.asarray(a, np.float32)


def resample_nearest(a, nh, nw):
    """검수 격자에 맞춘다. 확률·지수라도 **최근접**을 쓴다 —
    선형 보간은 없던 중간값을 만들어 임계 판정을 흐린다."""
    h, w = a.shape
    if (h, w) == (nh, nw):
        return a
    yi = np.clip((np.arange(nh) * h / nh).astype(int), 0, h - 1)
    xi = np.clip((np.arange(nw) * w / nw).astype(int), 0, w - 1)
    return a[yi][:, xi]


def align_raster(path, date, nh, nw):
    """입력 한 장을 검수 축소 격자에 맞춘다.

    GeoTIFF 는 원본 `All.tif`의 실제 CRS·bounds를 기준으로 재투영한다. 좌표 없는
    배열은 공간 정합을 증명할 수 없으므로 기존처럼 shape만 맞추되 그 사실을 메타에 남긴다.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".tif", ".tiff"):
        a = read_raster(path)
        if a is None:
            return None, None
        src_shape = a.shape
        return resample_nearest(a, nh, nw), {
            "방법": "배열크기 최근접 — 좌표 미확인",
            "원본격자": [int(src_shape[0]), int(src_shape[1])],
        }

    import rasterio
    from affine import Affine
    from rasterio.warp import Resampling, reproject

    ref_path = os.path.join(RAW, date, "Analysis", "All.tif")
    if not os.path.isfile(ref_path):
        raise ValueError(f"기준 GeoTIFF 없음: {ref_path}")
    with rasterio.open(path) as src, rasterio.open(ref_path) as ref:
        if src.count < 1:
            raise ValueError("GeoTIFF 밴드가 없습니다")
        if src.crs is None or ref.crs is None:
            raise ValueError("GeoTIFF 좌표계(CRS)가 없습니다")
        dst = np.full((nh, nw), np.nan, np.float32)
        dst_transform = ref.transform * Affine.scale(ref.width / nw, ref.height / nh)
        reproject(
            source=rasterio.band(src, 1),
            destination=dst,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src.nodata,
            dst_transform=dst_transform,
            dst_crs=ref.crs,
            dst_nodata=np.nan,
            resampling=Resampling.nearest,
            init_dest_nodata=True,
        )
        return dst, {
            "방법": "GeoTIFF 좌표 재투영",
            "원본격자": [int(src.height), int(src.width)],
            "원본CRS": src.crs.to_string(),
            "기준CRS": ref.crs.to_string(),
            "유효비율%": round(float(np.isfinite(dst).mean() * 100), 3),
        }


# ── 매니페스트 ───────────────────────────────────────────────────────
def load_manifest():
    if os.path.isfile(MANIFEST):
        with open(MANIFEST, encoding="utf-8") as f:
            return json.load(f)
    return {"_설명": "fp_marker 가 채점할 추가 판정 목록. add_new_model.py 가 갱신한다.",
            "judges": []}


def save_manifest(m):
    os.makedirs(BASE, exist_ok=True)
    tmp = MANIFEST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    os.replace(tmp, MANIFEST)


def put_judge(m, entry):
    js = [j for j in m.get("judges", []) if j.get("key") != entry["key"]]
    js.append(entry)
    js.sort(key=lambda j: j["key"])
    m["judges"] = js
    return m


# ── 한 모델 ──────────────────────────────────────────────────────────
def run_one(key, log=print):
    src = os.path.join(DROP, key)
    cfg = {}
    cp = os.path.join(src, "model.json")
    if os.path.isfile(cp):
        with open(cp, encoding="utf-8") as f:
            cfg = json.load(f)

    name = cfg.get("이름") or cfg.get("name") or key
    tau = cfg.get("tau")
    top_pct = cfg.get("상위%") or cfg.get("top_pct")
    if tau is None and top_pct is None:
        tau = 0.5          # 확률 기본값. 지수라면 model.json 에 tau 또는 상위% 를 적을 것
        log(f"    임계값이 없어 tau=0.5 로 둡니다 — model.json 에 적으면 그 값을 씁니다.")

    files = sorted(f for f in os.listdir(src)
                   if os.path.splitext(f)[1].lower() in EXT
                   and os.path.splitext(f)[0].isdigit()
                   and len(os.path.splitext(f)[0]) == 8)
    if not files:
        log(f"    래스터가 없습니다 ({src}) — <촬영일>.tif|npy|png 이름이어야 합니다.")
        return None

    done, skipped = [], []
    for fn in files:
        date = os.path.splitext(fn)[0]
        d = os.path.join(BASE, date)
        mp = os.path.join(d, "meta.json")
        if not os.path.isfile(mp):
            skipped.append((date, "baseline24 에 그 촬영일이 없습니다"))
            continue
        with open(mp, encoding="utf-8") as f:
            meta = json.load(f)
        # 검수 도구의 축소본 격자. add_model_layers.py 와 같은 규칙을 쓴다.
        vh, vw = (meta.get("축소본") or {}).get("rgb") or meta["격자"]

        try:
            a, alignment = align_raster(os.path.join(src, fn), date, int(vh), int(vw))
        except Exception as ex:
            skipped.append((date, f"공간 정합 실패: {ex}"))
            continue
        if a is None:
            skipped.append((date, "래스터를 2차원으로 읽지 못했습니다"))
            continue
        np.asarray(a, np.float16).tofile(os.path.join(d, f"view_{key}.f16"))

        # 그 촬영일 meta 에도 남긴다 — 어떤 모델이 얹혔는지 폴더만 봐도 알 수 있게
        meta.setdefault("모델", {})[key] = {
            "이름": name, "출처": f"new_model/{key}/{fn}",
            "공간정합": alignment,
            "임계": ({"tau": tau} if tau is not None else {"상위%": top_pct}),
        }
        with open(mp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)

        v = np.asarray(a, np.float32)
        fin = v[np.isfinite(v)]
        src_shape = alignment["원본격자"]
        log(f"    {date}  {src_shape[1]}x{src_shape[0]} → {vw}x{vh} · {alignment['방법']}"
            f"   값 p50 {np.median(fin):.4f} · p99 {np.percentile(fin, 99):.4f}"
            if fin.size else f"    {date}  값이 전부 비어 있습니다")
        done.append(date)

    for date, why in skipped:
        log(f"    [건너뜀] {date} — {why}")
    if not done:
        return None

    entry = {"key": key, "이름": name, "설명": cfg.get("설명") or cfg.get("note") or "",
             "dates": done, "n_dates": len(done)}
    if tau is not None:
        entry["tau"] = float(tau)
    else:
        entry["상위%"] = float(top_pct)
    return entry


def main():
    global DROP
    ap = argparse.ArgumentParser(description="새 모델 판정을 오탐 검수 도구에 등록한다")
    ap.add_argument("--only", help="모델키 하나만")
    ap.add_argument("--list", action="store_true", help="등록된 판정 목록만 보기")
    ap.add_argument("--drop", default=DROP,
                    help="<모델키>/<촬영일>.tif 폴더 (기본: data/03_derived/new_model)")
    a = ap.parse_args()
    DROP = os.path.abspath(a.drop)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    if a.list:
        m = load_manifest()
        if not m.get("judges"):
            print("등록된 추가 판정이 없습니다.")
            return
        for j in m["judges"]:
            th = (f"tau {j['tau']}" if "tau" in j else f"상위 {j['상위%']}%")
            print(f"  {j['key']:<14} {j['이름']:<20} {th:<12} {j['n_dates']}일  {j.get('설명','')}")
        return

    if not os.path.isdir(BASE):
        sys.exit(f"기준 산출물이 없습니다: {BASE}\n  먼저 python src/analysis/build_baseline24.py")
    os.makedirs(DROP, exist_ok=True)

    keys = ([a.only] if a.only else
            sorted(k for k in os.listdir(DROP)
                   if os.path.isdir(os.path.join(DROP, k)) and not k.startswith("_")))
    if not keys:
        print(f"넣을 것이 없습니다. {DROP} 아래에 <모델키>/ 폴더를 만들고 결과를 넣으십시오.")
        print("  형식 = data/03_derived/new_model/읽어보세요.md")
        return

    m = load_manifest()
    n = 0
    for key in keys:
        print(f"\n[{key}]")
        if key in RESERVED:
            print(f"    이름이 도구의 기존 레이어와 겹칩니다 — 다른 이름으로 바꾸십시오.")
            continue
        if not os.path.isdir(os.path.join(DROP, key)):
            print(f"    폴더가 없습니다: {os.path.join(DROP, key)}")
            continue
        entry = run_one(key)
        if entry:
            m = put_judge(m, entry)
            n += 1
            th = (f"tau {entry['tau']}" if "tau" in entry else f"상위 {entry['상위%']}%")
            print(f"    등록 — {entry['이름']} · {th} · {entry['n_dates']}일")

    if n:
        save_manifest(m)
        print(f"\n  {MANIFEST} 갱신 ({n}개 모델)")
        print("  다음:  apps/fp_marker/실행.bat  →  촬영일 선택 → [채점] 에서 기존식과 나란히 봅니다.")
    else:
        print("\n  등록된 모델이 없습니다.")


if __name__ == "__main__":
    main()
