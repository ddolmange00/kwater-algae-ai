#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""자체완결형 학습셋 패키징 — 정규화 입력(5밴드) + 녹조 라벨 + split을 한 폴더에.

원본 프레임/iCloud 의존 없이 이 폴더 하나로 바로 학습(로컬·Kaggle·팀원 공유).
라벨은 build_algae_dataset.py 가 만든 '깨끗한 마스크'를 그대로 재사용(라벨 로직 중복 금지·SSOT).
  라벨 규칙 = 물영역(NDWI>0 & 식생아님 NDVI<0.3) 안에서만 NDCI>0.
  캘리브레이션 반사판 프레임(dataset_loader.CALIB_EXCLUDE)은 제외.

구조:
  algae_trainset/
    README.md · manifest.csv
    train/images/<date>_<cid>.npz(키 x: float16 (5,H,W))  train/masks/<date>_<cid>.png(uint8 0/255)
    val/  images/...                                       val/  masks/...
  split: train=20220812 / val=20220819 (장면단위 — 누수 차단)

사용:
  python scripts/build_trainset.py
"""
import os, sys, glob, csv, time
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dataset_loader import normalize, MASK_ROOT, excluded_cids
from green_algae_from_frames import DATA_ROOT

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트
OUT = os.path.join(PROJ, "data", "03_derived", "algae_trainset")
SPLIT = {"20220812": "train", "20220819": "val"}   # 장면(비행일) 단위 분할


def main():
    manifest = []
    t0 = time.time()
    for date, split in SPLIT.items():
        img_dir = os.path.join(OUT, split, "images")
        msk_dir = os.path.join(OUT, split, "masks")
        os.makedirs(img_dir, exist_ok=True)
        os.makedirs(msk_dir, exist_ok=True)
        skip = excluded_cids(date)
        masks = sorted(glob.glob(os.path.join(MASK_ROOT, date, "masks", "IMG_*.png")))
        date_dir = os.path.join(DATA_ROOT, date)
        n = 0
        for mp in masks:
            cid = os.path.basename(mp).split("_")[1].split(".")[0]
            if cid in skip:
                continue
            x = normalize(date_dir, cid).astype(np.float16)         # (5,H,W) 정규화 입력
            y = np.asarray(Image.open(mp))                          # (H,W) 0/255 라벨
            key = f"{date}_{cid}"
            np.savez_compressed(os.path.join(img_dir, key + ".npz"), x=x)
            Image.fromarray(y.astype(np.uint8), mode="L").save(os.path.join(msk_dir, key + ".png"))
            manifest.append([key, date, split, int(x.shape[1]), int(x.shape[2]),
                             round(100.0 * (y > 127).mean(), 3)])
            n += 1
            if n % 25 == 0:
                print(f"  [{split}] {n}개 (경과 {time.time()-t0:.0f}s)")
        print(f"[{date}→{split}] {n}프레임 패키징 완료")

    # manifest
    with open(os.path.join(OUT, "manifest.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["key", "date", "split", "H", "W", "녹조px비율%(전체대비)"])
        w.writerows(manifest)

    ntr = sum(1 for r in manifest if r[2] == "train")
    nva = sum(1 for r in manifest if r[2] == "val")
    # 용량 집계
    def dirsize(p):
        return sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(p) for f in fs)
    gb = dirsize(OUT) / 1e9
    _write_readme(ntr, nva, gb)
    print(f"\n완료: train {ntr} + val {nva} = {len(manifest)}프레임  | 폴더 {gb:.2f}GB  ({time.time()-t0:.0f}s)")
    print(f"  → {OUT}")


def _write_readme(ntr, nva, gb):
    txt = f"""# algae_trainset — 녹조 세그멘테이션 자체완결형 학습셋

원본 프레임/iCloud 의존 없이 **이 폴더 하나로 바로 학습**. (2026-07-13 생성)

## 구성
- `train/` = 20220812 ({ntr}프레임) · `val/` = 20220819 ({nva}프레임) — **장면(비행일) 단위 분할로 누수 차단**
- `images/<key>.npz` : 키 `x` = 정규화된 5밴드 입력 float16 (5, 960, 1280)
    - 밴드순서 [Blue, Green, Red, RedEdge, NIR], 전밴드 공통 SCALE(3e7) 정규화 → 밴드비(NDWI/NDCI) 보존
- `masks/<key>.png`  : 녹조 라벨 uint8, 녹조=255 / 배경=0
- `manifest.csv` : key·date·split·크기·녹조px비율
- 총 용량 ≈ {gb:.2f}GB

## 라벨 규칙 (pseudo-label)
`녹조 = 물영역(NDWI>0 & 식생아님 NDVI<0.3) 안에서 NDCI>0`
- **NDVI<0.3**: 육상·호안 식생 배제(오탐의 78%였음). radiance 프레임에선 NDWI가 Green/NIR 스케일차로
  육상을 통과시키므로 NDVI 배제가 근본해결. (NDVI는 Red≈NIR라 radiance로도 정상.)
- 캘리브레이션 반사판 프레임(0812:0000-0002,0222 / 0819:0000-0002,0166) 제외.

## 정직한 한계
- 라벨은 규칙 기반 pseudo-label(Chl-a 정량 정답 아님) → "NDCI 규칙 재현·일반화" 실증용.
- **건물·밝은 인공물 잔여 오탐**(소수 프레임): 식생 아니라 NDVI로 안 걸림. NIR 상한은 글린트 수면까지
  지워 미적용. 필요 시 해당 프레임 수동 제외 권장.
- 짙은 표면 녹조 스컴은 고NDVI라 식생과 함께 배제될 수 있음(이 데이터는 탁수 위주라 영향 작음).

## 학습
```
python scripts/train.py --trainset data/03_derived/algae_trainset --epochs 12
```
Kaggle: 이 폴더를 데이터셋으로 업로드 → `--trainset <kaggle입력경로>` (device 자동 CUDA).
"""
    with open(os.path.join(OUT, "README.md"), "w", encoding="utf-8") as f:
        f.write(txt)


if __name__ == "__main__":
    main()
