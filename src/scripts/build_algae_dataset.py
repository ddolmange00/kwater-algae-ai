#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""낱장 5밴드 원본 프레임 → '녹조 라벨' 학습 데이터셋 구축. All.tif 불필요.

각 캡처마다:
  - 녹조 라벨(이진 마스크)  = 물(NDWI>0) & NDCI>0 & 식생아님(NDVI<0.3) + 작은성분(<300px)제거
                            → masks/IMG_XXXX.png (녹조=흰255, 배경=검0)
  - QC 미리보기            = 원본 RGB에 녹조 빨강 오버레이  → preview/IMG_XXXX.png (반해상도)
  - 요약                   = 물%·녹조%                    → _summary.csv

임계값 근거(데이터로 확인): 물영역 NDCI Otsu 자동임계 = +0.016 ≈ 0 → 'NDCI>0'(RedEdge>Red = 엽록소).
식생 배제(2026-07-13): 오탐 78%가 육상·호안 식생(red-edge로 NDCI>0 발화)이었다 → NDVI<0.3로 제거.
  radiance 프레임에선 NDWI가 Green/NIR 스케일차로 편향돼 육상을 통과시키므로 NDVI 배제가 근본해결.

입력(학습 X)은 원본 5밴드 프레임을 그대로 쓴다(dataset_loader.py 가 온더플라이로 읽음).
→ 새 폴더에 쌓는 것은 '라벨(정답)'이고, 입력은 기존 원본 프레임.

사용:
  python scripts/build_algae_dataset.py 20220812
  python scripts/build_algae_dataset.py 20220819
"""
import os, sys, glob, csv, time, argparse
import numpy as np
from scipy import ndimage
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from green_algae_from_frames import load_rad, DATA_ROOT, ORDER  # 보정·밴드매핑 재사용

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트
OUT_ROOT = os.path.join(PROJ, "data", "03_derived", "algae_dataset_2022")

NDWI_THR = 0.0     # 물 = NDWI > 0 (느슨한 물 게이트)
NDCI_THR = 0.0     # 녹조 지수 = NDCI > 0  (Otsu +0.016 ≈ 0 로 확인)
# 식생 배제(2026-07-13 근본해결): 오탐의 78%가 육상·호안 식생이었다. radiance 프레임에선 NDWI가
#   Green/NIR 스케일차(~4배)로 편향돼 육상을 통과시키지만, NDVI는 Red≈NIR라 radiance로도 정상 →
#   NDVI≥0.3(식생: 숲 0.8~0.9)를 녹조에서 제외. 주의: 짙은 표면 녹조 스컴도 고NDVI라 제외될 수 있음
#   (이 데이터는 탁수 위주라 영향 작음). 임계 0.3은 FP제거 62~74% vs 수변신호 51~77% 보존의 균형.
#   (형태학 opening은 시도했으나 얇은 호안 녹조 띠를 26~48% 침식해 제거 — U-Net이 고립 speckle에 원래 강함.)
NDVI_VEG_THR = 0.3
# 작은 고립 성분 제거(2026-07-13): 라벨이 speckly(프레임당 성분 1000+개 = 보트·글린트점·노이즈).
#   area<300px 연결성분 제거 → 시각적으로 깨끗 + 보트/작은 인공물 제거. 호안 녹조는 큰 띠라 보존.
#   (건물은 크고 조각나 크기필터로 안 잡힘 → 개발지는 프레임 단위 제외로 별도 처리 = dataset_loader.DEV_EXCLUDE)
MIN_COMPONENT_PX = 300


def stretch(x):
    lo, hi = np.nanpercentile(x, 2), np.nanpercentile(x, 98)
    return np.clip((x - lo) / (hi - lo + 1e-9), 0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date", help="비행일 (20220812 / 20220819)")
    ap.add_argument("--limit", type=int, default=0, help="앞 N캡처만(0=전체)")
    a = ap.parse_args()

    date_dir = os.path.join(DATA_ROOT, a.date)
    if not os.path.isdir(date_dir):
        sys.exit(f"[에러] 날짜 폴더 없음: {date_dir}")

    out = os.path.join(OUT_ROOT, a.date)
    mask_dir = os.path.join(out, "masks")
    prev_dir = os.path.join(out, "preview")
    os.makedirs(mask_dir, exist_ok=True)
    os.makedirs(prev_dir, exist_ok=True)

    cids = [os.path.basename(f).split("_")[1]
            for f in sorted(glob.glob(os.path.join(date_dir, "Blue", "IMG_*_1.tif")))]
    if a.limit:
        cids = cids[:a.limit]

    print(f"[{a.date}] 라벨 생성 {len(cids)}캡처 → {out}")
    print(f"  녹조 = 물(NDWI>{NDWI_THR}) & NDCI>{NDCI_THR} & 식생아님(NDVI<{NDVI_VEG_THR}) & 성분≥{MIN_COMPONENT_PX}px | masks/ + QC preview/")

    rep = []
    t0 = time.time()
    ok = 0
    for i, cid in enumerate(cids, 1):
        rad = {b: load_rad(date_dir, cid, b) for b in ORDER}
        if any(v is None for v in rad.values()):
            rep.append([cid, "MISSING", "", ""]); continue
        B, G, R, RE, NIR = rad["Blue"], rad["Green"], rad["Red"], rad["Rededge"], rad["Nir"]

        with np.errstate(divide="ignore", invalid="ignore"):
            ndwi = np.where((G + NIR) != 0, (G - NIR) / (G + NIR), -1.0)
            ndci = np.where((RE + R) != 0, (RE - R) / (RE + R), np.nan)
            ndvi = np.where((NIR + R) != 0, (NIR - R) / (NIR + R), 1.0)  # 식생지수(radiance 정상)
        # ① 물영역 정의 = NDWI>0 이면서 식생 아님(NDVI<0.3).
        #    radiance NDWI만으론 Green/NIR 스케일차로 육상(숲)이 새어들어와 → NDVI로 육상을 확실히 배제.
        water = (ndwi > NDWI_THR) & (ndvi < NDVI_VEG_THR)
        # ② 녹조 = 물영역 안에서만 NDCI>0. 물영역 밖(육상·식생)은 전부 배경(0)으로 지워짐.
        algae = water & np.isfinite(ndci) & (ndci > NDCI_THR)
        # ③ 작은 고립 성분(보트·글린트점·speckle) 제거. 호안 녹조(큰 성분)는 보존.
        lab, ncomp = ndimage.label(algae)
        if ncomp:
            sizes = ndimage.sum(np.ones_like(algae, dtype=np.float32), lab, range(1, ncomp + 1))
            algae = np.isin(lab, np.where(sizes >= MIN_COMPONENT_PX)[0] + 1)

        # 라벨 마스크 PNG (녹조=255, 배경=0)  ← 학습 정답
        Image.fromarray((algae * 255).astype(np.uint8), mode="L").save(
            os.path.join(mask_dir, f"IMG_{cid}.png"))

        # QC 미리보기 (원본 RGB + 녹조 빨강, 반해상도로 용량 절약)
        rgb = np.dstack([stretch(R), stretch(G), stretch(B)])
        rgb[algae] = [1.0, 0.0, 0.0]
        prev = (rgb[::2, ::2] * 255).astype(np.uint8)
        Image.fromarray(prev, mode="RGB").save(os.path.join(prev_dir, f"IMG_{cid}.png"))

        wf = 100.0 * water.mean()
        af = 100.0 * algae.sum() / max(water.sum(), 1)   # 물 대비 녹조 비율
        rep.append([cid, "OK", f"{wf:.1f}", f"{af:.1f}"])
        ok += 1
        if i % 25 == 0 or i == len(cids):
            print(f"  {i}/{len(cids)}  (경과 {time.time()-t0:.1f}s)")

    with open(os.path.join(out, "_summary.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([f"# {a.date} 녹조 라벨: 물(NDWI>{NDWI_THR}) & NDCI>{NDCI_THR} & NDVI<{NDVI_VEG_THR}(식생배제). masks/=녹조255·배경0"])
        w.writerow(["capture", "status", "물비율%", "녹조비율%(물대비)"])
        w.writerows(rep)

    af_all = [float(r[3]) for r in rep if r[1] == "OK"]
    print(f"\n완료 {ok}/{len(cids)}캡처  ({time.time()-t0:.1f}s)")
    if af_all:
        print(f"  물 대비 녹조 평균 {np.mean(af_all):.1f}%  | 라벨: {mask_dir}")


if __name__ == "__main__":
    main()
