"""1차 학습모델(2026-08-08 수령)의 아키텍처.

팀 학습 코드가 우리 저장소에 없어서, 체크포인트의 state_dict 키·shape 에서
구조를 그대로 역설계해 재현한 것이다. `load_state_dict(..., strict=True)` 가
통과하면 구조가 정확히 일치한다는 뜻이다(키 이름·텐서 shape 가 전부 맞아야 통과).

체크포인트에서 읽어낸 사실
--------------------------
- 입력 5밴드 [Blue, Green, Red, RedEdge, NIR] · 출력 1채널 로짓(이진 세그멘테이션)
- base=32, depth=4 :  e1(32) e2(64) e3(128) e4(256) bottleneck(512)
- 업샘플 = ConvTranspose2d(2x2, stride 2)   (bias 있음)
- DoubleConv = [Conv3x3(bias 없음) → Norm → ReLU] × 2
- attunet 은 skip 마다 Attention Gate(wg·wx·psi), 중간채널 = 채널/2

⚠️ state_dict 만으로는 확정되지 않는 두 가지 — 실측으로 결정했다
    `load_state_dict(strict=True)` 는 **shape 만** 본다. 아래 둘은 shape 가 같아
    전부 통과하지만 결과는 완전히 달라진다. 그래서 실측 두 축으로 골랐다.

    ① 정규화 층 — running_mean/var 키가 없으니 BatchNorm(running stats 없음)·
       InstanceNorm·GroupNorm(g) 이 모두 후보. 파라미터는 전부 (C,) 로 동일.
    ② 디코더 concat 순서 — `[skip, up]` 인지 `[up, skip]` 인지.

    판정 축 1 : 두 모델(unet·attunet)이 서로 얼마나 일치하는가.
                같은 데이터로 학습됐으니 올바른 구성에서만 크게 일치한다.
    판정 축 2 : 예측 녹조 면적이 정답 비율과 맞는가.
                best.json 의 n_pos(60,490,568) ÷ 검증셋 화소수(445캡처 × 880×1200)
                = **정답 녹조 비율 12.87%**.

    실측 결과 (2026-08-09, 테스트 촬영일 16캡처)
        GN_2  일치 0.374  면적  1.00%      GN_16 일치 0.619  면적 23.25%
        GN_4  일치 0.467  면적  4.20%      GN_32 일치 0.647  면적 35.66%
        GN_8  일치 0.739  면적  9.52%  ←   BN    일치 0.530  면적 29.15%
    두 축 모두 GroupNorm(8) + `[up, skip]` 을 가리킨다.

    ※ 어디까지나 역설계다. 팀 원본 학습 코드를 받으면 반드시 대조할 것.
"""

from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


NORM_GROUPS = 8   # 실측으로 확정 (위 docstring 참조)


def _norm(ch: int) -> nn.Module:
    return nn.GroupNorm(NORM_GROUPS, ch)


class DoubleConv(nn.Module):
    """Conv-Norm-ReLU 를 두 번. 체크포인트 키가 body.0/1/3/4 이므로 Sequential 로 둔다."""

    def __init__(self, in_ch: int, out_ch: int):
        super().__init__()
        self.body = nn.Sequential(
            nn.Conv2d(in_ch, out_ch, 3, padding=1, bias=False),   # body.0
            _norm(out_ch),                                        # body.1
            nn.ReLU(inplace=True),                                # body.2
            nn.Conv2d(out_ch, out_ch, 3, padding=1, bias=False),  # body.3
            _norm(out_ch),                                        # body.4
            nn.ReLU(inplace=True),                                # body.5
        )

    def forward(self, x):
        return self.body(x)


class AttentionGate(nn.Module):
    """Oktay et al. (2018) Attention Gate.

    디코더 신호 g 로 인코더 skip x 를 픽셀별 가중한다.
    alpha = sigmoid(psi(ReLU(wg(g) + wx(x)))) · 출력 = x * alpha
    """

    def __init__(self, ch: int):
        super().__init__()
        inter = ch // 2
        self.wg = nn.Conv2d(ch, inter, 1)     # a*.wg
        self.wx = nn.Conv2d(ch, inter, 1)     # a*.wx
        self.psi = nn.Sequential(
            nn.Conv2d(inter, 1, 1),           # a*.psi.0
            nn.Sigmoid(),                     # a*.psi.1 (파라미터 없음)
        )

    def forward(self, g, x):
        return x * self.psi(F.relu(self.wg(g) + self.wx(x), inplace=True))


class AlgaeUNet(nn.Module):
    """녹조 이진 세그멘테이션 U-Net. attention=True 면 AttUNet.

    입력  (B, 5, H, W) — 상대반사율 스택을 밴드별 표준화한 값
    출력  (B, 1, H, W) — 시그모이드 **전** 로짓
    """

    def __init__(self, in_ch: int = 5, base: int = 32, attention: bool = False):
        super().__init__()
        c1, c2, c3, c4, c5 = base, base * 2, base * 4, base * 8, base * 16

        self.e1 = DoubleConv(in_ch, c1)
        self.e2 = DoubleConv(c1, c2)
        self.e3 = DoubleConv(c2, c3)
        self.e4 = DoubleConv(c3, c4)
        self.bottleneck = DoubleConv(c4, c5)
        self.pool = nn.MaxPool2d(2)

        self.u4 = nn.ConvTranspose2d(c5, c4, 2, stride=2)
        self.d4 = DoubleConv(c5, c4)          # skip(c4) + up(c4) = c5
        self.u3 = nn.ConvTranspose2d(c4, c3, 2, stride=2)
        self.d3 = DoubleConv(c4, c3)
        self.u2 = nn.ConvTranspose2d(c3, c2, 2, stride=2)
        self.d2 = DoubleConv(c3, c2)
        self.u1 = nn.ConvTranspose2d(c2, c1, 2, stride=2)
        self.d1 = DoubleConv(c2, c1)

        self.attention = attention
        if attention:
            self.a4 = AttentionGate(c4)
            self.a3 = AttentionGate(c3)
            self.a2 = AttentionGate(c2)
            self.a1 = AttentionGate(c1)

        self.head = nn.Conv2d(c1, 1, 1)

    @staticmethod
    def _pad_to(x, ref):
        """홀수 크기 때문에 업샘플 결과가 skip 보다 1픽셀 작아지는 경우를 보정."""
        dh, dw = ref.shape[-2] - x.shape[-2], ref.shape[-1] - x.shape[-1]
        if dh or dw:
            x = F.pad(x, [dw // 2, dw - dw // 2, dh // 2, dh - dh // 2])
        return x

    def _up(self, up_layer, gate, x, skip):
        x = self._pad_to(up_layer(x), skip)
        if self.attention:
            skip = gate(x, skip)
        return torch.cat([x, skip], dim=1)      # 순서 주의 — 업샘플이 앞 (실측 확정)

    def forward(self, x):
        s1 = self.e1(x)
        s2 = self.e2(self.pool(s1))
        s3 = self.e3(self.pool(s2))
        s4 = self.e4(self.pool(s3))
        b = self.bottleneck(self.pool(s4))

        d = self.d4(self._up(self.u4, getattr(self, "a4", None), b, s4))
        d = self.d3(self._up(self.u3, getattr(self, "a3", None), d, s3))
        d = self.d2(self._up(self.u2, getattr(self, "a2", None), d, s2))
        d = self.d1(self._up(self.u1, getattr(self, "a1", None), d, s1))
        return self.head(d)
