# -*- coding: utf-8 -*-
"""정답 .npy 로더 (docs/DESIGN.md §2·§3).  ※ 수식 코드 없음 — 저장된 정답만 읽는다.

캡처 하나당:

    IMG_XXXX_x.npy       float16/32 (5, H, W)  반사율 [Blue, Green, Red, RedEdge, NIR]
    IMG_XXXX_valid.npy   bool       (H, W)     False = 신뢰 불가 (정합 가장자리 등)
    IMG_XXXX_label.npy   uint8      (H, W)     0=물 · 1=녹조 · 2=육지 · 255=학습제외
                                              (2 는 2026-08-27 신설 — 옛 라벨엔 없다)

학습 타깃:
    y    = (label == 1)               녹조 이진 (2-클래스 학습)
    cls  = label (255=제외)           0 물 · 1 녹조 · 2 육지 · 3 그림자 (다클래스 학습 · codes.py)
    mask = valid & (label != 255)     여기서만 손실·평가 (§5)
"""
import glob
import os
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from torch.utils.data import Dataset

IGNORE = 255


# ────────────────────────────── 파일 ──────────────────────────────
def find_captures(root: str) -> List[str]:
    return sorted(glob.glob(os.path.join(root, "**", "IMG_*_x.npy"), recursive=True))


def sibling(x_path: str, kind: str) -> str:
    return x_path[: -len("_x.npy")] + f"_{kind}.npy"


def date_of(x_path: str) -> str:
    return os.path.basename(os.path.dirname(x_path))


def split_by_date(files: Sequence[str], val_dates: Sequence[str], test_dates: Sequence[str]):
    """날짜 단위 분할 (docs/DESIGN.md §8). 무작위 분할 금지."""
    val_dates, test_dates = set(val_dates), set(test_dates)
    tr, va, te = [], [], []
    for f in files:
        d = date_of(f)
        (te if d in test_dates else va if d in val_dates else tr).append(f)
    return tr, va, te


# ────────────────────────── 채널 표준화 ──────────────────────────
def compute_stats(files: Sequence[str], max_files: Optional[int] = None
                  ) -> Tuple[np.ndarray, np.ndarray]:
    """채널별 mean/std. **학습 날짜에서만·valid 픽셀만** (docs/DESIGN.md §8).
    체크포인트에 저장해 추론 때 그대로 재사용한다."""
    use = files if max_files is None else files[:max_files]
    if not use:
        raise ValueError("stats를 계산할 파일이 없다")
    n = np.zeros(5, np.float64); s = np.zeros(5, np.float64); ss = np.zeros(5, np.float64)
    for f in use:
        x = np.load(f, mmap_mode="r")
        v = np.asarray(np.load(sibling(f, "valid"), mmap_mode="r"), bool)
        v = v & np.isfinite(np.asarray(x, np.float32)).all(0)   # NaN 화소는 통계에서도 뺀다
        for c in range(5):
            xc = np.asarray(x[c], np.float64)[v]
            n[c] += xc.size; s[c] += xc.sum(); ss[c] += (xc ** 2).sum()
    mean = s / np.maximum(n, 1)
    std = np.sqrt(np.maximum(ss / np.maximum(n, 1) - mean ** 2, 1e-12))
    return mean.astype(np.float32), std.astype(np.float32)


# ────────────────────────────── Dataset ──────────────────────────────
class GreenAlgaeSet(Dataset):
    """정답 .npy → (x, y, mask).

    패치 샘플링 (docs/DESIGN.md §11):
        50% 녹조 중심 · 30% 하드 네거티브 중심 · 20% 완전 랜덤
    하드 네거티브 풀은 학습 루프가 매 에폭 **학습셋** 예측에서 채워 넣는다.
    """

    def __init__(self, files: Sequence[str], stats: Tuple[np.ndarray, np.ndarray],
                 patch: Optional[int] = 512, train: bool = True,
                 patches_per_image: int = 8, p_pos: float = 0.5, p_hard: float = 0.3,
                 seed: int = 0):
        self.files = list(files)
        self.mean = np.asarray(stats[0], np.float32).reshape(5, 1, 1)
        self.std = np.maximum(np.asarray(stats[1], np.float32), 1e-6).reshape(5, 1, 1)
        self.patch = patch
        self.train = train
        self.ppi = max(1, patches_per_image) if train else 1
        self.p_pos, self.p_hard = p_pos, p_hard
        self.rng = np.random.RandomState(seed)
        self._pos: Dict[int, np.ndarray] = {}
        self._hard: Dict[int, np.ndarray] = {}

    def __len__(self) -> int:
        return len(self.files) * self.ppi

    def set_hard_negatives(self, pools: Dict[int, np.ndarray]) -> None:
        self._hard = {k: np.asarray(v, np.int32) for k, v in pools.items() if len(v)}

    def _load(self, i: int):
        f = self.files[i]
        lp = sibling(f, "label")
        if not os.path.exists(lp):
            raise FileNotFoundError(
                f"라벨이 없다: {lp}\n  라벨링 후 label.npy(uint8 {{0,1,255}})가 있어야 학습한다.")
        x = np.load(f, mmap_mode="r")
        label = np.load(lp, mmap_mode="r")
        valid = np.load(sibling(f, "valid"), mmap_mode="r")
        return x, label, valid

    def _positives(self, i: int) -> np.ndarray:
        """녹조(label==1) 좌표 서브샘플 (최대 4096). 없으면 (0,2)."""
        if i in self._pos:
            return self._pos[i]
        _, label, _ = self._load(i)
        ys, xs = np.nonzero(np.asarray(label) == 1)
        if len(ys) > 4096:
            k = self.rng.choice(len(ys), 4096, replace=False)
            ys, xs = ys[k], xs[k]
        self._pos[i] = np.stack([ys, xs], 1).astype(np.int32)
        return self._pos[i]

    def _pick_center(self, i: int, H: int, W: int):
        r = self.rng.rand()
        if r < self.p_pos:
            pos = self._positives(i)
            if len(pos):
                return tuple(pos[self.rng.randint(len(pos))])
        elif r < self.p_pos + self.p_hard:
            hard = self._hard.get(i)
            if hard is not None and len(hard):
                return tuple(hard[self.rng.randint(len(hard))])
        return self.rng.randint(H), self.rng.randint(W)

    def __getitem__(self, k: int):
        i = k // self.ppi
        x_m, label_m, valid_m = self._load(i)
        _, H, W = x_m.shape
        p = self.patch

        if self.train and p and H >= p and W >= p:
            cy, cx = self._pick_center(i, H, W)
            top = int(np.clip(cy - p // 2, 0, max(0, H - p)))
            left = int(np.clip(cx - p // 2, 0, max(0, W - p)))
            sl = (slice(top, top + p), slice(left, left + p))
        else:
            sl = (slice(None), slice(None))

        x = np.asarray(x_m[(slice(None),) + sl], np.float32)
        label = np.asarray(label_m[sl], np.uint8)
        valid = np.asarray(valid_m[sl], bool)

        y = (label == 1).astype(np.float32)              # 녹조 이진 (이진 학습용)
        mask = valid & (label != IGNORE)                 # 손실·평가 영역 (§5)
        # 3-클래스(0 물 · 1 녹조 · 2 육지)용 정답. 2-클래스 라벨에는 2 가 없으므로
        # 그대로 넣어도 옛 라벨은 「물·녹조」 둘로만 나온다 (greenalgae/learn/codes.py).
        cls = np.where(mask, label, IGNORE).astype(np.uint8)

        # 입력에 섞인 NaN 을 **여기서** 지운다. 전처리 산출물에 정합 가장자리 등으로
        # 비유한값이 캡처당 100여 화소 남아 있는데(20230904 실측 113px/캡처), 합성곱은
        # 이웃을 섞으므로 한 화소만 NaN 이어도 특징맵 전체가 NaN 이 되고, 손실이 첫
        # 에폭부터 nan 으로 죽는다 (val IoU 0.0000 · P nan). valid 로 손실에서 빼는
        # 것만으로는 못 막는다 — 전파는 forward 에서 이미 일어난다.
        bad = ~np.isfinite(x).all(0)
        if bad.any():
            x = np.where(np.isfinite(x), x, 0.0).astype(np.float32)
            mask &= ~bad                                 # 그 자리는 채점에서도 뺀다

        x = (x - self.mean) / self.std                   # 학습 날짜 통계로 표준화

        planes = [y, mask.astype(np.uint8), cls]
        if self.train:
            # ★ 뒤집기·90° 회전만. 밝기·대비·색 지터 금지 — 분광 정보가 곧 신호다 (§11).
            if self.rng.rand() < 0.5:
                x = x[:, :, ::-1]; planes = [a[:, ::-1] for a in planes]
            if self.rng.rand() < 0.5:
                x = x[:, ::-1, :]; planes = [a[::-1, :] for a in planes]
            r = self.rng.randint(4)
            if r:
                x = np.rot90(x, r, (1, 2)); planes = [np.rot90(a, r) for a in planes]
        y, mask, cls = planes

        def T(a, dtype):
            return torch.from_numpy(np.ascontiguousarray(a)).to(dtype)[None]

        return {
            "x": torch.from_numpy(np.ascontiguousarray(x)).float(),
            "y": T(y, torch.float32),
            "mask": T(mask.astype(bool), torch.bool),
            "cls": T(cls, torch.long)[0],   # (1,H,W) long — CE 용 (255 = 무시)
            "idx": i,
        }
