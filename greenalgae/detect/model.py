# -*- coding: utf-8 -*-
"""단일 이진 헤드 세그멘테이션 모델 (docs/DESIGN.md §4·§11).

    입력  x (5, H, W)  =  [Blue, Green, Red, RedEdge, NIR]  반사율
      │                   ※ 5밴드뿐. NDCI·수식은 입력에 없다.
      ▼
     인코더-디코더 (U-Net 계열)                   ← 공간 문맥 + 5밴드 관계
      │
      └──▶ head (out_ch, H, W)
             out_ch 1 : 녹조 로짓 → sigmoid → 0/1              (기본 · 예전 그대로)
             out_ch 3 : 0 물 · 1 녹조 · 2 육지 → softmax        (2026-08-27 · codes.py)
             out_ch 4 : + 3 그림자                              (2026-08-28 · codes.py)

★ 원본 입력 x 를 헤드에 concat하지 않는다. 헤드가 RedEdge·Red를 직접 보고 NDCI를
  '나눗셈 지름길'로 재현하면 백본이 아무것도 안 배운다. x 를 끊어야 5밴드 전체로
  녹조를 판단하는 함수를 스스로 찾는다.

버전 로드맵 (DESIGN.md §11):
    unet      v1  바닐라 U-Net
    unet_se   v2  U-Net + 채널(스펙트럴) 어텐션 (Squeeze-Excitation)
    attunet   v3  Attention U-Net (공간 게이트)

출력: 로짓 텐서 (B, 1, H, W).
"""
import torch
import torch.nn as nn
import torch.nn.functional as F


def _gn(ch: int, groups: int = 8) -> nn.GroupNorm:
    g = min(groups, ch)
    while ch % g != 0:
        g -= 1
    return nn.GroupNorm(g, ch)


class SEBlock(nn.Module):
    """채널(스펙트럴) 어텐션 — 채널별 중요도를 학습해 재가중 (v2).

    5밴드/특징채널 간 관계를 데이터로 학습한다 → NDCI의 고정 2밴드 비율을 넘어선다.
    """

    def __init__(self, ch: int, r: int = 8):
        super().__init__()
        h = max(4, ch // r)
        self.fc = nn.Sequential(
            nn.AdaptiveAvgPool2d(1),
            nn.Conv2d(ch, h, 1), nn.ReLU(inplace=True),
            nn.Conv2d(h, ch, 1), nn.Sigmoid(),
        )

    def forward(self, x):
        return x * self.fc(x)


class ConvBlock(nn.Module):
    """3x3 conv ×2 + GroupNorm + ReLU. se=True 면 채널 어텐션을 뒤에 붙인다."""

    def __init__(self, cin: int, cout: int, se: bool = False):
        super().__init__()
        self.body = nn.Sequential(
            nn.Conv2d(cin, cout, 3, padding=1, bias=False), _gn(cout), nn.ReLU(inplace=True),
            nn.Conv2d(cout, cout, 3, padding=1, bias=False), _gn(cout), nn.ReLU(inplace=True),
        )
        self.se = SEBlock(cout) if se else nn.Identity()

    def forward(self, x):
        return self.se(self.body(x))


# ────────────────────────────── U-Net (v1 / v2) ──────────────────────────────
class UNet(nn.Module):
    """바닐라 U-Net (se=False = v1) / 채널 어텐션 U-Net (se=True = v2)."""

    def __init__(self, in_ch: int = 5, base: int = 32, se: bool = False,
                 out_ch: int = 1):
        # out_ch — 1 이면 예전 그대로(녹조 로짓 하나 · sigmoid).
        #          3 이면 0 물 · 1 녹조 · 2 육지 (softmax · greenalgae/learn/codes.py).
        # 기본이 1 이라 기존 체크포인트(runs/unet2 …)가 그대로 로드된다.
        super().__init__()
        self.in_ch, self.base, self.se_on, self.out_ch = in_ch, base, se, out_ch
        cb = lambda a, b: ConvBlock(a, b, se)
        self.e1 = cb(in_ch, base)
        self.e2 = cb(base, base * 2)
        self.e3 = cb(base * 2, base * 4)
        self.e4 = cb(base * 4, base * 8)
        self.pool = nn.MaxPool2d(2)
        self.bottleneck = cb(base * 8, base * 16)
        self.u4 = nn.ConvTranspose2d(base * 16, base * 8, 2, stride=2); self.d4 = cb(base * 16, base * 8)
        self.u3 = nn.ConvTranspose2d(base * 8, base * 4, 2, stride=2);  self.d3 = cb(base * 8, base * 4)
        self.u2 = nn.ConvTranspose2d(base * 4, base * 2, 2, stride=2);  self.d2 = cb(base * 4, base * 2)
        self.u1 = nn.ConvTranspose2d(base * 2, base, 2, stride=2);      self.d1 = cb(base * 2, base)
        self.head = nn.Conv2d(base, out_ch, 1)

    def forward(self, x):
        e1 = self.e1(x); e2 = self.e2(self.pool(e1)); e3 = self.e3(self.pool(e2)); e4 = self.e4(self.pool(e3))
        b = self.bottleneck(self.pool(e4))
        d4 = self.d4(torch.cat([self.u4(b), e4], 1))
        d3 = self.d3(torch.cat([self.u3(d4), e3], 1))
        d2 = self.d2(torch.cat([self.u2(d3), e2], 1))
        d1 = self.d1(torch.cat([self.u1(d2), e1], 1))
        return self.head(d1)           # ★ x 를 넘기지 않는다


# ─────────────────────────── Attention U-Net (v3) ───────────────────────────
class AttentionGate(nn.Module):
    """skip(x)을 gating(g) 신호로 재가중 (공간 어텐션)."""

    def __init__(self, f_g: int, f_x: int, f_int: int):
        super().__init__()
        self.wg = nn.Conv2d(f_g, f_int, 1)
        self.wx = nn.Conv2d(f_x, f_int, 1)
        self.psi = nn.Sequential(nn.Conv2d(f_int, 1, 1), nn.Sigmoid())
        self.relu = nn.ReLU(inplace=True)

    def forward(self, g, x):
        return x * self.psi(self.relu(self.wg(g) + self.wx(x)))


class AttentionUNet(nn.Module):
    def __init__(self, in_ch: int = 5, base: int = 32, out_ch: int = 1):
        super().__init__()
        self.in_ch, self.base = in_ch, base
        self.e1 = ConvBlock(in_ch, base)
        self.e2 = ConvBlock(base, base * 2)
        self.e3 = ConvBlock(base * 2, base * 4)
        self.e4 = ConvBlock(base * 4, base * 8)
        self.pool = nn.MaxPool2d(2)
        self.bottleneck = ConvBlock(base * 8, base * 16)
        self.u4 = nn.ConvTranspose2d(base * 16, base * 8, 2, stride=2)
        self.a4 = AttentionGate(base * 8, base * 8, base * 4); self.d4 = ConvBlock(base * 16, base * 8)
        self.u3 = nn.ConvTranspose2d(base * 8, base * 4, 2, stride=2)
        self.a3 = AttentionGate(base * 4, base * 4, base * 2); self.d3 = ConvBlock(base * 8, base * 4)
        self.u2 = nn.ConvTranspose2d(base * 4, base * 2, 2, stride=2)
        self.a2 = AttentionGate(base * 2, base * 2, base);     self.d2 = ConvBlock(base * 4, base * 2)
        self.u1 = nn.ConvTranspose2d(base * 2, base, 2, stride=2)
        self.a1 = AttentionGate(base, base, max(1, base // 2)); self.d1 = ConvBlock(base * 2, base)
        self.head = nn.Conv2d(base, out_ch, 1)

    def forward(self, x):
        e1 = self.e1(x); e2 = self.e2(self.pool(e1)); e3 = self.e3(self.pool(e2)); e4 = self.e4(self.pool(e3))
        b = self.bottleneck(self.pool(e4))
        g4 = self.u4(b); d4 = self.d4(torch.cat([g4, self.a4(g4, e4)], 1))
        g3 = self.u3(d4); d3 = self.d3(torch.cat([g3, self.a3(g3, e3)], 1))
        g2 = self.u2(d3); d2 = self.d2(torch.cat([g2, self.a2(g2, e2)], 1))
        g1 = self.u1(d2); d1 = self.d1(torch.cat([g1, self.a1(g1, e1)], 1))
        return self.head(d1)           # ★ x 를 넘기지 않는다


# ────────────────────────────── factory ──────────────────────────────
def out_ch_of(ck) -> int:
    """체크포인트가 몇 클래스를 말하는가. 모델을 만들기 **전에** 알아야 한다.

    `out_ch` 를 안 적던 시절의 체크포인트도 있어서 출력층 모양으로 되짚는다.
    이걸 안 보고 `get_model(...)` 기본값(1)으로 만들면 4-클래스 가중치를 실을 때
    `size mismatch for head.weight` 로 죽는다.
    """
    n = ck.get("out_ch") or ck.get("classes")
    if n:
        return 1 if int(n) == 2 else int(n)          # classes 2 = 이진(채널 1)
    w = ck["model"].get("head.weight")
    return int(w.shape[0]) if w is not None else 1


def get_model(name: str, in_ch: int = 5, base: int = 32,
              out_ch: int = 1) -> nn.Module:
    """out_ch 1 = 녹조 이진(기본) · 3 = +육지 · 4 = +그림자 (greenalgae/learn/codes.py)."""
    name = name.lower()
    if name == "unet":
        return UNet(in_ch, base, se=False, out_ch=out_ch)      # v1
    if name == "unet_se":
        return UNet(in_ch, base, se=True, out_ch=out_ch)       # v2
    if name == "attunet":
        return AttentionUNet(in_ch, base, out_ch=out_ch)       # v3
    raise ValueError(f"unknown model '{name}'. 선택: unet, unet_se, attunet")
