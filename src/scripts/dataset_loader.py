# -*- coding: utf-8 -*-
"""녹조 세그멘테이션 학습 로더 — 원본 5밴드 프레임(입력) + masks/ 라벨(정답)을 페어링.

- 입력 X : 원본 5밴드 프레임을 밴드 경량 방사보정 후 '동일 스케일'로 정규화한 (5,H,W).
           (밴드마다 따로 정규화하면 NDCI 비율이 깨져 학습이 안 됨 → SCALE 하나를 전 밴드 공통 적용)
- 정답 Y : build_algae_dataset.py 가 만든 masks/IMG_XXXX.png (녹조=255→1, 배경=0).

데이터 누수 주의(CLAUDE.md 함정①): 드론 프레임은 전후로 크게 겹침(overlap) → 한 날짜 안에서
무작위 분할하면 인접 프레임이 train·val에 섞여 성능이 과대평가된다.
→ 권장: 한 날짜를 통째로 train, 다른 날짜를 val 로 '장면 단위' 분할.
   예)  train = AlgaeFrameDataset(["20220812"])   /   val = AlgaeFrameDataset(["20220819"], train=False)

학습 팁(CLAUDE.md): smp.Unet(encoder_name="resnet34", in_channels=5, classes=1),
손실 = Dice + Focal(녹조 픽셀 소수 → 불균형), 평가 = 녹조 IoU + Recall + Precision.
"""
import os, glob
import numpy as np
from PIL import Image
import torch
from torch.utils.data import Dataset

from green_algae_from_frames import load_rad, DATA_ROOT, ORDER

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/scripts/ -> 프로젝트 루트
MASK_ROOT = os.path.join(PROJ, "data", "03_derived", "algae_dataset_2022")

# 캘리브레이션 반사판 프레임(이착륙 시 촬영, 실제 수역 아님) — 육안 검증(2026-07-13) 후 학습·검증 제외.
#  근거: MicaSense 패널 'RP02-1648238-SC' + QR 보정타깃 촬영본. NDCI 라벨규칙이 패널 주변 잔디를
#        녹조로 오탐(녹조 29~37%로 비정상). 마스크 파일은 보존하고 로더에서 런타임 스킵.
CALIB_EXCLUDE = {
    "20220812": {"0000", "0001", "0002", "0222"},
    "20220819": {"0000", "0001", "0002", "0166"},
}

# 개발지(건물·비닐하우스·마을) 프레임 — 육안 확인 후 제외(2026-07-13).
#   규칙 라벨이 인공물을 녹조로 오탐. 자동제거 불가(NIR상한=글린트수면 희생, 형태필터=실제 호안녹조
#   68~91% 제거, 밝은육지탐지=리조트 0148 미검출 — 4방법 실측 실패). 명확한 개발지만 수동 제외.
#   ※ 규칙 pseudo-label의 순도 한계: 진짜 "녹조만"은 실측 정답(AI Hub 점 등) 필요.
DEV_EXCLUDE = {
    "20220812": {"0040", "0081", "0123", "0124"},   # 마을·비닐하우스 2개 지점
    "20220819": {"0148"},                            # 리조트 단지
}


def excluded_cids(date):
    """학습 제외 = 캘리브레이션 패널 + 개발지 프레임."""
    return CALIB_EXCLUDE.get(date, set()) | DEV_EXCLUDE.get(date, set())

# 보정 radiance를 대략 [0,1]로. 전 밴드 '공통' 스케일이라 밴드 간 비율(NDCI/NDWI) 보존됨.
SCALE = 3.0e7


def normalize(date_dir, cid):
    """원본 5밴드 → 보정 → 공통 스케일 정규화 → (5,H,W) float32."""
    bands = [load_rad(date_dir, cid, b) for b in ORDER]  # ORDER=[B,G,R,RedEdge,NIR]
    x = np.stack(bands, 0)
    return np.clip(x / SCALE, 0.0, 4.0).astype(np.float32)


class AlgaeFrameDataset(Dataset):
    def __init__(self, dates, patch=256, train=True):
        self.items = []   # (date, cid)
        for d in dates:
            skip = excluded_cids(d)
            for m in sorted(glob.glob(os.path.join(MASK_ROOT, d, "masks", "IMG_*.png"))):
                cid = os.path.basename(m).split("_")[1].split(".")[0]
                if cid in skip:                       # 캘리브레이션 패널 프레임 제외
                    continue
                self.items.append((d, cid))
        if not self.items:
            raise RuntimeError(f"라벨을 못 찾음: {MASK_ROOT}/<date>/masks. 먼저 build_algae_dataset.py 실행.")
        self.patch = patch
        self.train = train

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        date, cid = self.items[i]
        date_dir = os.path.join(DATA_ROOT, date)
        x = normalize(date_dir, cid)                                   # (5,H,W)
        y = (np.asarray(Image.open(os.path.join(MASK_ROOT, date, "masks", f"IMG_{cid}.png"))) > 127
             ).astype(np.float32)                                     # (H,W) {0,1}

        _, H, W = x.shape
        p = self.patch
        if self.train and p and H > p and W > p:
            top = np.random.randint(0, H - p); left = np.random.randint(0, W - p)
            x = x[:, top:top + p, left:left + p]; y = y[top:top + p, left:left + p]
            if np.random.rand() < 0.5:
                x = x[:, :, ::-1].copy(); y = y[:, ::-1].copy()
            if np.random.rand() < 0.5:
                x = x[:, ::-1, :].copy(); y = y[::-1, :].copy()
            k = np.random.randint(0, 4)
            if k:
                x = np.rot90(x, k, (1, 2)).copy(); y = np.rot90(y, k).copy()

        return torch.from_numpy(x), torch.from_numpy(y)[None]         # X(5,h,w), Y(1,h,w)
