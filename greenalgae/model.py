# -*- coding: utf-8 -*-
"""녹조 지수 회귀용 U-Net (2-헤드: 물마스크 + 지수).

입력: 5밴드 (B, G, R, RedEdge, NIR)  →  출력: (water_logit, index)

개선점:
- GroupNorm (작은 배치에서도 안정, BatchNorm 대체)
- 지수 헤드가 원본 입력(5밴드)을 직접 참조 → 픽셀단위 지수 재현력↑
  (녹조지수는 그 픽셀 자기 밴드값의 함수라, 다운샘플로 뭉개진 특징만으론 손해)
"""
import torch
import torch.nn as nn


def _gn(ch: int, groups: int = 8) -> nn.GroupNorm:
    g = min(groups, ch)
    while ch % g != 0:
        g -= 1
    return nn.GroupNorm(g, ch)


def conv_block(cin: int, cout: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(cin, cout, 3, padding=1, bias=False), _gn(cout), nn.ReLU(inplace=True),
        nn.Conv2d(cout, cout, 3, padding=1, bias=False), _gn(cout), nn.ReLU(inplace=True),
    )


class UNet(nn.Module):
    """5밴드 입력 → 물마스크 로짓 + 녹조지수 회귀."""

    def __init__(self, in_ch: int = 5, base: int = 32):
        super().__init__()
        self.in_ch = in_ch
        self.e1 = conv_block(in_ch, base)
        self.e2 = conv_block(base, base * 2)
        self.e3 = conv_block(base * 2, base * 4)
        self.e4 = conv_block(base * 4, base * 8)
        self.pool = nn.MaxPool2d(2)
        self.bottleneck = conv_block(base * 8, base * 16)
        self.u4 = nn.ConvTranspose2d(base * 16, base * 8, 2, stride=2); self.d4 = conv_block(base * 16, base * 8)
        self.u3 = nn.ConvTranspose2d(base * 8, base * 4, 2, stride=2);  self.d3 = conv_block(base * 8, base * 4)
        self.u2 = nn.ConvTranspose2d(base * 4, base * 2, 2, stride=2);  self.d2 = conv_block(base * 4, base * 2)
        self.u1 = nn.ConvTranspose2d(base * 2, base, 2, stride=2);      self.d1 = conv_block(base * 2, base)
        self.head_water = nn.Conv2d(base, 1, 1)   # 물/육지 로짓 (공간 문맥 활용)
        # 지수 헤드: 디코더 특징 + 원본 입력(픽셀 직접 접근)
        self.head_index = nn.Sequential(
            nn.Conv2d(base + in_ch, base, 1), nn.ReLU(inplace=True),
            nn.Conv2d(base, 1, 1),
        )

    def forward(self, x: torch.Tensor):
        e1 = self.e1(x); e2 = self.e2(self.pool(e1)); e3 = self.e3(self.pool(e2)); e4 = self.e4(self.pool(e3))
        b = self.bottleneck(self.pool(e4))
        d4 = self.d4(torch.cat([self.u4(b), e4], 1))
        d3 = self.d3(torch.cat([self.u3(d4), e3], 1))
        d2 = self.d2(torch.cat([self.u2(d3), e2], 1))
        d1 = self.d1(torch.cat([self.u1(d2), e1], 1))
        water = self.head_water(d1)
        index = self.head_index(torch.cat([d1, x], 1))   # 원본 입력 직접 참조
        return water, index
