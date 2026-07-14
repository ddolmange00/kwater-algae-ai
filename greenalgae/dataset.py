# -*- coding: utf-8 -*-
"""정답 .npy 로더.  ※ 수식 코드 없음 — 저장된 정답만 읽는다.

캡처 하나당 파일 5개 (docs/DESIGN.md §4):

    IMG_XXXX_x.npy       float32 (5, H, W)  반사율 [Blue, Green, Red, RedEdge, NIR]
    IMG_XXXX_draft.npy   float32 (H, W)     수식 초안 (정제 전). 물 아님 = NaN
    IMG_XXXX_label.npy   float32 (H, W)     정제된 정답 (NDCI 공간). 물 아님 = NaN
    IMG_XXXX_edit.npy    uint8   (H, W)     0=손안댐 1=지움 2=살림/올림 3=ignore
    IMG_XXXX_valid.npy   bool    (H, W)     False = 신뢰 불가 (정합 가장자리 등)

절제 실험 (docs/DESIGN.md §9) — 라벨을 다시 만들지 않고 정답만 갈아끼운다:

    A  수식 초안        target = draft
    B  제거만          target = draft,  단 edit==1 은 NaN
    C  제거 + 복원      target = label                        ← 본 모델
"""
import glob
import os
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from torch.utils.data import Dataset

# edit 코드
EDIT_NONE, EDIT_ERASED, EDIT_RESTORED, EDIT_IGNORE = 0, 1, 2, 3

VARIANTS = ("A", "B", "C")


# ────────────────────────────── 파일 ──────────────────────────────
def find_captures(root: str) -> List[str]:
    """<root>/**/IMG_XXXX_x.npy 를 찾아 정렬해 돌려준다."""
    return sorted(glob.glob(os.path.join(root, "**", "IMG_*_x.npy"), recursive=True))


def sibling(x_path: str, kind: str) -> str:
    """IMG_0091_x.npy → IMG_0091_<kind>.npy"""
    return x_path[: -len("_x.npy")] + f"_{kind}.npy"


def date_of(x_path: str) -> str:
    """캡처가 속한 촬영일 (부모 디렉터리 이름). 날짜 단위 분할에 쓴다."""
    return os.path.basename(os.path.dirname(x_path))


def split_by_date(files: Sequence[str], val_dates: Sequence[str], test_dates: Sequence[str]):
    """날짜 단위 10/1/1 분할 (docs/DESIGN.md §7).  무작위 분할 금지."""
    val_dates, test_dates = set(val_dates), set(test_dates)
    tr, va, te = [], [], []
    for f in files:
        d = date_of(f)
        (te if d in test_dates else va if d in val_dates else tr).append(f)
    return tr, va, te


# ────────────────────────── 정답 조립 ──────────────────────────
def build_target(draft: np.ndarray, label: np.ndarray, edit: np.ndarray,
                 variant: str = "C") -> np.ndarray:
    """절제 실험 변형에 따라 정답 지수맵을 만든다. 물 아님 = NaN."""
    if variant == "C":
        return label
    if variant == "A":
        return draft
    if variant == "B":
        return np.where(edit == EDIT_ERASED, np.float32("nan"), draft)
    raise ValueError(f"unknown variant '{variant}'. 선택: {VARIANTS}")


# ────────────────────────── 채널 표준화 ──────────────────────────
def compute_stats(files: Sequence[str], max_files: Optional[int] = None
                  ) -> Tuple[np.ndarray, np.ndarray]:
    """채널별 mean/std. **학습 날짜에서만** 계산한다 (docs/DESIGN.md §7).

    valid 픽셀만 쓴다. 체크포인트에 저장해 추론 때 그대로 재사용한다.
    """
    use = files if max_files is None else files[:max_files]
    if not use:
        raise ValueError("stats를 계산할 파일이 없다")
    n = np.zeros(5, np.float64)
    s = np.zeros(5, np.float64)
    ss = np.zeros(5, np.float64)
    for f in use:
        x = np.load(f, mmap_mode="r")                       # (5,H,W)
        v = np.load(sibling(f, "valid"), mmap_mode="r")     # (H,W)
        m = np.asarray(v, bool)
        for c in range(5):
            xc = np.asarray(x[c], np.float64)[m]
            n[c] += xc.size
            s[c] += xc.sum()
            ss[c] += (xc ** 2).sum()
    mean = s / np.maximum(n, 1)
    var = ss / np.maximum(n, 1) - mean ** 2
    std = np.sqrt(np.maximum(var, 1e-12))
    return mean.astype(np.float32), std.astype(np.float32)


# ────────────────────────────── Dataset ──────────────────────────────
class GreenAlgaeSet(Dataset):
    """정답 .npy → (x, y_water, y_index, valid, edit).

    학습 시 패치 샘플링 (docs/DESIGN.md §7):
        50% 수면 중심 · 30% 하드 네거티브 중심 · 20% 완전 랜덤
    하드 네거티브 풀은 학습 루프가 매 에폭 **학습셋** 예측에서 채워 넣는다
    (검증셋에서 채굴하면 누수).
    """

    def __init__(self, files: Sequence[str], stats: Tuple[np.ndarray, np.ndarray],
                 patch: Optional[int] = 512, train: bool = True, variant: str = "C",
                 patches_per_image: int = 8, p_water: float = 0.5, p_hard: float = 0.3,
                 seed: int = 0):
        if variant not in VARIANTS:
            raise ValueError(f"unknown variant '{variant}'. 선택: {VARIANTS}")
        self.files = list(files)
        self.mean = np.asarray(stats[0], np.float32).reshape(5, 1, 1)
        self.std = np.maximum(np.asarray(stats[1], np.float32), 1e-6).reshape(5, 1, 1)
        self.patch = patch
        self.train = train
        self.variant = variant
        self.ppi = max(1, patches_per_image) if train else 1
        self.p_water, self.p_hard = p_water, p_hard
        self.rng = np.random.RandomState(seed)
        self._pos: Dict[int, np.ndarray] = {}        # 수면 좌표 캐시 (파일별 서브샘플)
        self._hard: Dict[int, np.ndarray] = {}       # 하드 네거티브 좌표 (외부 주입)

    def __len__(self) -> int:
        return len(self.files) * self.ppi

    # ── 하드 네거티브 (학습 루프가 매 에폭 갱신) ──
    def set_hard_negatives(self, pools: Dict[int, np.ndarray]) -> None:
        """{파일 인덱스: (N,2) [row, col] 좌표}. 비우려면 {} 를 넘긴다."""
        self._hard = {k: np.asarray(v, np.int32) for k, v in pools.items() if len(v)}

    # ── 내부 ──
    def _load(self, i: int):
        f = self.files[i]
        x = np.load(f, mmap_mode="r")
        draft = np.load(sibling(f, "draft"), mmap_mode="r")
        label = np.load(sibling(f, "label"), mmap_mode="r")
        edit = np.load(sibling(f, "edit"), mmap_mode="r")
        valid = np.load(sibling(f, "valid"), mmap_mode="r")
        return x, draft, label, edit, valid

    def _positives(self, i: int) -> np.ndarray:
        """파일 i 의 수면 좌표 서브샘플 (최대 4096개). 없으면 (0,2)."""
        if i in self._pos:
            return self._pos[i]
        _, draft, label, edit, _ = self._load(i)
        tgt = build_target(np.asarray(draft), np.asarray(label), np.asarray(edit), self.variant)
        ys, xs = np.nonzero(np.isfinite(tgt))
        if len(ys) > 4096:
            k = self.rng.choice(len(ys), 4096, replace=False)
            ys, xs = ys[k], xs[k]
        self._pos[i] = np.stack([ys, xs], 1).astype(np.int32)
        return self._pos[i]

    def _crop_box(self, cy: int, cx: int, H: int, W: int, p: int):
        top = int(np.clip(cy - p // 2, 0, max(0, H - p)))
        left = int(np.clip(cx - p // 2, 0, max(0, W - p)))
        return top, left

    def _pick_center(self, i: int, H: int, W: int):
        r = self.rng.rand()
        if r < self.p_water:
            pos = self._positives(i)
            if len(pos):
                return tuple(pos[self.rng.randint(len(pos))])
        elif r < self.p_water + self.p_hard:
            hard = self._hard.get(i)
            if hard is not None and len(hard):
                return tuple(hard[self.rng.randint(len(hard))])
        return self.rng.randint(H), self.rng.randint(W)

    # ── 본체 ──
    def __getitem__(self, k: int):
        i = k // self.ppi
        x_m, draft_m, label_m, edit_m, valid_m = self._load(i)
        _, H, W = x_m.shape
        p = self.patch

        if self.train and p and H >= p and W >= p:
            cy, cx = self._pick_center(i, H, W)
            top, left = self._crop_box(int(cy), int(cx), H, W, p)
            sl = (slice(top, top + p), slice(left, left + p))
        else:
            sl = (slice(None), slice(None))

        x = np.asarray(x_m[(slice(None),) + sl], np.float32)
        draft = np.asarray(draft_m[sl], np.float32)
        label = np.asarray(label_m[sl], np.float32)
        edit = np.asarray(edit_m[sl], np.uint8)
        valid = np.asarray(valid_m[sl], bool)

        # 정답 조립 — 수식이 아니라 저장된 파일에서 나온다
        tgt = build_target(draft, label, edit, self.variant)
        y_water = np.isfinite(tgt)
        y_index = np.nan_to_num(tgt, nan=0.0)

        # 수식 초안의 물마스크. 평가에서 구역을 가르는 데 쓴다 (metrics.py):
        #   지운 곳   = draft_water & ~y_water   (수식은 물이라 했는데 사람이 지움 — 나무·정반사)
        #   살린 곳   = ~draft_water & y_water   (수식이 지웠는데 사람이 살림 — ★ 스컴)
        # 수식 자체를 베이스라인으로 채점할 때도 이 마스크가 그대로 예측값이 된다.
        draft_water = np.isfinite(draft)

        # ignore 는 손실·평가에서 제외. 세 변형 모두 동일하게 적용해 비교 가능하게 둔다.
        valid = valid & (edit != EDIT_IGNORE)

        # 표준화 (학습 날짜 통계)
        x = (x - self.mean) / self.std

        planes = [y_water, y_index, valid, edit, draft_water]

        if self.train:
            # 뒤집기 · 90° 회전만. ※ 밝기·대비·색 지터는 절대 넣지 않는다 — 분광 정보가 망가진다.
            if self.rng.rand() < 0.5:
                x = x[:, :, ::-1]
                planes = [a[:, ::-1] for a in planes]
            if self.rng.rand() < 0.5:
                x = x[:, ::-1, :]
                planes = [a[::-1, :] for a in planes]
            r = self.rng.randint(4)
            if r:
                x = np.rot90(x, r, (1, 2))
                planes = [np.rot90(a, r) for a in planes]

        y_water, y_index, valid, edit, draft_water = planes

        def T(a, dtype):
            return torch.from_numpy(np.ascontiguousarray(a)).to(dtype)[None]

        return {
            "x": torch.from_numpy(np.ascontiguousarray(x)).float(),
            "y_water": T(y_water, torch.float32),
            "y_index": T(y_index, torch.float32),
            "valid": T(valid, torch.bool),
            "edit": T(edit, torch.uint8),
            "draft_water": T(draft_water, torch.bool),
            "idx": i,
        }
