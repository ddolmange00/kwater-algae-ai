# models/ — 녹조 세그멘테이션 모델

K-water 드론 다중분광 영상에서 **픽셀별 녹조 유/무**를 예측하는 세그멘테이션
모델 2종. 순수 PyTorch(torch, torch.nn)만 사용하며 외부 세그멘테이션
라이브러리에 의존하지 않는다.

## 입출력 규약

| 항목 | 형태 | 설명 |
|---|---|---|
| 입력 `x` | `(B, 5, H, W)` | 5밴드 반사율 (Blue·Green·Red·RedEdge·NIR). `_x.npy` 는 `(5,H,W)` |
| 출력 `logits` | `(B, 1, H, W)` | 시그모이드 **전** raw logit (이진 세그멘테이션) |
| 정답 `_label.npy` | `(H, W)` | {0=배경, 1=녹조, 255=무시} |
| `_valid.npy` | `(H, W)` bool | 유효 픽셀. False=학습 제외 |

> 손실 계산 시 `label==255` 와 `valid==False` 픽셀은 마스킹해서 제외한다.
> 모델 자체는 로짓만 내보내므로, 확률이 필요하면 `torch.sigmoid(logits)`,
> 이진 마스크는 `(torch.sigmoid(logits) > 0.5)` 로 얻는다.
> (참고: `_x.npy` 로드 후 배치 축을 붙여 `(B,5,H,W)` 로 만들어 넣는다.)

## 모델

### 1) `UNet` (unet.py)
표준 U-Net. 인코더-디코더 + skip connection 구조.
- `DoubleConv`(Conv-BN-ReLU ×2) 블록, MaxPool 다운샘플.
- 업샘플은 `bilinear=True`(양선형, 파라미터 없음) 또는 `False`(ConvTranspose).
- 880×1200 처럼 2의 배수가 아닌 크기도 concat 전에 자동 패딩으로 안전 처리.
- 가볍고 안정적인 기본 베이스라인.

### 2) `AttentionUNet` (attention_unet.py)
U-Net 백본 + **Attention Gate**(Oktay et al., 2018).
- 각 skip connection 에서 디코더 gating 신호로 인코더 특징을 픽셀별 가중.
- `alpha = sigmoid(psi(ReLU(W_g·g + W_x·x)))` 로 "어디를 볼지"를 학습.
- 경계·미세 녹조 등 관심 영역을 강조 → 잡음 많은 수면에서 유리할 수 있음.
- 인터페이스는 `UNet` 과 동일.

## 공통 인자

```
in_channels=5   # 입력 밴드 수
n_classes=1     # 출력 채널(이진=1)
base=64         # 첫 단계 특징 폭 (64→128→256→512→1024)
depth=4         # 다운샘플 횟수
bilinear=True   # 업샘플 방식
```

## 최소 사용 예

```python
import torch
from models import UNet, AttentionUNet

model = UNet(in_channels=5, n_classes=1)      # 또는 AttentionUNet(...)
x = torch.randn(2, 5, 256, 256)               # (B, 5, H, W)
logits = model(x)                             # (2, 1, 256, 256) raw logits
prob = torch.sigmoid(logits)                  # 확률
mask = (prob > 0.5).long()                    # 이진 예측 마스크
```

## 스모크 테스트

각 파일을 직접 실행하면 랜덤 텐서로 동작을 확인한다.

```bash
python src/models/unet.py
python src/models/attention_unet.py
```
