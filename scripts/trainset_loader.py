# -*- coding: utf-8 -*-
"""algae_trainset(자체완결형 폴더) 학습 로더 — 원본 프레임 의존 없음.

입력 = images/<key>.npz(키 x, 정규화된 5밴드 float16), 라벨 = masks/<key>.png(녹조255).
train/val 은 폴더로 이미 장면분할됨(누수 차단). 패치 랜덤크롭·flip·rot 증강은 AlgaeFrameDataset과 동일.
"""
import os, glob
import numpy as np
from PIL import Image
import torch
from torch.utils.data import Dataset


class TrainsetDataset(Dataset):
    def __init__(self, root, split, patch=256, train=True, pos_ratio=0.34):
        self.img_dir = os.path.join(root, split, "images")
        self.msk_dir = os.path.join(root, split, "masks")
        self.keys = [os.path.basename(p)[:-4]
                     for p in sorted(glob.glob(os.path.join(self.img_dir, "*.npz")))]
        if not self.keys:
            raise RuntimeError(f"학습셋 없음: {self.img_dir}. 먼저 build_trainset.py 실행.")
        self.patch = patch
        self.train = train
        self.pos_ratio = pos_ratio    # 녹조 포함 패치를 이 확률로 중심 샘플링(희소 라벨 붕괴 방지)

    def __len__(self):
        return len(self.keys)

    def __getitem__(self, i):
        k = self.keys[i]
        x = np.load(os.path.join(self.img_dir, k + ".npz"))["x"].astype(np.float32)   # (5,H,W)
        y = (np.asarray(Image.open(os.path.join(self.msk_dir, k + ".png"))) > 127).astype(np.float32)

        _, H, W = x.shape
        p = self.patch
        if self.train and p and H > p and W > p:
            ys, xs = np.where(y > 0)
            if len(ys) and np.random.rand() < self.pos_ratio:      # 녹조 픽셀 중심 크롭(붕괴 방지)
                j = np.random.randint(len(ys))
                top = int(np.clip(ys[j] - p // 2, 0, H - p))
                left = int(np.clip(xs[j] - p // 2, 0, W - p))
            else:
                top = np.random.randint(0, H - p); left = np.random.randint(0, W - p)
            x = x[:, top:top + p, left:left + p]; y = y[top:top + p, left:left + p]
            if np.random.rand() < 0.5:
                x = x[:, :, ::-1].copy(); y = y[:, ::-1].copy()
            if np.random.rand() < 0.5:
                x = x[:, ::-1, :].copy(); y = y[::-1, :].copy()
            k4 = np.random.randint(0, 4)
            if k4:
                x = np.rot90(x, k4, (1, 2)).copy(); y = np.rot90(y, k4).copy()

        return torch.from_numpy(x), torch.from_numpy(y)[None]
