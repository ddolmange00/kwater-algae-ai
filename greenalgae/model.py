# -*- coding: utf-8 -*-
"""녹조 지수 회귀용 세그멘테이션 모델 (2-헤드: 물마스크 + 지수).

입력: 5밴드 (B, G, R, RedEdge, NIR)  →  출력: (water_logit, index)

공통 개선점:
- GroupNorm (작은 배치에서도 안정)
- 지수 헤드가 원본 입력(5밴드)을 직접 참조 → 픽셀단위 지수 재현력↑

모델:
- UNet          : 기본 U-Net
- AttentionUNet : skip에 attention gate (물 경계 개선)
- HRNet         : 고해상 유지(다운샘플 병렬 분기 + 최종 융합, 픽셀정밀 유리)

get_model(name, in_ch, base) 로 생성.
"""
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


def _index_head(base: int, in_ch: int) -> nn.Sequential:
    # 디코더 특징 + 원본 입력(픽셀 직접 접근)
    return nn.Sequential(
        nn.Conv2d(base + in_ch, base, 1), nn.ReLU(inplace=True),
        nn.Conv2d(base, 1, 1),
    )


# ────────────────────────────── U-Net ──────────────────────────────
class UNet(nn.Module):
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
        self.head_water = nn.Conv2d(base, 1, 1)
        self.head_index = _index_head(base, in_ch)

    def forward(self, x):
        e1 = self.e1(x); e2 = self.e2(self.pool(e1)); e3 = self.e3(self.pool(e2)); e4 = self.e4(self.pool(e3))
        b = self.bottleneck(self.pool(e4))
        d4 = self.d4(torch.cat([self.u4(b), e4], 1))
        d3 = self.d3(torch.cat([self.u3(d4), e3], 1))
        d2 = self.d2(torch.cat([self.u2(d3), e2], 1))
        d1 = self.d1(torch.cat([self.u1(d2), e1], 1))
        return self.head_water(d1), self.head_index(torch.cat([d1, x], 1))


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
        a = self.psi(self.relu(self.wg(g) + self.wx(x)))
        return x * a


class AttentionUNet(nn.Module):
    def __init__(self, in_ch: int = 5, base: int = 32):
        super().__init__()
        self.in_ch = in_ch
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
        self.a1 = AttentionGate(base, base, base // 2);        self.d1 = conv_block(base * 2, base)
        self.head_water = nn.Conv2d(base, 1, 1)
        self.head_index = _index_head(base, in_ch)

    def forward(self, x):
        e1 = self.e1(x); e2 = self.e2(self.pool(e1)); e3 = self.e3(self.pool(e2)); e4 = self.e4(self.pool(e3))
        b = self.bottleneck(self.pool(e4))
        g4 = self.u4(b); d4 = self.d4(torch.cat([g4, self.a4(g4, e4)], 1))
        g3 = self.u3(d4); d3 = self.d3(torch.cat([g3, self.a3(g3, e3)], 1))
        g2 = self.u2(d3); d2 = self.d2(torch.cat([g2, self.a2(g2, e2)], 1))
        g1 = self.u1(d2); d1 = self.d1(torch.cat([g1, self.a1(g1, e1)], 1))
        return self.head_water(d1), self.head_index(torch.cat([d1, x], 1))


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
    return nn.Sequential(nn.Conv2d(cin, cout, 3, stride=2, padding=1, bias=False), _gn(cout), nn.ReLU(inplace=True))


class HRNet(nn.Module):
    """고해상 병렬 분기(/1, /2, /4)를 유지하고 최종에 융합. 픽셀단위 정밀에 유리."""
    def __init__(self, in_ch: int = 5, base: int = 32):
        super().__init__()
        self.in_ch = in_ch
        C = base
        self.stem = conv_block(in_ch, C)          # /1, C
        self.b0a = ResBlock(C)
        self.down1 = _down(C, 2 * C)              # /2
        self.b0b = ResBlock(C); self.b1b = ResBlock(2 * C)
        self.down2 = _down(2 * C, 4 * C)          # /4
        self.b0c = ResBlock(C); self.b1c = ResBlock(2 * C); self.b2c = ResBlock(4 * C)
        self.f1 = nn.Conv2d(2 * C, C, 1)          # /2 → C
        self.f2 = nn.Conv2d(4 * C, C, 1)          # /4 → C
        self.fuse = conv_block(3 * C, C)
        self.head_water = nn.Conv2d(C, 1, 1)
        self.head_index = _index_head(C, in_ch)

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
        f = self.fuse(torch.cat([h, l1u, l2u], 1))
        return self.head_water(f), self.head_index(torch.cat([f, x], 1))


# ────────────────────────────── factory ──────────────────────────────
_MODELS = {"unet": UNet, "attunet": AttentionUNet, "hrnet": HRNet}


def get_model(name: str, in_ch: int = 5, base: int = 32) -> nn.Module:
    name = name.lower()
    if name not in _MODELS:
        raise ValueError(f"unknown model '{name}'. 선택: {list(_MODELS)}")
    return _MODELS[name](in_ch, base)
