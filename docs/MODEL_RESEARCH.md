# 모델 아키텍처 리서치 — 5밴드 녹조 이진 세그멘테이션

> "U-Net이 최선인가?"에 대한 문헌 기반 조사 (2026-07). 결론: **채널(스펙트럴)
> 어텐션을 얹은 U-Net**이 지금 조건의 최선. 순수 트랜스포머는 아직 비권장.
> 설계 반영: [`DESIGN.md`](DESIGN.md) §4·§11.

## 우리 조건 (모델 선택을 거의 결정함)

- **데이터 소량 + RGB 사전학습 못 씀** (5밴드라 ImageNet 가중치 무용)
- **신호가 스펙트럴 주도** (녹조는 밴드 관계에 있음, 공간은 덩어리 뭉치기·잡음 제거용)
- **경계는 학습 제외(ignore)** → 미세 경계 정밀도 덜 중요
- **약지도 라벨** (NDCI 임계 + 사람 보정) → 과한 용량은 잡음까지 암기

## 조사 결과 요약

### 1) U-Net은 소량 데이터의 표준 강자
U-Net은 애초에 **소량 데이터 + 증강**용으로 설계됐고(의료영상 출발), 원격탐사 물/식생 분할의
표준 베이스라인이다. DeepLabV3+ 개선판이 mIoU를 조금 앞서는 경우가 있으나 **차이가 미미**하고
속도는 U-Net이 빠르다.

### 2) 순수 트랜스포머는 데이터가 많아야 이긴다
SegFormer·Swin 등은 강력하지만 **데이터 의존적**이다. 의료·소데이터 벤치마크에서 원본 SegFormer는
수정 없이는 U-Net에 밀렸고, 농업 다중분광에서도 클래스별로 U-Net과 우열이 갈렸다. 사전학습 없이
5밴드 소량으로 학습하면 과적합 위험이 크다.

### 3) 가장 근접한 논문 — UAV 다중분광 남조류 탐지 (Sensors 2022)
*개선 트랜스포머*(특징강화 conv 모듈 + 영역보정 모듈)로 **85~89%** 달성. 비교군 FCN 64%, SegNet 67%.
핵심 두 가지:
- 입력에 **식생지수(NDVIsqrt)를 넣음** — 우리는 "수식 안 넣고 5밴드만" 방침이라 다름
- **어텐션 + 경계보정**이 반사·그림자 잡음에 강했음

→ **시사점**: 어텐션이 반사/그림자/잡음 억제에 실효가 있었다. 우리는 수식을 입력에 넣는 대신
**채널 어텐션으로 모델이 밴드 조합을 스스로 학습**하게 하면, 5밴드 순수 입력으로 같은 효과를 노린다.
이게 "5밴드를 녹조와 정확히 연관 짓는다"는 요구에 정확히 대응한다.

### 4) 현대적 절충 = U-Net + 어텐션/효율화
Attention U-Net, U-Net++, UNeXt, EfficientSeg, U-Net+self-attention 등 **U-Net 골격에 현대 부품을
더한 계열**이 소량 데이터에서 경쟁력이 높다.

## 권장 아키텍처

- **베이스**: U-Net 인코더-디코더(CNN). 사전학습 불필요, 소량 데이터에 강함.
- **스펙트럴 강조**: 입력/인코더에 **채널 어텐션(SE 또는 CBAM)** → 5밴드 간 가중을 데이터로 학습.
- **깊이는 얕게**: 약지도 라벨이라 용량은 라벨 품질에 맞춰 절제.
- **손실**: BCE + Dice, ignore 제외.
- **증강**: 기하(뒤집기·90°)만. **밝기·대비·색 지터 금지** — 분광 정보가 곧 신호.

**업그레이드 사다리**: 채널어텐션 U-Net → U-Net++/Attention U-Net → 스펙트럴-공간 2분기 →
(데이터 크게 늘면) SegFormer-B0 / Swin-UNet 또는 자가지도 사전학습.

**지금 안 할 것**: 순수 SegFormer/Swin(과적합), 컬러 증강, 초대형 백본.

## 결론표

| 항목 | 결론 |
|---|---|
| U-Net 최선인가 | 베이스로는 맞음. **채널 어텐션 추가**가 핵심 |
| 순수 트랜스포머 | 지금 데이터로는 비권장 (데이터 늘면 재검토) |
| 밴드↔녹조 학습 | **채널(스펙트럴) 어텐션**이 직접 해결 |
| 증강 | 기하 변환만, 색/밝기 금지 |

## 출처

- Cyanobacterial-Bloom Detection, Multispectral + improved Transformer (Sensors 2022) — https://pmc.ncbi.nlm.nih.gov/articles/PMC9228740/
- Floating Algae Blooms, Swin Transformer, PlanetScope (Remote Sensing 2024) — https://www.mdpi.com/2072-4292/16/20/3791
- Chlorophyll-a from UAV multispectral + ML (Drones 2023) — https://www.mdpi.com/2504-446X/7/1/2
- Improved DeepLabv3+ vs U-Net for RS segmentation (Complex & Intelligent Systems 2023) — https://link.springer.com/article/10.1007/s40747-023-01304-z
- SegFormer (arXiv 2105.15203) — https://arxiv.org/abs/2105.15203
- Can SegFormer beat U-Net on limited medical data? (2023) — https://link.springer.com/chapter/10.1007/978-3-031-48593-0_8
- UNeXt: efficient U-Net variant for RS (PMC 2024) — https://pmc.ncbi.nlm.nih.gov/articles/PMC11510939/
