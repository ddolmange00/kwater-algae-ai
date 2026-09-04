# -*- coding: utf-8 -*-
"""타일 추론 — 프레임 하나를 모델에 넣고 확률을 얻는다. **이 코드는 한 벌이다.**

예전에는 `greenalgae/learn/infer.py` 에 있었고 `greenalgae/detect/infer.py` 가 런타임에 `sys.path` 를 얹어
`import infer` 로 가져다 썼다. 그 편법의 이유는 옳았다 — *"베끼면 τ 나 창 함수를 한쪽만
고치는 날이 온다"*. v7 은 그 코드를 아예 여기로 옮겨, 서비스 판정(`detect/infer.py`)과
학습 쪽 CLI(`learn/infer.py`)가 **둘 다 여기를 임포트**한다.

    타일 512 · 겹침 128 · hann 창

모델이 512 패치로 학습됐으므로 한 장을 통째로 넣으면 배치 정규화가 학습 때와 다른
통계를 본다. 겹침에 hann 창을 씌워 이어 붙이므로 타일 경계가 값에 남지 않는다.
"""
from __future__ import annotations

import numpy as np
import torch

TILE, OVERLAP = 512, 128

VMIN, VMAX = 0.0, 0.30      # NDCI 표시 범위


def ndci_from_refl(x_raw: np.ndarray) -> np.ndarray:
    """원본 반사율 (5,H,W) [B,G,R,RE,NIR] → NDCI (H,W). NDWI 안 씀."""
    R, RE = x_raw[2], x_raw[3]
    den = RE + R
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (RE[m] - R[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


ALGAE_CH = 1          # 다클래스 출력에서 「녹조」 채널 (greenalgae/learn/codes.py · LABEL_ALGAE)
LAND_CH = 2           # 「육지」 채널. 물·녹조·그림자는 다 수면이라, 수면 = 1 − p(육지)


@torch.no_grad()
def _forward_wet(model, x):
    """다클래스 출력 → **수면 확률 (B,1,H,W)** = 1 − p(육지).

    4클래스 모델이 물·녹조·그림자를 스스로 가르므로, 정사영상 단계에서 NDWI 물마스크를
    다시 씌울 이유가 없다. 이진 모델은 육지를 배운 적이 없어 판단을 못 하므로 NaN 을 내고,
    부르는 쪽이 옛 방식(규칙식 water)으로 물러선다.
    """
    out = model(x).float()
    if out.shape[1] <= 1:
        return torch.full_like(out, float("nan"))
    p = torch.softmax(out, 1)
    return 1.0 - p[:, LAND_CH:LAND_CH + 1]


@torch.no_grad()
def _forward(model, x):
    """출력 채널이 몇 개든 **녹조 확률 (B,1,H,W)** 하나로 돌려준다.

    이진 모델은 채널 1개(녹조 로짓)라 sigmoid 면 되지만, 4-클래스 모델은
    채널 0 이 「물」이다. 그대로 sigmoid 를 씌우면 물 확률을 녹조라고 부르게 된다.
    부르는 쪽(`predict` · `_forward_tta`)이 `p[0, 0]` 만 쓰므로 여기서 골라 준다.
    """
    out = model(x).float()
    if out.shape[1] > 1:
        return torch.softmax(out, 1)[:, ALGAE_CH:ALGAE_CH + 1]
    return torch.sigmoid(out)


@torch.no_grad()
def _forward_tta_wet(model, x, tta: bool):
    """수면 확률용 TTA — _forward_tta 와 같은 방식, 부르는 함수만 다르다."""
    if not tta:
        return _forward_wet(model, x)
    ps = []
    for fh in (False, True):
        for fv in (False, True):
            xt = x
            if fh:
                xt = torch.flip(xt, dims=[3])
            if fv:
                xt = torch.flip(xt, dims=[2])
            p = _forward_wet(model, xt)
            if fh:
                p = torch.flip(p, dims=[3])
            if fv:
                p = torch.flip(p, dims=[2])
            ps.append(p)
    return torch.stack(ps).mean(0)


@torch.no_grad()
def _forward_tta(model, x, tta: bool):
    """좌우/상하 뒤집기 4종 평균. 회전은 안 넣는다 (분광 불변이라 뒤집기만으로 충분)."""
    if not tta:
        return _forward(model, x)
    ps = []
    for fh in (False, True):
        for fv in (False, True):
            xt = x
            if fh:
                xt = torch.flip(xt, dims=[3])
            if fv:
                xt = torch.flip(xt, dims=[2])
            p = _forward(model, xt)
            if fh:
                p = torch.flip(p, dims=[3])
            if fv:
                p = torch.flip(p, dims=[2])
            ps.append(p)
    return torch.stack(ps).mean(0)


def _window(t: int, device) -> torch.Tensor:
    w = torch.hann_window(t, periodic=False, device=device).clamp_min(1e-3)
    return w[:, None] * w[None, :]


def _starts(n: int, tile: int, step: int):
    s = list(range(0, n - tile + 1, step))
    if not s or s[-1] != n - tile:
        s.append(n - tile)
    return s


@torch.no_grad()
def predict(model, x, tta: bool, tile: int, overlap: int, what: str = "algae") -> np.ndarray:
    """x: (1,5,H,W) 표준화 완료. 반환: prob (H,W) numpy.

    what="algae" 녹조 확률 · what="wet" 수면 확률(1 − 육지). 이진 모델의 "wet" 은 NaN.
    """
    fwd = _forward_tta if what == "algae" else _forward_tta_wet
    _, _, H, W = x.shape
    if not tile:
        return fwd(model, x, tta)[0, 0].cpu().numpy()

    dev = x.device
    ph, pw = max(0, tile - H), max(0, tile - W)
    if ph or pw:
        x = torch.nn.functional.pad(x, (0, pw, 0, ph), mode="reflect")
    Hp, Wp = H + ph, W + pw
    step = max(1, tile - overlap)
    acc_p = torch.zeros(Hp, Wp, device=dev)
    acc_w = torch.zeros(Hp, Wp, device=dev)
    win = _window(tile, dev)
    for y in _starts(Hp, tile, step):
        for xx in _starts(Wp, tile, step):
            p = fwd(model, x[:, :, y:y + tile, xx:xx + tile], tta)
            acc_p[y:y + tile, xx:xx + tile] += p[0, 0] * win
            acc_w[y:y + tile, xx:xx + tile] += win
    return (acc_p / acc_w.clamp_min(1e-6))[:H, :W].cpu().numpy()


