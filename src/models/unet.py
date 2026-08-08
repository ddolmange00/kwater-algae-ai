# -*- coding: utf-8 -*-
"""
unet.py — K-water 녹조(algae) 이진 세그멘테이션용 표준 U-Net
====================================================================
입력 : 5밴드 반사율 텐서 (B, 5, H, W)  — Blue·Green·Red·RedEdge·NIR
출력 : 단일 채널 로짓 (B, 1, H, W)      — 시그모이드 전 raw logit

라벨 규약: _label.npy 는 {0=배경, 1=녹조, 255=무시}. 손실 계산 시
255(무시)와 _valid=False 는 마스킹해서 제외한다(손실 함수 쪽 책임).
이 모듈은 순수하게 로짓만 반환한다.

구조 (encoder-decoder + skip connection):
    입력 → [DoubleConv]×깊이 (maxpool 로 다운샘플)
         → bottleneck
         → 업샘플 + skip concat + DoubleConv (디코더)
         → 1×1 conv → n_classes 로짓
"""

from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


class DoubleConv(nn.Module):
    """(Conv 3×3 → BN → ReLU) 를 2번 쌓은 기본 블록.

    U-Net 의 각 해상도 단계에서 특징을 뽑는 핵심 단위다.
    BN(Batch Norm)으로 학습을 안정화하고 ReLU 로 비선형성을 준다.
    """

    def __init__(self, in_ch: int, out_ch: int, mid_ch: int | None = None):
        super().__init__()
        mid_ch = mid_ch or out_ch
        self.block = nn.Sequential(
            nn.Conv2d(in_ch, mid_ch, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(mid_ch),
            nn.ReLU(inplace=True),
            nn.Conv2d(mid_ch, out_ch, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.ReLU(inplace=True),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.block(x)


class Down(nn.Module):
    """다운샘플 단계: MaxPool(2)로 해상도를 절반으로 → DoubleConv."""

    def __init__(self, in_ch: int, out_ch: int):
        super().__init__()
        self.pool_conv = nn.Sequential(
            nn.MaxPool2d(2),
            DoubleConv(in_ch, out_ch),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.pool_conv(x)


def _pad_to_match(x: torch.Tensor, ref: torch.Tensor) -> torch.Tensor:
    """x 의 공간 크기(H,W)를 ref 에 맞춰 오른쪽/아래를 0-패딩한다.

    880×1200 처럼 2의 배수가 아닌 크기에서 maxpool→upsample 하면
    디코더 특징이 skip 특징보다 1픽셀 작아질 수 있다. concat 전에 맞춰준다.
    """
    dh = ref.size(-2) - x.size(-2)
    dw = ref.size(-1) - x.size(-1)
    if dh != 0 or dw != 0:
        # F.pad 인자 순서: (left, right, top, bottom)
        x = F.pad(x, [dw // 2, dw - dw // 2, dh // 2, dh - dh // 2])
    return x


class Up(nn.Module):
    """업샘플 단계: 업샘플 → skip concat → DoubleConv.

    bilinear=True 면 파라미터 없는 양선형 업샘플(가볍고 체커보드 아티팩트 없음),
    False 면 ConvTranspose2d(학습형 업샘플)를 쓴다.
    """

    def __init__(self, in_ch: int, skip_ch: int, out_ch: int, bilinear: bool = True):
        super().__init__()
        if bilinear:
            self.up = nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False)
            up_out_ch = in_ch  # 업샘플만 하므로 채널 수 유지
        else:
            self.up = nn.ConvTranspose2d(in_ch, in_ch // 2, kernel_size=2, stride=2)
            up_out_ch = in_ch // 2
        # concat 후 채널 = 업샘플 출력 + skip 채널
        self.conv = DoubleConv(up_out_ch + skip_ch, out_ch)

    def forward(self, x: torch.Tensor, skip: torch.Tensor) -> torch.Tensor:
        x = self.up(x)
        x = _pad_to_match(x, skip)          # 크기 정렬(홀수 크기 안전 처리)
        x = torch.cat([skip, x], dim=1)     # 채널 방향 결합(skip connection)
        return self.conv(x)


class UNet(nn.Module):
    """표준 U-Net (encoder-decoder + skip connection).

    Args:
        in_channels: 입력 밴드 수 (기본 5 = Blue·Green·Red·RedEdge·NIR).
        n_classes:   출력 채널 수 (기본 1 = 이진 세그멘테이션 로짓).
        base:        첫 단계 특징 폭. 이후 2배씩 커진다 (base, 2b, 4b, 8b, 16b).
        depth:       다운샘플 횟수 (기본 4).
        bilinear:    True=양선형 업샘플, False=ConvTranspose 업샘플.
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

        # 채널 스케줄: [base, 2base, 4base, ..., 2^depth * base]
        chs = [base * (2 ** i) for i in range(depth + 1)]  # 예: [64,128,256,512,1024]

        # ── 인코더 ──
        self.inc = DoubleConv(in_channels, chs[0])
        self.downs = nn.ModuleList(
            [Down(chs[i], chs[i + 1]) for i in range(depth)]
        )

        # ── 디코더 ──
        # 각 Up: 아래 단계(in_ch=chs[i+1]) 를 업샘플 → skip(chs[i]) 와 concat → out=chs[i]
        self.ups = nn.ModuleList(
            [Up(chs[i + 1], chs[i], chs[i], bilinear=bilinear)
             for i in reversed(range(depth))]
        )

        # ── 출력 헤드: 1×1 conv 로 n_classes 로짓 ──
        self.outc = nn.Conv2d(chs[0], n_classes, kernel_size=1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # 인코더: 각 단계 특징을 skips 에 저장
        skips = []
        x = self.inc(x)
        skips.append(x)
        for down in self.downs:
            x = down(x)
            skips.append(x)

        # 디코더: 가장 깊은 특징부터 위로 올라가며 skip 과 결합
        # skips = [s0, s1, ..., s_depth], x 는 s_depth(bottleneck)
        x = skips[-1]
        for i, up in enumerate(self.ups):
            skip = skips[-(i + 2)]          # 대응되는 인코더 특징
            x = up(x, skip)

        return self.outc(x)                 # (B, n_classes, H, W) 로짓


def _smoke_test():
    """랜덤 입력으로 모델을 만들고 통과시켜 출력 shape / 파라미터 수 확인."""
    torch.manual_seed(0)
    print("=== UNet smoke test ===")
    for bilinear in (True, False):
        model = UNet(in_channels=5, n_classes=1, base=64, bilinear=bilinear).eval()
        x = torch.randn(2, 5, 256, 256)     # (B, 5, H, W)
        with torch.no_grad():
            y = model(x)
        n_params = sum(p.numel() for p in model.parameters())
        print(f"[bilinear={bilinear!s:5}] in {tuple(x.shape)} -> out {tuple(y.shape)} "
              f"| params {n_params:,} ({n_params/1e6:.2f}M)")

    # 홀수/비2배수 크기 안전성 확인 (880×1200 타일 대비)
    model = UNet(in_channels=5, n_classes=1)
    x = torch.randn(1, 5, 220, 300)         # 2의 배수가 아닌 크기
    with torch.no_grad():
        y = model(x)
    assert y.shape[-2:] == x.shape[-2:], "출력 해상도가 입력과 달라짐!"
    print(f"[odd-size ] in {tuple(x.shape)} -> out {tuple(y.shape)}  (해상도 보존 OK)")


if __name__ == "__main__":
    _smoke_test()
