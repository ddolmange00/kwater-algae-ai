# -*- coding: utf-8 -*-
"""2헤드 세그멘테이션 모델 (docs/DESIGN.md §6).

    입력  x (5, H, W)  =  [Blue, Green, Red, RedEdge, NIR]  반사율
      │                   ※ 5밴드. 지수·수식은 입력에 없다.
      ▼
     U-Net 백본                                  ← 넓은 수용영역 = 공간 문맥
      │
      ├──▶ head_water (1,H,W)  물인가 (나무·정반사·콘크리트 배제)
      └──▶ head_index (1,H,W)  클로로필 지수 (연속값, NDCI 공간)

★ 원본 입력 x 를 헤드에 concat하지 않는다.
  레거시는 head_index(cat([d1, x])) 라, 헤드가 원본 RedEdge·Red를 직접 보고
  **나눗셈 지름길**로 NDCI를 뽑았다. 백본은 아무것도 안 배워도 됐다.
  레거시 val R² 0.995의 정체가 이것이다 (docs/MODEL_PIPELINE.md).

  x 를 끊어야 AI가 자기 함수를 찾는다 — Blue를 쓸지, 5밴드를 어떻게 조합할지,
  이웃을 얼마나 볼지 모델이 정한다. 결과가 NDCI가 아니어도 된다. 그게 목표다.

모델: UNet · AttentionUNet · HRNet.  get_model(name, in_ch, base) 로 생성.
출력: dict {"water": logit, "index": value}  — 헤드가 늘어도 안 깨진다.
"""
from typing import Dict

import torch
import torch.nn as nn
import torch.nn.functional as F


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


class _Heads(nn.Module):
    """디코더 최종 특징만 받는 두 헤드. 원본 입력 x 는 오지 않는다."""

    def __init__(self, ch: int):
        super().__init__()
        self.water = nn.Conv2d(ch, 1, 1)
        self.index = nn.Conv2d(ch, 1, 1)

    def forward(self, f: torch.Tensor) -> Dict[str, torch.Tensor]:
        return {"water": self.water(f), "index": self.index(f)}


# ────────────────────────────── U-Net ──────────────────────────────
class UNet(nn.Module):
    def __init__(self, in_ch: int = 5, base: int = 32):
        super().__init__()
        self.in_ch, self.base = in_ch, base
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
        self.heads = _Heads(base)

    def forward(self, x):
        e1 = self.e1(x); e2 = self.e2(self.pool(e1)); e3 = self.e3(self.pool(e2)); e4 = self.e4(self.pool(e3))
        b = self.bottleneck(self.pool(e4))
        d4 = self.d4(torch.cat([self.u4(b), e4], 1))
        d3 = self.d3(torch.cat([self.u3(d4), e3], 1))
        d2 = self.d2(torch.cat([self.u2(d3), e2], 1))
        d1 = self.d1(torch.cat([self.u1(d2), e1], 1))
        return self.heads(d1)          # ★ x 를 넘기지 않는다


# ─────────────────────────── Attention U-Net ───────────────────────────
class AttentionGate(nn.Module):
    """skip(x)을 gating(g) 신호로 재가중."""

    def __init__(self, f_g: int, f_x: int, f_int: int):
        super().__init__()
        self.wg = nn.Conv2d(f_g, f_int, 1)
        self.wx = nn.Conv2d(f_x, f_int, 1)
        self.psi = nn.Sequential(nn.Conv2d(f_int, 1, 1), nn.Sigmoid())
        self.relu = nn.ReLU(inplace=True)

    def forward(self, g, x):
        return x * self.psi(self.relu(self.wg(g) + self.wx(x)))


class AttentionUNet(nn.Module):
    def __init__(self, in_ch: int = 5, base: int = 32):
        super().__init__()
        self.in_ch, self.base = in_ch, base
        self.e1 = conv_block(in_ch, base)
        self.e2 = conv_block(base, base * 2)
        self.e3 = conv_block(base * 2, base * 4)
        self.e4 = conv_block(base * 4, base * 8)
        self.pool = nn.MaxPool2d(2)
        self.bottleneck = conv_block(base * 8, base * 16)
        self.u4 = nn.ConvTranspose2d(base * 16, base * 8, 2, stride=2)
        self.a4 = AttentionGate(base * 8, base * 8, base * 4); self.d4 = conv_block(base * 16, base * 8)
        self.u3 = nn.ConvTranspose2d(base * 8, base * 4, 2, stride=2)
        self.a3 = AttentionGate(base * 4, base * 4, base * 2); self.d3 = conv_block(base * 8, base * 4)
        self.u2 = nn.ConvTranspose2d(base * 4, base * 2, 2, stride=2)
        self.a2 = AttentionGate(base * 2, base * 2, base);     self.d2 = conv_block(base * 4, base * 2)
        self.u1 = nn.ConvTranspose2d(base * 2, base, 2, stride=2)
        self.a1 = AttentionGate(base, base, max(1, base // 2)); self.d1 = conv_block(base * 2, base)
        self.heads = _Heads(base)

    def forward(self, x):
        e1 = self.e1(x); e2 = self.e2(self.pool(e1)); e3 = self.e3(self.pool(e2)); e4 = self.e4(self.pool(e3))
        b = self.bottleneck(self.pool(e4))
        g4 = self.u4(b); d4 = self.d4(torch.cat([g4, self.a4(g4, e4)], 1))
        g3 = self.u3(d4); d3 = self.d3(torch.cat([g3, self.a3(g3, e3)], 1))
        g2 = self.u2(d3); d2 = self.d2(torch.cat([g2, self.a2(g2, e2)], 1))
        g1 = self.u1(d2); d1 = self.d1(torch.cat([g1, self.a1(g1, e1)], 1))
        return self.heads(d1)          # ★ x 를 넘기지 않는다


# ────────────────────────────── HRNet (compact) ──────────────────────────────
class ResBlock(nn.Module):
    def __init__(self, c: int):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv2d(c, c, 3, padding=1, bias=False), _gn(c), nn.ReLU(inplace=True),
            nn.Conv2d(c, c, 3, padding=1, bias=False), _gn(c),
        )
        self.relu = nn.ReLU(inplace=True)

    def forward(self, x):
        return self.relu(x + self.conv(x))


def _down(cin: int, cout: int) -> nn.Sequential:
    return nn.Sequential(nn.Conv2d(cin, cout, 3, stride=2, padding=1, bias=False),
                         _gn(cout), nn.ReLU(inplace=True))


class HRNet(nn.Module):
    """고해상 병렬 분기(/1, /2, /4)를 유지하고 최종에 융합.

    ⚠️ 수용영역이 U-Net보다 좁다. 나무 vs 스컴 구분은 넓은 문맥이 필요하므로
       (docs/DESIGN.md §2) 이 프로젝트에서는 U-Net이 1순위다. 비교용으로만 둔다.
    """

    def __init__(self, in_ch: int = 5, base: int = 32):
        super().__init__()
        self.in_ch, self.base = in_ch, base
        C = base
        self.stem = conv_block(in_ch, C)
        self.b0a = ResBlock(C)
        self.down1 = _down(C, 2 * C)
        self.b0b = ResBlock(C); self.b1b = ResBlock(2 * C)
        self.down2 = _down(2 * C, 4 * C)
        self.b0c = ResBlock(C); self.b1c = ResBlock(2 * C); self.b2c = ResBlock(4 * C)
        self.f1 = nn.Conv2d(2 * C, C, 1)
        self.f2 = nn.Conv2d(4 * C, C, 1)
        self.fuse = conv_block(3 * C, C)
        self.heads = _Heads(C)

    def forward(self, x):
        h = self.stem(x)
        h = self.b0a(h)
        l1 = self.down1(h)
        h = self.b0b(h); l1 = self.b1b(l1)
        l2 = self.down2(l1)
        h = self.b0c(h); l1 = self.b1c(l1); l2 = self.b2c(l2)
        size = h.shape[-2:]
        l1u = F.interpolate(self.f1(l1), size=size, mode="bilinear", align_corners=False)
        l2u = F.interpolate(self.f2(l2), size=size, mode="bilinear", align_corners=False)
        return self.heads(self.fuse(torch.cat([h, l1u, l2u], 1)))    # ★ x 를 넘기지 않는다


# ────────────────────────────── factory ──────────────────────────────
_MODELS = {"unet": UNet, "attunet": AttentionUNet, "hrnet": HRNet}


def get_model(name: str, in_ch: int = 5, base: int = 32) -> nn.Module:
    name = name.lower()
    if name not in _MODELS:
        raise ValueError(f"unknown model '{name}'. 선택: {list(_MODELS)}")
    return _MODELS[name](in_ch, base)
