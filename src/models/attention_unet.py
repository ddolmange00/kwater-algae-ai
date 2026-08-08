# -*- coding: utf-8 -*-
"""
attention_unet.py — K-water 녹조 이진 세그멘테이션용 Attention U-Net
====================================================================
표준 U-Net 백본에 **Attention Gate**(Oktay et al., 2018)를 각 skip
connection 에 붙인 구조. 디코더의 gating 신호로 인코더 skip 특징을
공간적으로 가중(중요한 영역만 통과)한 뒤 concat 한다.

입력 : (B, 5, H, W)  5밴드 반사율
출력 : (B, 1, H, W)  단일 채널 로짓 (UNet 과 동일 규약)

Attention Gate 핵심(가산형/additive attention):
    q     = ReLU( W_g(g) + W_x(x) )          # g=gating(디코더), x=skip(인코더)
    alpha = sigmoid( psi(q) )   ∈ [0,1]       # 픽셀별 중요도(1채널)
    x_hat = x * alpha                         # skip 특징을 게이팅
경계·미세 녹조처럼 '어디를 봐야 하는지'를 학습으로 강조해 준다.
"""

from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

# 공용 블록은 unet.py 에서 재사용 (패키지 import / 스크립트 실행 모두 지원)
try:
    from .unet import DoubleConv, Down, _pad_to_match
except ImportError:  # `python models/attention_unet.py` 로 직접 실행할 때
    from unet import DoubleConv, Down, _pad_to_match


class AttentionGate(nn.Module):
    """가산형 Attention Gate (Oktay et al. 2018).

    Args:
        f_g:   gating 신호(디코더 특징) 채널 수.
        f_x:   skip(인코더 특징) 채널 수.
        f_int: 중간 임베딩 채널 수(보통 f_x//2).
    입출력:
        forward(g, x) -> x 와 같은 shape 의 게이팅된 특징 (x * alpha).
    """

    def __init__(self, f_g: int, f_x: int, f_int: int | None = None):
        super().__init__()
        f_int = f_int or max(f_x // 2, 1)

        # gating 신호와 skip 을 각각 f_int 로 1×1 투영
        self.w_g = nn.Sequential(
            nn.Conv2d(f_g, f_int, kernel_size=1, bias=True),
            nn.BatchNorm2d(f_int),
        )
        self.w_x = nn.Sequential(
            nn.Conv2d(f_x, f_int, kernel_size=1, bias=True),
            nn.BatchNorm2d(f_int),
        )
        # 합쳐서 1채널 중요도 맵 산출
        self.psi = nn.Sequential(
            nn.Conv2d(f_int, 1, kernel_size=1, bias=True),
            nn.BatchNorm2d(1),
            nn.Sigmoid(),
        )
        self.relu = nn.ReLU(inplace=True)

    def forward(self, g: torch.Tensor, x: torch.Tensor) -> torch.Tensor:
        # g 와 x 의 공간 크기가 다르면 g 를 x 에 맞춘다(홀수 크기 안전).
        if g.shape[-2:] != x.shape[-2:]:
            g = F.interpolate(g, size=x.shape[-2:], mode="bilinear", align_corners=False)
        q = self.relu(self.w_g(g) + self.w_x(x))
        alpha = self.psi(q)              # (B, 1, H, W)  ∈ [0,1]
        return x * alpha                 # skip 특징을 픽셀별로 가중


class UpAttention(nn.Module):
    """업샘플 → (Attention Gate 로 skip 게이팅) → concat → DoubleConv."""

    def __init__(self, in_ch: int, skip_ch: int, out_ch: int, bilinear: bool = True):
        super().__init__()
        if bilinear:
            self.up = nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False)
            up_out_ch = in_ch
        else:
            self.up = nn.ConvTranspose2d(in_ch, in_ch // 2, kernel_size=2, stride=2)
            up_out_ch = in_ch // 2

        # gating 신호 = 업샘플된 디코더 특징(up_out_ch), skip = 인코더 특징(skip_ch)
        self.att = AttentionGate(f_g=up_out_ch, f_x=skip_ch, f_int=max(skip_ch // 2, 1))
        self.conv = DoubleConv(up_out_ch + skip_ch, out_ch)

    def forward(self, x: torch.Tensor, skip: torch.Tensor) -> torch.Tensor:
        x = self.up(x)
        x = _pad_to_match(x, skip)           # 크기 정렬
        skip = self.att(g=x, x=skip)         # skip 을 attention 으로 게이팅
        x = torch.cat([skip, x], dim=1)      # 결합
        return self.conv(x)


class AttentionUNet(nn.Module):
    """Attention U-Net. 인터페이스는 UNet 과 동일.

    Args:
        in_channels: 입력 밴드 수 (기본 5).
        n_classes:   출력 채널 수 (기본 1).
        base:        첫 단계 특징 폭 (기본 64).
        depth:       다운샘플 횟수 (기본 4).
        bilinear:    True=양선형 업샘플, False=ConvTranspose.
    """

    def __init__(
        self,
        in_channels: int = 5,
        n_classes: int = 1,
        base: int = 64,
        depth: int = 4,
        bilinear: bool = True,
    ):
        super().__init__()
        self.in_channels = in_channels
        self.n_classes = n_classes
        self.depth = depth

        chs = [base * (2 ** i) for i in range(depth + 1)]

        # 인코더 (UNet 과 동일)
        self.inc = DoubleConv(in_channels, chs[0])
        self.downs = nn.ModuleList([Down(chs[i], chs[i + 1]) for i in range(depth)])

        # 디코더 (attention gate 포함)
        self.ups = nn.ModuleList(
            [UpAttention(chs[i + 1], chs[i], chs[i], bilinear=bilinear)
             for i in reversed(range(depth))]
        )

        self.outc = nn.Conv2d(chs[0], n_classes, kernel_size=1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        skips = []
        x = self.inc(x)
        skips.append(x)
        for down in self.downs:
            x = down(x)
            skips.append(x)

        x = skips[-1]
        for i, up in enumerate(self.ups):
            skip = skips[-(i + 2)]
            x = up(x, skip)

        return self.outc(x)


def _smoke_test():
    """랜덤 입력으로 모델 생성·통과, 출력 shape / 파라미터 수 확인."""
    torch.manual_seed(0)
    print("=== AttentionUNet smoke test ===")
    for bilinear in (True, False):
        model = AttentionUNet(in_channels=5, n_classes=1, base=64, bilinear=bilinear).eval()
        x = torch.randn(2, 5, 256, 256)
        with torch.no_grad():
            y = model(x)
        n_params = sum(p.numel() for p in model.parameters())
        print(f"[bilinear={bilinear!s:5}] in {tuple(x.shape)} -> out {tuple(y.shape)} "
              f"| params {n_params:,} ({n_params/1e6:.2f}M)")

    # 비2배수 크기 안전성
    model = AttentionUNet(in_channels=5, n_classes=1)
    x = torch.randn(1, 5, 220, 300)
    with torch.no_grad():
        y = model(x)
    assert y.shape[-2:] == x.shape[-2:], "출력 해상도가 입력과 달라짐!"
    print(f"[odd-size ] in {tuple(x.shape)} -> out {tuple(y.shape)}  (해상도 보존 OK)")


if __name__ == "__main__":
    _smoke_test()
