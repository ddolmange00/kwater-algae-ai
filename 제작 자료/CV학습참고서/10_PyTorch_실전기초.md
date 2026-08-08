# Chapter 10. PyTorch 실전 기초 — 코드로 굴려보기

> 📌 이 챕터에서 배우는 것
> - **PyTorch**가 무엇이고, 왜 딥러닝의 사실상 표준 도구인지
> - **텐서(tensor)** — NumPy 배열과 거의 똑같지만 GPU와 자동미분이 되는 마법의 배열
> - **autograd** 3박자: `requires_grad` → `loss.backward()` → `optimizer.step()` (→ Ch.4 경사하강의 실제 구현)
> - 데이터를 모델에 떠먹여주는 **Dataset / DataLoader** 파이프라인
> - `nn.Module`과 **segmentation-models-pytorch**로 U-Net을 단 몇 줄에 만들기
> - **표준 학습 루프**, 검증 루프, GPU·혼합정밀도(AMP), 체크포인트 저장/로드
> - 초보가 100% 만나는 에러 3종과 디버깅 멘탈 모델

지금까지 우리는 머신러닝의 원리(→ Ch.3), 경사하강(→ Ch.4), 신경망(→ Ch.5), CNN(→ Ch.6), 그리고 U-Net(→ Ch.8)을 '머릿속'에서 이해했어요. 이번 챕터는 그 모든 개념을 **실제로 돌아가는 코드**로 바꾸는 시간입니다. 걱정 마세요. 새로운 수학은 거의 없습니다. 이미 배운 개념들이 코드에서 어떤 이름으로 등장하는지만 익히면 돼요.

> 실행 환경 전제: **Google Colab 또는 Kaggle Notebook의 무료 GPU**. 상단 메뉴에서 런타임 유형을 GPU로 바꾸면 됩니다. 별도 설치 없이 `import torch`가 바로 됩니다.

---

## A. PyTorch란 무엇이고 왜 표준인가

**PyTorch**는 페이스북(현 Meta)이 만든 딥러닝 라이브러리예요. 한 문단으로 정리하면 이렇습니다. 신경망을 만들려면 (1) 숫자 덩어리를 GPU에서 빠르게 계산하고, (2) 미분(기울기)을 자동으로 구하고, (3) 흔히 쓰는 층(layer)들을 레고 블록처럼 조립할 수 있어야 하는데, PyTorch가 이 셋을 아주 '파이썬답게' 제공합니다. 코드가 우리가 평소 쓰는 파이썬과 거의 똑같아서 읽기 쉽고, 에러가 나면 그 줄에서 바로 멈춰 디버깅하기 좋아요. 그래서 지금 전 세계 연구실과 회사, 그리고 우리가 쓸 라이브러리들(예: segmentation-models-pytorch)이 대부분 PyTorch 위에서 돌아갑니다. 한마디로 **딥러닝 세계의 공용어**예요.

비유하자면, NumPy(→ Ch.2)가 '계산기'라면 PyTorch는 '미분까지 자동으로 해주고 GPU도 부리는 슈퍼 계산기'입니다.

---

## B. 텐서(Tensor) — GPU와 미분이 되는 NumPy 배열

딥러닝에서 모든 데이터는 결국 숫자 배열입니다. 이미지 한 장도, 정답 마스크도, 모델 내부의 가중치도 전부 숫자 배열이죠(→ Ch.1). PyTorch에서 이 배열을 **텐서(tensor)** 라고 부릅니다.

텐서는 NumPy 배열과 **사실상 쌍둥이**예요. 사용법이 거의 같습니다. 다만 두 가지 초능력이 더 있어요.

1. **GPU에서 연산 가능** — 수천 개의 곱셈을 동시에 처리해 훨씬 빠릅니다.
2. **자동미분(autograd) 지원** — 기울기를 알아서 계산해 줍니다(다음 절에서).

```python
import torch

# 1) 텐서 만들기 (NumPy랑 똑같죠?)
a = torch.tensor([[1.0, 2.0],
                  [3.0, 4.0]])      # 2x2 텐서
b = torch.zeros(2, 2)              # 0으로 채운 텐서
c = torch.rand(2, 2)              # 0~1 난수

# 2) 연산도 NumPy처럼
d = a + b
e = a @ c                          # 행렬 곱

# 3) 모양(shape) 확인 — 디버깅의 90%는 shape 확인입니다
print(a.shape)                     # torch.Size([2, 2])
```

### shape는 '상자의 치수표'

`shape`는 텐서가 몇 차원이고 각 차원에 몇 개가 들어있는지 알려주는 치수표예요. 딥러닝에서 가장 자주 보게 될 모양은 **이미지 배치**입니다.

| 표기 | 의미 | 녹조 예시 |
|---|---|---|
| `(B, C, H, W)` | 배치, 채널, 높이, 너비 | `(8, 3, 256, 256)` = 256×256 RGB 드론 이미지 8장 |

> 🌊 녹조 프로젝트 연결: 드론 영상은 `(B, 3, H, W)`로 모델에 들어가고, 정답 마스크(녹조=1, 물=0)는 `(B, 1, H, W)`로 들어갑니다. 학습 내내 이 두 shape가 맞물리는지가 핵심이에요.

### 디바이스 이동 — CPU와 GPU 사이

텐서는 CPU 또는 GPU 메모리 중 한 곳에 살아요. GPU의 빠른 연산을 쓰려면 텐서를 GPU로 '옮겨'줘야 합니다. 이 패턴은 외워두면 평생 씁니다.

```python
# GPU가 있으면 'cuda', 없으면 'cpu' 자동 선택 — 거의 항상 이 한 줄로 시작
device = "cuda" if torch.cuda.is_available() else "cpu"

x = torch.rand(2, 2)
x = x.to(device)                   # 텐서를 GPU로 이동
model = model.to(device)           # 모델도 같은 곳으로 (뒤에서)
```

핵심 규칙 하나: **연산에 참여하는 텐서들은 모두 같은 디바이스에 있어야 합니다.** 하나는 CPU, 하나는 GPU면 에러가 나요(이건 F절에서 다시).

---

## C. autograd — 경사하강의 '자동 기울기' 3박자

Ch.4에서 우리는 "오차(loss)를 줄이는 방향으로 가중치를 조금씩 굴린다"는 경사하강(gradient descent)을 배웠어요. 그 '방향'이 바로 **기울기(gradient)** 였죠. 손으로 미분을 일일이 구하는 건 악몽인데, PyTorch는 이걸 **autograd**로 자동화합니다.

원리를 직관으로만 말하면 이래요. PyTorch는 여러분이 텐서로 계산을 할 때마다 "누가 누구로부터 나왔는지" 계산 과정을 몰래 기록해 둡니다(이걸 계산 그래프라고 해요). 그리고 마지막에 "거꾸로 추적"하면서 각 가중치가 loss에 얼마나 영향을 줬는지(=기울기)를 한 번에 구해줍니다. 마치 요리를 망쳤을 때 "어느 재료를 얼마나 줄였어야 했나"를 역으로 따져보는 것과 같아요.

실전에서는 이 **3박자**만 기억하면 됩니다.

```python
# 0) 학습시킬 파라미터에는 'requires_grad=True' — "이 값의 기울기를 추적해줘"
w = torch.tensor([2.0], requires_grad=True)

# (1) 순전파: 예측하고 loss 계산
loss = (w * 3 - 10) ** 2           # 아주 단순한 예시 loss

# (2) 역전파: 기울기를 자동으로 계산 → w.grad에 채워짐
loss.backward()
print(w.grad)                      # loss를 줄이려면 w를 어디로 움직여야 하는지

# (3) 갱신: 옵티마이저가 w.grad를 보고 w를 조금 움직임 (아래 학습 루프에서)
```

실전에서는 이 3박자를 우리가 직접 쓰지 않고, **옵티마이저(optimizer)** 객체에게 맡깁니다.

```python
optimizer = torch.optim.Adam(model.parameters(), lr=1e-3)
# 학습 루프 안에서:
optimizer.zero_grad()   # 이전 기울기 청소 (★ 빼먹으면 기울기가 누적돼 학습이 망가져요)
loss.backward()         # 기울기 계산
optimizer.step()        # 기울기 방향으로 가중치 한 발짝 이동
```

> 외울 주문: **`zero_grad` → `backward` → `step`**. 이 세 줄이 Ch.4 경사하강의 실제 구현체입니다. `Adam`은 학습률을 알아서 잘 조절해주는 똑똑한 경사하강 변형이라고만 알아두세요(자세한 종류는 → Ch.4).

---

## D. 데이터 파이프라인 — Dataset과 DataLoader

모델에게 데이터를 먹이려면 '한 장씩 꺼내오는 방법'과 '여러 장을 묶어 배치로 만드는 방법'이 필요해요. PyTorch는 이 둘을 깔끔하게 나눠놨습니다.

- **Dataset**: "i번째 샘플(이미지+정답) 하나를 어떻게 가져오나"를 정의 — 식재료 보관 창고.
- **DataLoader**: Dataset에서 자동으로 여러 개를 꺼내 배치로 묶고, 섞고(shuffle), 병렬로 미리 준비 — 주방의 서빙 담당.

### 커스텀 Dataset 골격

Dataset 클래스에는 딱 두 개의 메서드만 채우면 됩니다.

- `__len__`: 데이터가 총 몇 개인지
- `__getitem__`: i번째 (이미지, 마스크) 쌍을 돌려주기

```python
import os
import numpy as np
from PIL import Image
from torch.utils.data import Dataset, DataLoader

class GreenAlgaeDataset(Dataset):
    def __init__(self, image_dir, mask_dir, transform=None):
        self.image_paths = sorted(os.listdir(image_dir))  # 파일 목록
        self.image_dir = image_dir
        self.mask_dir = mask_dir
        self.transform = transform                        # 증강/전처리 (→ Ch.9)

    def __len__(self):
        return len(self.image_paths)                      # 전체 샘플 개수

    def __getitem__(self, i):
        name = self.image_paths[i]
        # 이미지(RGB)와 정답 마스크(흑백 0/1) 불러오기
        image = np.array(Image.open(os.path.join(self.image_dir, name)).convert("RGB"))
        mask  = np.array(Image.open(os.path.join(self.mask_dir,  name)).convert("L"))

        if self.transform:                                # 같은 변환을 이미지·마스크에 함께
            augmented = self.transform(image=image, mask=mask)
            image, mask = augmented["image"], augmented["mask"]
        return image, mask                                # (이미지, 마스크) 한 쌍 반환
```

### DataLoader로 배치 만들기

```python
train_ds = GreenAlgaeDataset("imgs/train", "masks/train", transform=train_tf)

train_loader = DataLoader(
    train_ds,
    batch_size=8,        # 한 번에 8장씩 묶기
    shuffle=True,        # 매 epoch마다 순서 섞기 (학습용은 True)
    num_workers=2,       # 데이터를 미리 준비하는 일꾼 수 (속도↑)
)
```

이제 `for image, mask in train_loader:` 한 줄이면 8장씩 묶인 배치가 알아서 흘러나옵니다.

> 🌊 녹조 프로젝트 연결: 본 프로젝트에서 여러분이 직접 손볼 코드는 사실 이 `Dataset`의 `__getitem__` 정도예요. 드론 이미지 폴더와 라벨링 툴에서 나온 마스크 폴더를 연결하는 부분이죠. 나머지 학습 코드는 거의 그대로 재사용합니다.

> `transform`(데이터 증강)은 회전·좌우반전·밝기 변경 등으로 데이터를 '불려서' 모델을 튼튼하게 만드는 기법이에요. 자세한 내용은 → Ch.9에서 다룹니다. 여기서는 "이미지와 마스크에 **똑같은** 변환을 적용해야 한다"만 기억하세요(이미지만 뒤집고 마스크는 안 뒤집으면 정답이 어긋나니까요).

---

## E. 모델 정의와 학습 루프

### nn.Module — 모든 모델의 부모

PyTorch의 모든 신경망은 `nn.Module`을 상속해서 만듭니다. 규칙은 단순해요. `__init__`에서 사용할 층들을 선언하고, `forward`에서 데이터가 그 층들을 어떤 순서로 통과하는지 적습니다. forward가 곧 Ch.5의 '순전파(forward pass)'예요.

```python
import torch.nn as nn

class TinyNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.conv = nn.Conv2d(3, 16, kernel_size=3, padding=1)  # 층 선언
        self.relu = nn.ReLU()

    def forward(self, x):              # 데이터가 흘러가는 길
        return self.relu(self.conv(x))
```

### U-Net을 단 몇 줄로 — segmentation-models-pytorch

다행히 U-Net(→ Ch.8) 같은 검증된 모델은 우리가 바닥부터 짤 필요가 없어요. **segmentation-models-pytorch**(줄여서 `smp`) 라이브러리가 잘 만들어진 분할 모델을 한 줄로 제공합니다.

```python
# Colab/Kaggle: 한 번만 설치
# !pip install segmentation-models-pytorch

import segmentation_models_pytorch as smp

model = smp.Unet(
    encoder_name="resnet34",        # 등뼈(backbone) — 특징 추출기
    encoder_weights="imagenet",     # ImageNet 사전학습 가중치로 시작 (→ Ch.9 전이학습)
    in_channels=3,                  # 입력 채널: RGB라 3
    classes=1,                      # 출력 채널: 녹조 1종이라 1 (이진 분할)
).to(device)
```

세 줄 안에 담긴 의미를 풀면 이래요. `encoder_name="resnet34"`는 이미지에서 특징을 뽑는 등뼈로 ResNet-34를 쓰겠다는 뜻이고, `encoder_weights="imagenet"`은 이미 수백만 장으로 학습된 가중치에서 출발하겠다는 **전이학습(transfer learning)**(→ Ch.9)이에요. `classes=1`은 "녹조냐 아니냐"만 가리는 이진 분할이라 출력 채널을 1로 둔 겁니다.

### 표준 학습 루프 — 이 한 덩어리가 핵심

이제 모든 조각을 모읍니다. **이 루프 구조는 거의 모든 PyTorch 프로젝트에서 똑같아요.** 통째로 익혀두세요.

```python
import torch

device = "cuda" if torch.cuda.is_available() else "cpu"
model = model.to(device)

# 손실 함수와 옵티마이저 (이진 분할 → BCEWithLogitsLoss가 무난)
loss_fn = nn.BCEWithLogitsLoss()
optimizer = torch.optim.Adam(model.parameters(), lr=1e-3)

EPOCHS = 20
for epoch in range(EPOCHS):                     # ① 전체 데이터를 몇 바퀴 돌지
    model.train()                               # 학습 모드 켜기
    for image, mask in train_loader:            # ② 배치 단위로 반복
        image = image.to(device)                # 데이터를 GPU로
        mask  = mask.to(device).float()

        optimizer.zero_grad()                   # (1) 기울기 청소
        pred = model(image)                     # (2) 순전파: 예측
        loss = loss_fn(pred, mask)              # (3) 오차 계산
        loss.backward()                         # (4) 역전파: 기울기
        optimizer.step()                        # (5) 가중치 갱신

    print(f"epoch {epoch}  loss {loss.item():.4f}")
```

`epoch`은 데이터 전체를 한 바퀴 도는 것, 그 안의 `for ... train_loader`는 배치를 차례로 처리하는 것. 그리고 배치마다 도는 **`zero_grad → forward → loss → backward → step`** 이 다섯 줄이 바로 C절의 3박자가 살아 움직이는 모습이에요.

> 🌊 녹조 프로젝트 연결: 위 루프에 `train_loader`만 우리 드론 데이터로 갈아끼우면, 그게 곧 본 프로젝트의 학습 코드입니다. 정말로요. 골격은 이게 전부예요.

### 검증 루프 — 시험은 따로

학습한 모델이 **처음 보는 데이터**에서도 잘하는지 확인하려면 검증(validation)을 해요. 두 가지가 학습 루프와 다릅니다.

- `model.eval()`: 평가 모드. (드롭아웃 등 학습 전용 동작을 끔)
- `with torch.no_grad():`: 기울기 추적을 꺼서 메모리·속도를 아낌. 검증에선 가중치를 안 바꾸니 기울기가 필요 없거든요.

```python
model.eval()                                    # 평가 모드
val_loss = 0
with torch.no_grad():                           # 기울기 추적 OFF
    for image, mask in val_loader:
        image = image.to(device)
        mask  = mask.to(device).float()
        pred = model(image)
        val_loss += loss_fn(pred, mask).item()
print(f"val loss {val_loss / len(val_loader):.4f}")
```

> 실제 분할 프로젝트에선 loss만 보지 않고 **IoU / Dice** 같은 겹침 점수로 성능을 잽니다. 이 지표들의 의미는 → Ch.8에서 다뤘어요. 여기서는 "검증 루프에서 그런 점수를 추가로 계산한다"만 알면 됩니다.

---

## F. GPU·혼합정밀도·체크포인트

### 혼합정밀도(AMP) 한 스푼

기본적으로 텐서는 32비트 실수(float32)로 계산해요. 그런데 일부 계산을 16비트(float16)로 낮춰도 결과가 거의 같으면서 **속도가 빨라지고 GPU 메모리도 덜 씁니다.** 이걸 **혼합정밀도(AMP, Automatic Mixed Precision)** 라고 해요. PyTorch가 어느 부분을 16비트로 할지 알아서 정해주니, 우리는 두 줄만 추가하면 됩니다.

```python
from torch.cuda.amp import autocast, GradScaler
scaler = GradScaler()                           # 16비트 계산의 수치 안정성을 챙겨주는 도우미

for image, mask in train_loader:
    image, mask = image.to(device), mask.to(device).float()
    optimizer.zero_grad()
    with autocast():                            # 이 블록 안은 자동으로 적절히 16비트로
        pred = model(image)
        loss = loss_fn(pred, mask)
    scaler.scale(loss).backward()               # backward도 scaler를 거쳐서
    scaler.step(optimizer)
    scaler.update()
```

지금 당장 완벽히 이해 못 해도 괜찮아요. "메모리가 부족하거나 학습이 느릴 때 켜는 옵션" 정도로 알아두고, 위 패턴을 복붙해 쓰면 됩니다.

### 체크포인트 저장 / 로드 — state_dict

몇 시간 학습한 모델을 안 잃어버리려면 저장해야겠죠. PyTorch는 모델의 모든 가중치를 `state_dict`(파이썬 딕셔너리)로 꺼내 파일로 저장합니다.

```python
# 저장 — 가중치만 저장하는 게 표준 (가볍고 안전)
torch.save(model.state_dict(), "best_model.pth")

# 로드 — 모델 구조를 먼저 똑같이 만든 뒤, 가중치를 부어넣기
model.load_state_dict(torch.load("best_model.pth", map_location=device))
model.eval()                                    # 추론할 거면 평가 모드로
```

> 🌊 녹조 프로젝트 연결: 보통 검증 점수가 가장 좋았던 순간의 가중치를 `best_model.pth`로 저장해 둡니다. 발표 시연이나 새 드론 영상 추론은 이 파일을 불러와서 하면 돼요.

---

## G. 흔한 에러 3종과 디버깅 멘탈 모델

처음 PyTorch를 쓰면 누구나 빨간 에러를 잔뜩 만납니다. **이건 실력이 없어서가 아니라 정상적인 과정이에요.** 거의 모든 에러는 아래 셋 중 하나입니다.

| 에러 | 뜻 | 보통 원인 / 해결 |
|---|---|---|
| **shape mismatch** (`size mismatch`, `RuntimeError: ... must match`) | 두 텐서의 모양이 안 맞아 연산 불가 | `print(x.shape)`로 단계별 추적. 마스크 채널이 `(B,H,W)`인지 `(B,1,H,W)`인지 확인 |
| **CUDA out of memory** | GPU 메모리 부족 | `batch_size`를 줄이기, 이미지 크기 줄이기, AMP 켜기 |
| **device mismatch** (`Expected all tensors to be on the same device`) | 텐서/모델이 CPU·GPU에 흩어져 있음 | 모델과 모든 입력 텐서에 `.to(device)`를 빠짐없이 |

디버깅 멘탈 모델은 딱 두 가지예요.

1. **`print(x.shape)`는 친구다.** 데이터가 흐르는 각 단계에서 shape를 찍어보면 어디서 어긋났는지 거의 다 보입니다.
2. **에러 메시지를 그대로 검색하라.** 빨간 글씨의 마지막 줄을 복사해 구글이나 stackoverflow에 붙여넣으면 십중팔구 같은 고생을 한 사람의 답이 나와요.

> 솔직한 격려: 처음엔 에러 하나에 30분씩 쓰는 게 당연합니다. 그 검색하고 고치는 과정이 곧 실력으로 쌓여요. 에러를 무서워하지 말고, '모델이 나에게 말을 거는 거다'라고 생각하세요.

---

## ✅ 핵심 요약

- **PyTorch**는 GPU 연산·자동미분·층 조립을 파이썬답게 제공하는 딥러닝 표준 도구다.
- **텐서**는 NumPy 배열 + GPU + autograd. `.to(device)`로 GPU에 올리고, `shape`(특히 `(B,C,H,W)`)를 항상 의식한다.
- **autograd 3박자** = `optimizer.zero_grad()` → `loss.backward()` → `optimizer.step()`. 이게 Ch.4 경사하강의 실제 구현이다.
- **Dataset**(`__len__`, `__getitem__`으로 이미지+마스크 반환) + **DataLoader**(배치·셔플)로 데이터를 모델에 떠먹인다.
- 모델은 `nn.Module`을 상속해 만들고, U-Net은 `smp.Unet(encoder_name="resnet34", encoder_weights="imagenet", classes=1)` 한 줄로 만든다.
- **학습 루프**는 `for epoch → for batch → zero_grad/forward/loss/backward/step`. 검증은 `model.eval()` + `torch.no_grad()`.
- **AMP**(`autocast`, `GradScaler`)로 빠르고 가볍게, 가중치는 `state_dict`로 저장/로드한다.
- 흔한 에러는 shape mismatch / CUDA OOM / device mismatch 셋. `print(shape)`와 에러 검색이 곧 실력이다.

## 🧠 셀프 체크

**Q1.** 학습 루프에서 `optimizer.zero_grad()`를 빼먹으면 무슨 일이 생길까요? 왜 매 배치마다 호출해야 하나요?

<details><summary>정답 보기</summary>

기울기가 **이전 배치의 것과 계속 누적(덧셈)** 됩니다. PyTorch는 `backward()`를 부를 때마다 기존 `.grad`에 기울기를 더하는 방식이라, 청소를 안 하면 엉뚱하게 부풀려진 기울기로 가중치를 갱신해 학습이 망가져요. 그래서 매 배치 맨 앞에서 `zero_grad()`로 기울기를 0으로 비워줍니다.
</details>

**Q2.** 검증 루프에서 `model.eval()`과 `with torch.no_grad():`를 쓰는 이유를 각각 한 문장으로 설명해 보세요.

<details><summary>정답 보기</summary>

`model.eval()`은 드롭아웃·배치정규화처럼 학습 때와 추론 때 동작이 달라지는 층을 **추론(평가) 모드**로 바꿔 일관된 예측을 하게 합니다. `with torch.no_grad():`는 검증에선 가중치를 갱신하지 않으므로 **기울기 추적을 꺼서** 메모리와 속도를 아낍니다.
</details>

**Q3.** "`Expected all tensors to be on the same device`" 에러가 떴습니다. 무엇이 원인이고 어떻게 고칠까요?

<details><summary>정답 보기</summary>

**디바이스 불일치**입니다. 모델은 GPU(`cuda`)에 있는데 입력 이미지/마스크 텐서는 CPU에 있거나, 그 반대일 때 납니다. 모델(`model.to(device)`)과 **모든 입력 텐서**(`image.to(device)`, `mask.to(device)`)를 같은 `device`로 빠짐없이 옮기면 해결돼요.
</details>

## 📚 더 깊이 보기

- **PyTorch 공식 60분 튜토리얼 (Deep Learning with PyTorch: A 60 Minute Blitz)** — https://pytorch.org/tutorials/beginner/deep_learning_60min_blitz.html — 텐서·autograd·학습 루프를 공식 문서로 빠르게 한 바퀴 도는 데 최고의 입문서.
- **segmentation-models-pytorch 공식 문서** — https://smp.readthedocs.io/ — 우리가 쓸 `smp.Unet`의 인코더·옵션을 정확히 확인할 수 있는 1차 자료.
- **PyTorch AMP(혼합정밀도) 레시피** — https://pytorch.org/tutorials/recipes/recipes/amp_recipe.html — F절의 AMP를 더 자세히 보고 싶을 때, 복붙 가능한 공식 예제 포함.
- **CS231n: Convolutional Neural Networks for Visual Recognition** — https://cs231n.github.io/ — 텐서·역전파의 '왜'를 직관과 그림으로 탄탄히 잡아주는 무료 강의 노트(영문).
