# -*- coding: utf-8 -*-
"""학습 데이터셋 로더.

`IMG_XXXX.npz` 는 다음을 담는다:
  - x   : 5밴드 raw DN, uint16, (5, H, W)  [B, G, R, RedEdge, NIR]
  - y   : 녹조지수 라벨, float16, (H, W)   (육지 = NaN)
  - cal : 밴드 경량보정 계수, float32, (5, 2)  [BlackLevel, ExposureTime*gain]

입력은 밴드 경량 방사보정 rad=(DN-BL)/(exp*gain) 후 SCALE로 [0,~1] 정규화하여
밴드 게인차를 제거한다. 학습 시 랜덤 패치 크롭 + 뒤집기/90도 회전 증강.
"""
import glob
import os
from typing import List, Optional

import numpy as np
import torch
from torch.utils.data import Dataset

SCALE = 3.0e7   # 보정 radiance를 대략 [0,1] 범위로 (BatchNorm이 잔여 스케일 처리)


def normalize(raw: np.ndarray, cal: np.ndarray) -> np.ndarray:
    """raw DN (5,H,W) + cal (5,2) → 정규화 입력 (5,H,W) float32."""
    rad = (raw.astype(np.float32) - cal[:, 0][:, None, None]) / cal[:, 1][:, None, None]
    return np.clip(rad / SCALE, 0.0, 4.0).astype(np.float32)


class GreenAlgaeSet(Dataset):
    def __init__(self, root: str, patch: Optional[int] = 256, train: bool = True,
                 files: Optional[List[str]] = None):
        self.files = files if files is not None else sorted(glob.glob(os.path.join(root, "IMG_*.npz")))
        self.patch = patch
        self.train = train

    def __len__(self) -> int:
        return len(self.files)

    def __getitem__(self, i: int):
        d = np.load(self.files[i])
        x = normalize(d["x"], d["cal"].astype(np.float32))   # (5,H,W)
        y = d["y"].astype(np.float32)                        # (H,W), NaN=육지
        mask = np.isfinite(y).astype(np.float32)             # 1=물
        y = np.nan_to_num(y, nan=0.0)

        _, H, W = x.shape
        p = self.patch
        if self.train and p and H > p and W > p:
            top = np.random.randint(0, H - p); left = np.random.randint(0, W - p)
            x = x[:, top:top + p, left:left + p]
            y = y[top:top + p, left:left + p]; mask = mask[top:top + p, left:left + p]
            if np.random.rand() < 0.5:
                x = x[:, :, ::-1].copy(); y = y[:, ::-1].copy(); mask = mask[:, ::-1].copy()
            if np.random.rand() < 0.5:
                x = x[:, ::-1, :].copy(); y = y[::-1, :].copy(); mask = mask[::-1, :].copy()
            k = np.random.randint(0, 4)
            if k:
                x = np.rot90(x, k, (1, 2)).copy(); y = np.rot90(y, k).copy(); mask = np.rot90(mask, k).copy()

        return (torch.from_numpy(x),
                torch.from_numpy(y)[None],      # (1,h,w)
                torch.from_numpy(mask)[None])   # (1,h,w)


def split_files(root: str, val_frac: float = 0.15, seed: int = 0):
    """캡처 단위 train/val 분할 (픽셀 누수 방지)."""
    files = sorted(glob.glob(os.path.join(root, "IMG_*.npz")))
    rng = np.random.RandomState(seed)
    idx = rng.permutation(len(files))
    n_val = max(1, int(len(files) * val_frac))
    val = [files[i] for i in idx[:n_val]]
    tr = [files[i] for i in idx[n_val:]]
    return tr, val
