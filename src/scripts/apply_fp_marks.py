# -*- coding: utf-8 -*-
"""사람이 칠한 오탐/미탐을 학습 라벨에 반영한다 — 도구와 학습을 잇는 배관.

    python src/scripts/apply_fp_marks.py                       # 기본 데이터셋에 적용
    python src/scripts/apply_fp_marks.py --data <경로> --out y_fp.u8
    python src/scripts/apply_fp_marks.py --dry                 # 바뀌는 양만 보고 안 쓴다

무엇을 잇는가
-------------
`apps/fp_marker` 가 저장하는 것 = `data/03_derived/fp_marks/<촬영일>.png`
    1~5 = 사람이 "확실히 녹조 아님" 이라 칠한 곳   (배·부표·구조물·돌·섬·정반사)
    6   = 사람이 "확실히 녹조 맞음" 이라 칠한 곳

기존 라벨 `y.u8` 은 **K-water greenalgae 를 옮긴 것**이라 사람 판단이 안 들어가 있다.
이 스크립트가 그 위에 사람 판단을 덮어 `y_fp.u8` 을 만든다.

    1~5 로 칠한 곳 → 0 (녹조 아님)
    6   로 칠한 곳 → 1 (녹조 맞음)
    255(비물·학습제외)는 **건드리지 않는다** — 물 밖은 원래 학습에서 빠진다

학습에서 쓰는 법 (train_seg.py 수정 불필요)
-------------------------------------------
    python src/scripts/train_seg.py --data <데이터셋> --labels y_fp.u8 --name fp_v1

`--labels` 는 임계 4벌 비교용으로 이미 있던 스위치다. `x.f16` 을 공유하므로
55GB 를 다시 만들거나 학교 GPU 로 다시 보낼 필요가 없다.

격자 정합
---------
칠한 것은 **K-water All.tif 격자(EPSG:4326)** 위에 있고 (도구가 그 위에서 보여준다),
타일은 **우리 ODM 격자(EPSG:32652)** 위에 있다. 그래서 재투영이 한 번 필요하다.
`make_tiles.py` 가 라벨을 옮길 때 쓴 것과 같은 방법(최근접)이며 정합오차는 약 2m 다.
소스가 `all` 인 데이터셋이면 격자가 같으므로 재투영을 건너뛴다.
"""

import argparse
import json
import os
import sys

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "analysis"))
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DERIVED = os.path.join(PROJ, "data", "03_derived")
RAW = os.path.join(PROJ, "data", "01_raw")
MARKS = os.path.join(DERIVED, "fp_marks")
DEFAULT_DATA = os.path.join(PROJ, "data", "06_dataset", "tiles_odm")

TILE = 512
IGNORE = 255
NEG = (1, 2, 3, 4, 5)      # 녹조 아님 → 0
POS = (6,)                 # 녹조 맞음 → 1


def marks_on_grid(date, source, shape):
    """그 촬영일의 칠한 것을 타일 격자에 맞춰 돌려준다. 없으면 None.

    반환값은 원본 유형값(0~6) 그대로다 — 어느 유형이 몇 화소를 바꿨는지 세려면 필요하다.
    """
    p = os.path.join(MARKS, f"{date}.png")
    if not os.path.isfile(p):
        return None
    mk = np.asarray(Image.open(p).convert("L"))

    if source == "all":                     # 격자가 같다
        return mk if mk.shape == shape else None

    import rasterio
    from rasterio.warp import reproject
    from rasterio.enums import Resampling
    kp = os.path.join(RAW, date, "Analysis", "All.tif")
    op = os.path.join(DERIVED, "ortho_odm", f"{date}_odm.tif")
    if not (os.path.isfile(kp) and os.path.isfile(op)):
        return None
    with rasterio.open(kp) as s:
        if mk.shape != (s.height, s.width):
            print(f"    ⚠ {date}: 칠한 격자 {mk.shape} != All.tif {(s.height, s.width)} — 건너뜀")
            return None
        k_tr, k_crs = s.transform, s.crs
    with rasterio.open(op) as s:
        if (s.height, s.width) != shape:
            print(f"    ⚠ {date}: ODM 격자 {(s.height, s.width)} != 타일 기준 {shape} — 건너뜀")
            return None
        o_tr, o_crs = s.transform, s.crs
    out = np.zeros(shape, np.uint8)
    reproject(mk, out, src_transform=k_tr, src_crs=k_crs,
              dst_transform=o_tr, dst_crs=o_crs, resampling=Resampling.nearest,
              src_nodata=0, dst_nodata=0)
    return out


def scene_shape(date, source):
    """그 촬영일 라벨 격자 크기 — 타일 좌표(y0,x0)가 이 격자 기준이다."""
    import rasterio
    p = (os.path.join(RAW, date, "Analysis", "All.tif") if source == "all"
         else os.path.join(DERIVED, "ortho_odm", f"{date}_odm.tif"))
    if not os.path.isfile(p):
        return None
    with rasterio.open(p) as s:
        return (s.height, s.width)


def main():
    global MARKS
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=DEFAULT_DATA, help="타일 데이터셋 경로")
    ap.add_argument("--base", default="y.u8", help="바탕이 될 라벨")
    ap.add_argument("--out", default="y_fp.u8", help="사람 판단을 덮은 결과")
    ap.add_argument("--dry", action="store_true", help="바뀌는 양만 세고 파일은 안 쓴다")
    ap.add_argument("--marks", default=MARKS, help="칠한 것이 있는 폴더 (기본 data/03_derived/fp_marks)")
    a = ap.parse_args()
    MARKS = a.marks

    idx = json.load(open(os.path.join(a.data, "index.json"), encoding="utf-8"))
    n, h, w = (idx["shape"][k] for k in ("n", "h", "w"))
    source = idx.get("source", "odm")
    frames = idx["frames"]
    if len(frames) != n:
        sys.exit(f"index.json 이 어긋난다: frames {len(frames)} != n {n}")

    # ⚠ 확장자는 .u8 이지만 내용은 **npy**(128바이트 헤더)다. train_seg.py:104 도 np.load 로 연다.
    #   np.memmap 으로 열면 헤더 128바이트 때문에 reshape 이 어긋난다.
    y = np.load(os.path.join(a.data, a.base), mmap_mode="r")
    if y.shape != (n, h, w):
        sys.exit(f"{a.base} 모양 {y.shape} != index.json {(n, h, w)}")
    painted = ({x[:-4] for x in os.listdir(MARKS) if x.endswith(".png")}
               if os.path.isdir(MARKS) else set())
    have = sorted({f["date"] for f in frames} & painted)
    if not have:
        sys.exit(f"칠한 것이 없다: {MARKS}\n먼저 python apps/fp_marker/run.py 로 칠할 것")

    print(f"데이터셋 {a.data}")
    print(f"  타일 {n:,}장 · 격자 {h}x{w} · 소스 {source} · 바탕 {a.base}")
    print(f"  칠한 촬영일 {len(have)}/{len({f['date'] for f in frames})}일: {', '.join(have)}\n")

    out = np.array(y)                       # 바탕을 통째로 복사해 그 위에 덮는다
    tot = {"→0": 0, "→1": 0, "타일": 0}
    for date in have:
        shp = scene_shape(date, source)
        if shp is None:
            print(f"  {date}  원본 없음 — 건너뜀")
            continue
        mk = marks_on_grid(date, source, shp)
        if mk is None:
            continue
        neg, pos = np.isin(mk, NEG), np.isin(mk, POS)
        c0 = c1 = nt = 0
        for f in frames:
            if f["date"] != date:
                continue
            y0, x0 = f["y0"], f["x0"]
            sn = neg[y0:y0 + TILE, x0:x0 + TILE]
            sp = pos[y0:y0 + TILE, x0:x0 + TILE]
            if sn.shape != (TILE, TILE):    # 격자 끝 — 칠한 것이 닿지 않는다
                continue
            t = out[f["i"]]
            keep = t != IGNORE              # 비물은 사람이 칠했어도 학습제외를 유지한다
            a0 = sn & keep & (t != 0)
            a1 = sp & keep & (t != 1)
            if a0.any() or a1.any():
                t[a0] = 0
                t[a1] = 1
                nt += 1
            c0 += int(a0.sum()); c1 += int(a1.sum())
        print(f"  {date}  칠한화소 {int((mk>0).sum()):>10,}  →0 {c0:>9,}  →1 {c1:>9,}  "
              f"바뀐타일 {nt:>4}")
        tot["→0"] += c0; tot["→1"] += c1; tot["타일"] += nt

    print(f"\n합계  →0 {tot['→0']:,}화소 · →1 {tot['→1']:,}화소 · 바뀐 타일 {tot['타일']:,}장")
    base_pos = int((np.asarray(y) == 1).sum())
    new_pos = int((out == 1).sum())
    print(f"양성화소 {base_pos:,} → {new_pos:,} ({(new_pos-base_pos)/max(base_pos,1)*100:+.2f}%)")

    if a.dry:
        print("\n--dry 라 파일은 쓰지 않았다")
        return
    p = os.path.join(a.data, a.out)
    # np.save 는 이름 끝에 .npy 를 붙여버린다 — train_seg 는 `y_fp.u8` 그대로를 찾으므로
    # 헤더를 직접 써서 이름을 지킨다 (내용은 y.u8 과 같은 npy 형식).
    with open(p, "wb") as f:
        np.lib.format.write_array(f, out)
    print(f"\n→ {p}  ({os.path.getsize(p)/1e9:.2f} GB)")
    print(f"   학습:  python src/scripts/train_seg.py --data {a.data} --labels {a.out}")


if __name__ == "__main__":
    main()
