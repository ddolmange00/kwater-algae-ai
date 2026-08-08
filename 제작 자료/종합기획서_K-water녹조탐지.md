# K-water 드론 녹조 탐지 AI — 종합 기획서 & 자료 마스터

> **팀 공유용 단일 기준 문서(Single Source of Truth)** · 
> 무인 드론 다중분광 영상 → Chl-a 녹조 분포도 AI 서비스 개발 (2026 공공기관 AI 챌린지, K-water)
> 함께 볼 것: `CLAUDE.md`(메인 지침) · `녹조탐지_CV_사전준비_종합가이드.md`(도메인 본문) · `프로젝트_방향제시_지도교수.md` · `주차별_실행계획.md` · `CV학습참고서/`
>
> **이 문서의 역할**: 위 문서들의 핵심 + **2026-06-28 신규 리서치로 검증한 논문·코드·데이터·도구 링크**를 한 곳에 집약. "무엇을 왜 하고, 어떤 자료를 어디서 가져오는가"를 팀원 누구나 이 문서 하나로 파악하도록 만든 자료입니다.

---

## 📑 목차

1. [한 장 요약 (Executive Summary)](#1-한-장-요약)
2. [문제 정의 — 3개 트랙(A/B/C)](#2-문제-정의)
3. [도메인 근거 — 대청호 녹조 & 조류경보 최신 제도](#3-도메인-근거)
4. [표준 분석 파이프라인 & 기술 스택](#4-파이프라인과-기술-스택)
5. [선행연구 라이브러리 (검증된 논문 30+)](#5-선행연구-라이브러리)
6. [오픈소스 코드·모델·도구 (GitHub 30+)](#6-오픈소스-코드도구)
7. [데이터셋 & 공공데이터 소스](#7-데이터셋과-공공데이터)
8. [과업② 오탐 스크리닝 — 구현 설계](#8-오탐-스크리닝-설계)
9. [과업③ PoC 데모 — 구현 설계](#9-poc-데모-설계)
10. [10주 로드맵 · 역할분담 · 성공기준](#10-로드맵과-역할)
11. [리스크 관리](#11-리스크-관리)
12. [부록 — 마스터 링크 모음](#12-부록-마스터-링크)

---

## 1. 한 장 요약

| 항목        | 내용                                                                                 |
| --------- | ---------------------------------------------------------------------------------- |
| **과제**    | 무인 드론 영상을 활용한 녹조 탐지 AI 서비스 개발                                                      |
| **대상 수역** | 대청댐(대청호) — 문의·추동·회남 수역 / 금강 서화천(유입부)                                               |
| **센서**    | MicaSense 5밴드 멀티스펙트럴 (`1=Blue 2=Green 3=Red 4=RedEdge 717nm 5=NIR 840nm`, 반사율 0~1) |
| **데이터**   | 다중분광 정사영상 2개년(2022~2023, 연 34~42GB, 총 ~76GB) + Chl-a 점(point) 실측 xlsx(월 1회·상/중/하층)            |
| **기간**    | 10주 (6/25 OT → 7/13~16 1차발표 → 8/14 중간발표 → 8/29 PoC → 9월 초 챌린지)                     |
| **상금**    | 최우수 200 / 우수 100 / 장려 40만 원                                                        |

**프로젝트 한 문장:**
> 대청호 다중분광 드론영상에서 빛반사 같은 오탐을 자동으로 걸러내고(B), 검증된 분광지수(NDCI)와 딥러닝으로 Chl-a 녹조 분포도를 시계열로 그려내(A), K-water의 상시·무인 녹조 감시로 이어지는 PoC를 만든다.

**핵심 전략 3줄:**
1. **A(Chl-a 회귀)를 백본**으로 신뢰도 확보 → **B(녹조 분할)로 CV 역량** → **C(오탐 스크리닝)로 차별화**. 우선순위 **A ≥ C > B**.
2. 모든 트랙 **베이스라인 먼저**(분광지수·규칙 기반) → 점진적 딥러닝 개선. 처음부터 SOTA 금지.
3. **점(실측)–면(영상) 결합**과 **동시성(촬영일↔측정일)**이 프로젝트의 생사. 2주차에 매칭표부터 만든다.

---

## 2. 문제 정의

요약서 개발내용 ①②는 **별개의 두 산출물**이며, 여기에 분할(CV 임팩트) 트랙을 더해 3트랙으로 운영한다.

| 트랙                             | 내용                                        | 정답(라벨)                  | 본질           | 평가지표                         |
| ------------------------------ | ----------------------------------------- | ----------------------- | ------------ | ---------------------------- |
| **🅰️ Chl-a 회귀 맵핑** (간판·가장 견고) | 분광지수/밴드 → Chl-a 농도(µg/L) 픽셀맵, 점 실측으로 검·보증 | **있음**(xlsx)            | 픽셀 단위 **회귀** | **R² · RMSE**                |
| **🅱️ 녹조 의미분할** (CV 역량)        | 픽셀별 녹조/물/기타 마스크                           | **없음→생성**(NDCI 약지도+SAM) | 의미분할         | **IoU · Recall · Precision** |
| **🅲 오탐 스크리닝** (과제②·차별화)       | sun glint·그림자·불량프레임 자동 판별                 | 규칙→라벨                   | 이상탐지/품질분류    | **검출 Precision/Recall**      |

**A·B·C는 경쟁이 아니라 협력.** B/C가 입력을 깨끗이 만들면 A의 Chl-a 추정이 정확해진다. 발표 스토리: *"스크리닝(C)으로 깨끗하게 거른 영상에서 분할(B)로 영역을 잡고, 회귀(A)로 Chl-a 분포도를 시계열로 그린다."* → 하나의 파이프라인으로 엮는 것이 우리의 차별화.

> ⚠️ **지표 불일치 경고(반드시 발표에 명시)**: 조류경보 **법정 기준 = 유해남조류 세포수(cells/mL)**, 드론·위성 추정 = **클로로필-a(µg/L)**. 둘은 종 구성에 따라 환산이 달라 직접 비교 불가. "우리가 추정하는 값이 무엇이고 경보 기준과 어떻게 연결되는가"를 명확히 정의.

---

## 3. 도메인 근거

> EDA·1차 발표 서론에 바로 인용. (출처는 [부록](#12-부록-마스터-링크) 참조)

### 3-1. 대청호 녹조 현황 (검증된 사실)

- 대청호는 **충청권 핵심 상수원**. 금강유역환경청이 **문의·추동·회남 3개 수역**에 조류경보제 운영(문의=청남대 인근, 추동=대전 취수원, 회남=보은 방향).
- **2024·2025년 연속으로 세 수역 모두 '경계' 단계까지 발령** — 상시·반복 발생 수역. 주로 **8~9월 늦여름~초가을** 집중.
  - 2024: 8/1 문의 '관심' → 8/16 문의·회남 '경계' → 9/18 추동 '경계'.
  - 2025: 8/14 문의·회남 '경계'(세포수 2주 연속 초과) → 9/18 추동 '경계'.
- 녹조 주범은 **남세균(cyanobacteria)**. 대청호 최우점종은 **마이크로시스티스(Microcystis)** (2020년 분석 39.3%).
- 부영양화 핵심 원인 = 유역 유입 **인(P)·질소(N)**. **서화천 등 유입부 비점오염**이 직결 → 금강청이 상류 하수처리장 총인(T-P) 방류기준을 OECD 부영양화 기준 **0.035 mg/L**로 강화.

### 3-2. 조류경보제 최신 제도 (2024~2025 대개편) ★발표 핵심

**상수원 구간 세포수 기준 (유해남조류 cells/mL, 2주 연속 초과 시 발령):**

| 단계 | 세포수 |
|---|---|
| 관심 | 1,000 이상 |
| 경계 | 10,000 이상 |
| 조류대발생 | 1,000,000 이상 |

- **친수활동(레저) 구간(2단계):** 관심 20,000 / 경계 100,000 cells/mL.
- **2024년 핵심 개선**: 1998년 이후 세포수 단일 지표 → **마이크로시스틴(독소) 기준 병행**. '경계'는 *세포수 10,000 cells/mL **또는** 마이크로시스틴 10 µg/L* 중 하나 충족 시. 상수원 28개 측정지점에 독소 기준 추가.
- 2025년 물환경보전법 개정으로 마이크로시스틴이 정식 발령 항목에 포함(상수원 10 µg/L, 친수활동 20 µg/L).

### 3-3. 3계층 원격 감시 — 우리 프로젝트의 자리

> **위성(Sentinel-2, 5일 주기·20m 해상도) — 드론(국지·고해상·고빈도) — 현장 채수(법정 정답)**.
> Sentinel-2의 20m 해상도 한계를 **드론 cm급이 보완**하는 빈틈이 우리 과제의 포지션. 국립환경과학원도 위성·항공·드론 광학센서로 녹조 원격 감시 중이며, 우리는 그 사이의 **국지·정밀 면(面) 데이터**를 만든다.

- K-water 대청댐지사: **녹조제거선 5대** 등 물리적 제거 + AI 수질예측 운영 중 → 우리 드론 AI는 **감시·조기탐지 레이어**로 결합 가능.
- 부영양화 관련: 마이크로시스티스는 군체-세포수 상관이 **r²=0.76으로 낮아** 세포수 추정이 본질적으로 어렵다 → 클로로필-a 면 추정의 의의를 뒷받침.

---

## 4. 파이프라인과 기술 스택

### 4-1. 표준 분석 파이프라인

```
① 반사율 원본 (All.tif, 5밴드 0~1)
   ↓
② 수체 분리   NDWI = (Green − NIR)/(Green + NIR)        → ndwi_b.tif
   ↓  (boundary.tif 하천 경계로 분석 범위 제한)
③ 녹조 지수   NDCI = (RedEdge − Red)/(RedEdge + Red)     → greenalgae.tif
   ↓  (+ Chl-a 회귀: NDCI → Chl-a 농도, 점 실측으로 적합)
④ 결과 표출   legend.tif/png, colorbar.png, 면적·등급
```

**진행 순서(철칙): 비학습 baseline(NDWI 물마스킹 + NDCI 임계값/회귀) → 딥러닝(U-Net 분할 → 픽셀 회귀) → 하이브리드.**

> NDCI 정의 주의: 원논문(Mishra 2012, 위성)은 `(R₇₀₈−R₆₆₅)/(R₇₀₈+R₆₆₅)`. 우리 MicaSense는 RedEdge=717nm라 파장이 약간 다름 → **변환식은 반드시 현장 Chl-a 실측으로 재보정**(문헌 계수 그대로 쓰지 말 것).

### 4-2. 스타터 스택

- **환경**: Python 3.11~3.12 + **conda**(rasterio/GDAL/geopandas 많아 권장) + Git/GitHub.
- **딥러닝**: PyTorch + **segmentation-models-pytorch(smp v0.5)** + **Albumentations(v2, MIT판)** + OpenCV + NumPy/Pandas.
- **지리**: **rasterio(v1.5, BSD)** + geopandas + shapely. 시각화: matplotlib + folium/leafmap.
- **첫 베이스라인**: `smp.Unet(encoder_name="resnet34", encoder_weights="imagenet", in_channels=5, classes=1)`.
- **손실**: `DiceLoss(mode='binary') + FocalLoss(gamma=2.0)` 직접 합산(클래스 불균형). FN(녹조 놓침) 억제엔 Tversky `alpha=0.3, beta=0.7`.
- **평가**: torchmetrics `binary_jaccard_index`(IoU)·`recall`·`precision`·`f1`(=Dice). **pixel accuracy 금지**(녹조 2%면 전부 배경 예측해도 98%).
- **실험관리**: **Weights & Biases(W&B)**. 데이터는 Git에 넣지 않음(Drive/DVC). API는 추측 말고 **context7**로 최신 문서 조회.
- **GPU**: Kaggle Notebooks(주 30h, P100/T4) 1순위, Colab 보조. AMP + 512px 패치로 절약.

### 4-3. 반드시 피할 함정

1. **데이터 누수** → 인접 타일이 train/test에 섞이면 성능 **28~40% 과대평가**. 타일마다 **장면ID(`대청_2024-07`)** 부여 → `StratifiedGroupKFold`/`GroupShuffleSplit`. random split 절대 금지.
2. **타일링** → 정사영상 수만×수만 픽셀 → **512px 타일**. 추론 시 **overlap(50%)+가중 블렌딩**(코사인/가우시안)으로 격자 아티팩트 제거.
3. **수면 반사(glint) 오탐** → glint 장면을 학습데이터에 포함 + **물 마스킹 먼저**(NDWI/경계).
4. **마스크 리샘플링은 항상 nearest**(INTER_NEAREST). 라벨에 보간 금지.
5. **지표 불일치**(세포수 vs Chl-a) → 무엇을 추정하는지 명확히.

---

## 5. 선행연구 라이브러리

> 2026-06-28 웹 검증 완료. 형식: **제목 / 저자(연도) · 저널 / 핵심결과 / 링크**.

### ⭐ 우리 프로젝트 직접 TOP 5

1. **하천 녹조 모니터링을 위한 드론 다중분광영상의 분광지수 적용성 평가** / 최은영 외(2021) · 대한원격탐사학회지 37(3), 419–430 / **국내 하천+드론+다중분광, NDCI·3BM이 Chl-a 추정 R²=0.86, RMSE=7.5로 최고**. NDVI는 수면 부적합. → 우리와 거의 동일 세팅, baseline 정당화 1순위. KCI: `ART002729793` / [ScienceON](https://scienceon.kisti.re.kr/srch/selectPORSrchArticle.do?cn=JAKO202119465008022&dbt=NART)
2. **NDCI 원논문** — Normalized Difference Chlorophyll Index / Mishra & Mishra(2012) · Remote Sensing of Environment 117, 394–406 / NDCI=(R₇₀₈−R₆₆₅)/(R₇₀₈+R₆₆₅), MERIS 검증 R²=0.9. → NDCI 정의·이론 출처. [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0034425711003737)
3. **Sun-glint 보정 5기법 비교 (MicaSense RedEdge-MX, 내륙수)** / Drones 7(9):546 (2023) / **우리와 동일 센서**, Hedley 평균편차 최소(0.65m), Goodman 상관 0.92. → 과업② glint 직접 방법론. [MDPI](https://www.mdpi.com/2504-446X/7/9/546)
4. **U-shaped DL networks for algal bloom detection (Sentinel-2)** / J. Environmental Management(2025) + **Chaohu Lake DL** Sustainability 15(5):4545 (2023, **지수 0.573→딥러닝 0.869**) / → "지수 대비 딥러닝 우위" 정량 근거, 중간발표 비교논리. [JEM](https://www.sciencedirect.com/science/article/abs/pii/S0301479725011284) · [Chaohu](https://www.mdpi.com/2071-1050/15/5/4545)
5. **MicaSense UAV + 앙상블 ML 저수지 Chl-a (R²=0.867, RMSE=6.72 µg/L)** / Remote Sensing Applications(2026) / → 점-면 회귀 최신 고성능 사례, 성능 목표치·피처 설계 참고. [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S2352938526000406)

### UAV/드론 다중분광 Chl-a (2019~2025)

- **Water Chl-a via UAV multispectral + ML** / Drones 7(1):2 (2023) / DJI P4M 5밴드, red-edge·NDCI 핵심 특징 / [MDPI](https://www.mdpi.com/2504-446X/7/1/2)
- **UAV-based Chl-a in inland waters: systematic review** / Geocarto International(2025) / 부영양수 R²=0.79–0.98 / [T&F](https://www.tandfonline.com/doi/full/10.1080/10106049.2025.2452246)
- **Multispectral vs Hyperspectral UAV for HAB** / Drones 7(7):410 (2023) / 다중분광으로도 실용적 탐지 / [MDPI](https://www.mdpi.com/2504-446X/7/7/410)
- **Cyanobacterial bloom monitoring with UAVs + spectral indices** / Heliyon(2023, PMC10208818) / [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC10208818/)
- **Chl-a & Turbidity from UAV imagery** / ISPRS Archives XLVIII-2-W11-2025 / [PDF](https://isprs-archives.copernicus.org/articles/XLVIII-2-W11-2025/263/2025/isprs-archives-XLVIII-2-W11-2025-263-2025.pdf)

### 위성(Sentinel-2) 내륙수 Chl-a / 남조류 + 지수 이론

- **3-band model for turbid inland waters** / RSE(2013, Gitelson 계열) / red·red-edge·NIR 3밴드 — 최은영 3BM 이론근거 / [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0034425713001715)
- **Three-band model (이론 기반)** / Gitelson et al.(2006) · GRL / [Wiley](https://agupubs.onlinelibrary.wiley.com/doi/10.1029/2006GL026457)
- **Sentinel-2 Chl-a monitoring: validation review** / Int. J. Remote Sensing(2026) / [T&F](https://www.tandfonline.com/doi/full/10.1080/01431161.2026.2637851)
- **Expanding S2 Chl-a across US Lakes** / PMC11235139(2024) / **MCI가 NDCI보다 약간 우수** / [PMC](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11235139/)
- **Cyanobacteria detection with CyFi** / SciPy Proceedings(2024) / [링크](https://proceedings.scipy.org/articles/PDHK7238)

### 딥러닝 수질·HAB 분할/회귀 (2021~2025)

- **Algal bloom from GOCI via U-Net (10년 시계열)** / J. Env. Management(2022) / [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0301479722015390)
- **Chl-a retrieval from S2 via CNN regression** / (2021) / 픽셀 회귀 딥러닝판 / [ResearchGate](https://www.researchgate.net/publication/350885921)
- **Chl-a in lakes via S1+S2 deep learning (한국 호수)** / Water 17(11):1718 (2025) / **R²=0.7992, RMSE=10.33** / [MDPI](https://doi.org/10.3390/w17111718)
- **Cyanobacterial-bloom detection: multispectral + deep learning** / PMC9228740(2022) / 반사·그림자 복잡장면 **정확도 >85%** / [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC9228740/)
- **Drone-borne cyanobacteria DL (clique feature)** / Sci. Total Environment(2023) / 드론 탑재 / [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0048969723081706)
- **Super-resolution for inland HAB monitoring** / GIScience & RS(2023) / [T&F](https://www.tandfonline.com/doi/full/10.1080/15481603.2023.2249753)

### 국내 — 대청호/낙동강/금강 + 부유물(확장)

- **Chl-a in Nakdong River via RapidEye** / 최은영 외(2011) · 대한원격탐사학회지 27(5) / red-edge 3밴드 R²=0.73 — **최은영 2021의 직접 선행, 동일 저자 계보** / [KoreaScience](https://koreascience.or.kr/article/JAKO201109649105342.page)
- **Sentinel-2/RapidEye Red Edge로 담수 Chl-a 추정** / 국토지리학회지 / 상관 0.934 / [DBpia](https://www.dbpia.co.kr/journal/articleDetail?nodeId=NODE11117202)
- **Green Algae Detection in Nakdong (NDVI·FAI·IGAG)** / 대한원격탐사학회지(2021) / [KoreaScience](https://koreascience.kr/article/JAKO202119465003021.page)
- **녹조 면단위 관측 + ML 신규댐 저수지** / geodata.kr(2023) / [PDF](https://www.geodata.kr/upload/pdf/GD-2023-0021.pdf)
- **한국 하천 TSS 딥러닝 맵핑(부유물=확장비전)** / GIScience & RS(2024) / [T&F](https://www.tandfonline.com/doi/full/10.1080/15481603.2024.2393489)

### Sun glint 보정 (이론 + UAV)

- **Hedley 원논문** — NIR로 glint 제거 / Hedley·Harborne·Mumby(2005) · IJRS 26(10) / 가장 널리 쓰임, 우리 NIR(840nm)로 즉시 적용 / [T&F](https://www.tandfonline.com/doi/abs/10.1080/01431160500034086)
- **Eliminating Glint in UAV Multispectral Water-Leaving Radiance** / Remote Sensing 17(6):996 (2025) / [MDPI](https://www.mdpi.com/2072-4292/17/6/996)
- **SUGAR — robust UAV sun glint correction** / Env. Monitoring & Assessment(2025) / [Springer](https://link.springer.com/article/10.1007/s10661-025-13702-6)
- **DL to detect & classify sun glint (aerial)** / ISPRS J. P&RS(2021) / **과업② 오탐 스크리닝 직결** / [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0924271621002367)
- **U-Net glint/그림자 보정, MicaSense 5밴드 동일** / arXiv 2025 / 128px 패치, 116쌍 소량, RMSE 0.031 / [arXiv](https://arxiv.org/html/2509.08949)

---

## 6. 오픈소스 코드·도구

> ⚠️ **전제**: 공개 HAB·수체 레포는 대부분 **위성(SWIR 포함) 기반** → 우리 MicaSense 5밴드(SWIR 없음)와 밴드가 달라 **사전학습 모델 직접 추론은 어렵고 코드·파이프라인 참고**가 현실적. 라이선스 **GPL/AGPL/NC**는 챌린지 제출물 배포 시 주의.

### ⭐ 당장 클론해서 베이스라인 돌릴 TOP 5

| # | 레포 | 라이선스 | 활용 |
|---|---|---|---|
| 1 | **[segmentation-models-pytorch](https://github.com/qubvel-org/segmentation_models.pytorch)** | MIT | `smp.Unet(resnet34, in_channels=5, classes=1)` 베이스라인. 가장 먼저 |
| 2 | **[rasterio](https://github.com/rasterio/rasterio)** + **[awesome-spectral-indices](https://github.com/awesome-spectral-indices/awesome-spectral-indices)** | BSD/MIT | All.tif 타일링 + NDWI/NDCI 비학습 baseline |
| 3 | **[SUGAR](https://github.com/pakhuiying/SUGAR)** | MIT | **MicaSense·반사율 0~1 그대로 맞는 glint 보정 노트북**. 과업② 즉시 시험 |
| 4 | **[AqUavplant-Dataset](https://github.com/aia39/AqUavplant-Dataset)** | CC BY 4.0 | 드론+수면식생 PyTorch 벤치마크 → U-Net 학습루프/로더 템플릿 |
| 5 | **[Multichannel-pixelwise-regression-u-nets](https://github.com/stfxecutables/Multichannel-input-pixelwise-regression-u-nets)** | Apache-2.0 | 점-면 결합 회귀(Chl-a 연속값 맵) PyTorch 레퍼런스 |

### 수체 분할

- **[WatNet](https://github.com/xinluo2018/WatNet)** (라이선스 없음·주의) — DeepLabv3+ 수체마스킹(S2 6밴드), NDWI 대비 딥러닝 참고.
- **[DeepWaterMap](https://github.com/isikdogan/deepwatermap)** (라이선스 없음) — 구름·그림자 vs 물 구분 = glint 스크리닝 설계 참고.
- **[Waterbody-Detection-Via-Deep-Learning](https://github.com/JoshuaBillson/Waterbody-Detection-Via-Deep-Learning)** (MIT) — 라이선스 안전한 소규모 재현.
- **[S1S2-Water](https://github.com/MWieland/s1s2_water)** — 글로벌 수체 분할 벤치마크.

### 녹조/HAB 탐지

- **[CyFi](https://github.com/drivendataorg/cyfi)** (MIT) — `pip install cyfi`, S2→세포수 LightGBM. 점-면 회귀 GBDT 벤치마킹.
- **[tick-tick-bloom](https://github.com/drivendataorg/tick-tick-bloom)** (MIT) — NASA 챌린지 우승 3팀 코드. **단순 LightGBM이 딥러닝 이김**, 데이터누수 방지 노하우.
- **[waterquality (R)](https://github.com/RAJohansen/waterquality)** (MIT) — NDCI·Chl-a 40개 알고리즘 + 교차검증 회귀. **NDCI→Chl-a 회귀식의 직접 레퍼런스**.
- **[HarmfulAlgalBloomDetection](https://github.com/IoannisNasios/HarmfulAlgalBloomDetection)** (라이선스 없음) — 다중분광+보조데이터 융합 아이디어.

### 드론/항공 분할 데이터+코드

- **[LoveDA](https://github.com/Junjue-Wang/LoveDA)** (CC BY-NC-SA) — water 포함 7클래스, MMSeg/TorchGeo 내장, 도메인적응 참고.
- **[ATLANTIS](https://github.com/smhassanerfani/atlantis)** — **dam/reservoir/river 56클래스** + AQUANet 가중치. 대상도메인 일치 전이학습 소스.
- **[FloodNet](https://github.com/BinaLab/FloodNet-Challenge-EARTHVISION2021)** (CC BY-SA) — UAV 10클래스 극불균형 water 분할.
- **[Semantic Drone Dataset (TU Graz)](https://ivc.tugraz.at/research-project/semantic-drone-dataset/)** — 24MP 항공, 512px 타일링 실습.
- **[GeoSeg/UNetFormer](https://github.com/WangLibo1995/GeoSeg)** (GPL-3.0·전염주의) — U-Net 이후 비교군 학습 코드.

### 핵심 라이브러리

- **[Albumentations](https://github.com/albumentations-team/albumentations)** (MIT) — 5밴드+마스크 동기 증강. ⚠️ **AlbumentationsX는 AGPL** 주의.
- **[spyndex](https://github.com/awesome-spectral-indices/spyndex)** (MIT) — 표준 지수 numpy 계산, 밴드매핑 실수 방지.

### Glint 제거 + 파운데이션 모델

- **[GeoscienceAustralia/sun-glint-correction](https://github.com/GeoscienceAustralia/sun-glint-correction)** (Apache) — Cox-Munk/Hedley/NIR차감 3방법, SUGAR와 비교 baseline.
- **[ACOLITE](https://github.com/acolite/acolite)** (GPL) — 대기보정+glint(위성), Sentinel-2 대청호 처리·검증용.
- **[DOFA](https://github.com/zhu-xlab/DOFA)** (MIT) — **임의 밴드 수** 하이퍼네트워크 → 5밴드 전이학습 1순위 후보.
- **[Clay](https://github.com/Clay-foundation/model)** (Apache) — Earth 파운데이션 임베딩, few-shot 헤드. 라이선스 자유.
- **[Prithvi-EO-2.0](https://github.com/NASA-IMPACT/Prithvi-EO-2.0)** (MIT) — IBM-NASA HLS 사전학습, TerraTorch 파인튜닝.

### 점-면 회귀 + Sentinel-2 NDCI / GEE

- **[Cyanobacteria Chl-a NDCI (Sentinel Hub)](https://custom-scripts.sentinel-hub.com/sentinel-2/cyanobacteria_chla_ndci_l1c/)** — `Chl-a=826.57·NDCI³−176.43·NDCI²+19·NDCI+4.071` 변환식(재보정 전제).
- **[AmirhosseinAhrari/GoogleEarthEngine](https://github.com/AmirhosseinAhrari/GoogleEarthEngine)** — Python(xee), NDWI 물마스킹+구름제거+월별합성+시계열.
- **[SERVIR/water-quality-gee](https://github.com/SERVIR/water-quality-gee)** (MIT) — NASA SERVIR 기관급 수질 GEE 스크립트.

### 라벨링 인프라

- **[X-AnyLabeling](https://github.com/CVHub520/X-AnyLabeling)** (GPL) — 로컬앱, **SAM 1/2/3 내장**, 클릭 라벨링. 비용0·외부공개 없음.
- **[CVAT 셀프호스팅](https://github.com/cvat-ai/cvat)** (MIT) — 도커, 팀 협업·교차검수.
- ⚠️ **Roboflow** — 무료는 데이터 공개 강제 → K-water 공공데이터와 충돌, 비공개 월$249+.
- **추천 워크플로**: X-AnyLabeling(SAM2 빠른 초안) → CVAT(교차검수). **다중밴드 주의**: 5밴드 그대로 넣지 말고 **라벨링용 RGB합성 PNG + NDCI 강조본**을 따로 생성, NDWI 물마스크 안에서만 라벨링, 마스크는 단일채널 PNG.

---

## 7. 데이터셋과 공공데이터

### ⭐ 지금 당장 받을 수 있는 데이터 TOP 5

| # | 소스 | 접근 | 무엇 |
|---|---|---|---|
| 1 | **[AI Hub 「상수원-취수원 통합 수질 및 녹조 데이터」](https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=71352)** | 회원가입→승인→API | **드론 5밴드+초분광 TIFF + Chl-a·조류개체수 라벨**. **우리 센서와 동일 구성** → 보조 학습데이터 1순위. **오늘 신청 권장** |
| 2 | **[공공데이터포털 조류경보제 OpenAPI(15126738)](https://www.data.go.kr/data/15126738/openapi.do)** | 인증키 발급(무료) | 대청호 문의/추동/회남 **클로로필a·남조류 세포수·우점종 시계열을 코드로** 자동수집. 점-면 회귀 라벨 보강 |
| 3 | **Sentinel-2 via Google Earth Engine** (`COPERNICUS/S2_SR_HARMONIZED`) | GEE 계정(무료) | 대청호 NDCI 시계열 즉시. 드론 오기 전 계절성 EDA·baseline |
| 4 | **[Kaggle Satellite Images of Water Bodies](https://www.kaggle.com/datasets/franciscoescobar/satellite-images-of-water-bodies)** | Kaggle(무료) | 물 마스크 2,841쌍. NDWI 수체분리·U-Net 물마스킹 사전학습 |
| 5 | **[WEIS](https://water.nier.go.kr/web)** + **[WAMIS](https://www.wamis.go.kr/)** / [K-water 개방포털](https://opendata.kwater.or.kr/open/data/list/list.do) | 회원/인증키 | 수온·수위·유입량 등 녹조 **보조 설명변수** |

### 실측(점) 확보 핵심 경로

> 대청호 Chl-a·남조류 실측 → **공공데이터포털 조류경보제 OpenAPI(15126738)로 인증키 받아 API 수집**이 가장 빠르고 기계화 가능. **WEIS 화면 조회로 교차검증**이 정석. 이 API 한 곳에서 **세포수·클로로필-a를 함께** 받아 지표 불일치(함정#5)도 명확히 구분.

### 보조 소스

- **[수질 OpenAPI(15081073)](https://www.data.go.kr/data/15081073/openapi.do)** · **[K-water 댐코드(15099105)](https://www.data.go.kr/data/15099105/openapi.do)** · **[수문운영정보(15099110)](https://www.data.go.kr/data/15099110/openapi.do)** · **[실시간 수질(15057290)](https://www.data.go.kr/data/15057290/openapi.do)**
- **[WAMIS OpenAPI 튜토리얼](https://github.com/hyunholee26/Tutorial-Hydrology-data-collection-using-WAMIS-OpenAPI)**
- **공개 드론 분할**: [AqUavplant 논문](https://www.nature.com/articles/s41597-024-04155-6) (DJI Mavic 3 Pro, 4K 197장, 수생식물 31종 분할마스크).
- **기관**: [국립환경과학원 물환경연구](https://www.nier.go.kr/front/kor/cmm/nier_res03.do?menuNo=12003) · [NIER 디지털도서관 보고서](https://dlib.nier.go.kr/NIER/kor/research/getResearchTaskList.do?menuNo=12003) · 금강유역환경청/금강물환경연구소(서화천=금강 지류 관할).
- **GEE 참고**: [Spatial Thoughts GEE Water](https://courses.spatialthoughts.com/gee-water-resources-management-supplement) · [S2_SR_HARMONIZED 카탈로그](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED).

---

## 8. 오탐 스크리닝 설계

### 단계별 구현 순서

1. **규칙기반(즉시·라벨 불필요)** — **NDWI 물마스킹 먼저** 적용해 강변/구조물 1차 차단 → 타일별 **라플라시안 분산 블러점수**(`cv2.Laplacian(gray,CV_64F).var()`) + **HSV `(1−S)×V` 밝은반사 마스크**로 의심 타일/픽셀 플래그.
2. **광학 glint 보정** — NIR(밴드5 840nm)로 **Hedley/Lyzenga 보정**(MicaSense 동일센서 사례 검증). 탁수/짙은 녹조에선 과보정 주의 → 임계값 보수적.
3. **라벨 없는 이상탐지** — 정상 수면만 학습한 **오토인코더 재구성오차** 또는 5밴드 픽셀벡터 **Isolation Forest** 이상점수.
4. **딥러닝 분할** — arXiv 2509.08949(MicaSense 5밴드 동일)를 베이스라인으로 glint를 별도 클래스 학습. 녹조/glint IoU·Recall·Precision 평가.

```python
# (1) 타일 품질평가 — 블러/저품질 자동 제외
fm = cv2.Laplacian(gray, cv2.CV_64F).var()          # 낮으면 흐림. 임계값=타일분포 하위분위수
# (2) HSV glint 후보 마스크 — 채도 낮고 매우 밝은 픽셀
hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV).astype('float32'); H,S,V = cv2.split(hsv); S/=255; V/=255
glint_mask = ((1-S)*V > 0.8).astype('uint8')
```

> **멀티모달(LiDAR) 판단**: 우리 데이터는 이미 정사보정 GeoTIFF라 정합 부담이 적고 NIR glint 보정으로 대체로 충분 → **LiDAR는 "있으면 좋은" 스트레치 보조**(레이저는 잔잔한 수면에서 점군이 거의 안 찍힘 = "점군 부재=물"이라는 강한 단서). Open3D(`voxel_down_sample→remove_statistical_outlier→segment_plane`)는 점군 확보 시에만. **1·2층이 돌아간 뒤** 도전.

**참고 도구**: [멀티스펙트럴 AE 이상탐지](https://www.americaspg.com/article/pdf/3841) · [AE+Isolation Forest 코드](https://github.com/Diyarino/anomaly-detection-with-isolation-forest-and-autoencoder) · [HSV specular highlight](https://pmc.ncbi.nlm.nih.gov/articles/PMC9863038/) · [Vision+LiDAR 수면탐지](https://pmc.ncbi.nlm.nih.gov/articles/PMC9967045/) · [Open3D outlier removal](https://www.open3d.org/docs/latest/tutorial/Advanced/pointcloud_outlier_removal.html)

---

## 9. PoC 데모 설계

### MVP 추천 스택

> **Streamlit + streamlit-folium + leafmap(foliumap) + localtileserver + rasterio/numpy + matplotlib**

- 파이썬 한 언어, UI 한 프레임워크(Streamlit)로 입문자 부담 최소. leafmap이 localtileserver를 내부 호출 → 타일서버 직접 구축 불필요(`m.add_raster("greenalgae.tif", colormap=...)`).
- 기존 산출물(`ndwi_b.tif`, `greenalgae.tif`, `legend.png`)을 그대로 입력 재사용. 배포: HuggingFace Spaces / Streamlit Community Cloud(무료).

**구현 순서**: ① 기존 GeoTIFF leafmap 정적표시 → ② Streamlit 업로드·슬라이더 → ③ NDWI마스킹+NDCI 실시간계산 → ④ 등급 컬러맵·범례·**면적카드**(`np.sum(mask==등급)×픽셀크기²` → "녹조 N㎡") → ⑤(여유시) U-Net 추론 토글.

### 타일링·추론 재조립 코드

```python
import rasterio
with rasterio.open('All.tif') as src:
    profile = src.profile.copy()
    profile.update(count=1, dtype='float32', tiled=True, blockxsize=512, blockysize=512)
    with rasterio.open('greenalgae.tif','w',**profile) as dst:
        for ji, win in src.block_windows(1):
            dst.write(run_model(src.read(window=win)), window=win, indexes=1)  # 좌표 자동 정합
```
overlap 블렌딩은 **[pytorch-toolbelt](https://github.com/BloodAxe/pytorch-toolbelt)** `ImageSlicer`+`CudaTileMerger`(피라미드 weight). 참고: [rasterio windowed](https://rasterio.readthedocs.io/en/stable/topics/windowed-rw.html) · [leafmap raster colormap](https://leafmap.org/notebooks/103_raster_colormap/) · [localtileserver](https://github.com/banesullivan/localtileserver) · [streamlit-folium](https://github.com/randyzwitch/streamlit-folium)

### 점-면 회귀 평가 (표본 적음 주의)

```python
from sklearn.model_selection import LeaveOneOut, cross_val_predict
y_pred = cross_val_predict(LinearRegression(), X, y, cv=LeaveOneOut())  # X=NDCI, y=Chl-a
r2 = r2_score(y, y_pred); rmse = np.sqrt(mean_squared_error(y, y_pred))   # 최은영 R²=0.86과 비교
```
⚠️ `cross_val_score`로 R² 직접 평균은 LOO에서 부정확(fold당 1점) → **`cross_val_predict`로 예측 모은 뒤** 계산. 손실/지표: [smp losses](https://smp.readthedocs.io/en/latest/losses.html) · [torchmetrics IoU](https://lightning.ai/docs/torchmetrics/stable/classification/jaccard_index.html)

---

## 10. 로드맵과 역할

### 역할분담 (4명, 전원 코드 일부 + EDA·라벨링 전원)

| 담당 | 주 역할 | 주 사용 |
|---|---|---|
| **데이터/원격탐사** | .egg 처리, All.tif·분광지수, 타일링, 좌표/지도 | `remote-sensing-engineer`, rasterio |
| **모델링** | U-Net 학습/평가, Chl-a 회귀, 실험기록 | `segmentation-engineer`, smp, W&B |
| **도메인/발표(PM)** | 녹조 과학·경보제·선행연구, 스토리텔링, 멘토 소통 | `algae-domain-expert` |
| **기획/시각화** | 일정·문서·데모(Streamlit), 지도 시각화 | fiftyone, folium/leafmap |

> 입문자 학습(CV학습참고서 2주 로드맵)은 1~3주차 **전원 병행**, 개념질문은 `cv-mentor`.

### 10주 로드맵

| 주차 | 공식 일정 | 핵심 할 일 |
|---|---|---|
| **1주(6/25~28)** | OT·팀구성·사전교육 | 역할확정, conda/Git/W&B/Kaggle 셋업, **.egg 수령·인벤토리**, **멘토 질문서 전달**, 학습 D1~D2 |
| **2주(6/29~7/5)** | 기획·데이터설명 | ★**촬영일↔Chl-a 측정일 매칭표**, All.tif 메타(밴드순서·GSD·CRS), Chl-a xlsx EDA(duckdb), NDWI·NDCI sanity, **문제정의 확정** |
| **3주(7/6~12)** | EDA·베이스라인 | **A baseline**(채수점 영상값→Chl-a 선형회귀, 최은영 재현), **B 준비**(NDWI+NDCI 약지도 마스크, 512 타일), **C 준비**(glint NIR 보정 데모), 1차 발표 초안 |
| **4주(7/13~19)** | **EDA 발표(1차)** | 문제정의·3계층모니터링·**지표 불일치 명확화**·baseline 수치 발표 → 피드백 반영 |
| **5주(7/20~26)** | 모델링 | `smp.Unet(in_channels=5)` 첫 학습(Dice+Focal, IoU/Recall), fiftyone 점검, 회귀 확장(RF/LightGBM) hold-out, **데이터 누수 점검** |
| **6주(7/27~8/2)** | 모델링 | 증강·튜닝, ★**하이브리드**(NDCI를 U-Net 채널 추가), **glint before/after 그림**, SAM 반자동 라벨링 |
| **7주(8/3~9)** | 모델링·중간준비 | DeepLabV3+/SegFormer 비교, **"지수 vs 딥러닝 vs 하이브리드" 3자 비교표**, Chl-a 분포도 시제품(folium) |
| **8주(8/10~16)** | **중간발표(2차)** | 모델링 결과·비교·glint·분포도 발표, **PoC 범위 확정** |
| **9주(8/17~23)** | PoC 구현 | Streamlit 데모(영상→물마스크→분할→Chl-a 분포도→면적·심각도), 추론 파이프라인 통합 |
| **10주(8/24~30)** | **PoC 발표(8/29)** | 데모 안정화·리허설, **GitHub README**(문제·데이터·방법·결과·데모 GIF) |
| **챌린지(9월 초)** | 경진대회 | 스토리·실용성·완성도. 지표불일치·동시성·한계 솔직히 |

### 성공 기준선

- **A**: Chl-a 회귀 **R² 0.7~0.85** (점 hold-out / LOOCV)
- **B**: 녹조 마스크 **IoU 0.7~0.85**
- **C**: glint 보정 전/후 false positive **정량 감소** 그림
- **최종**: 영상 → 분포도 **동작 데모** + 정리된 GitHub repo

### 차별화·수상 포인트

1. **A+B+C 통합 파이프라인 스토리** — 스크리닝으로 거른 영상에서 분포도 생성.
2. **물리+AI 하이브리드** — NDCI(검증된 물리) + 딥러닝, 3자 비교표.
3. **2개년(2022~2023) 시계열 변화맵** — 단순 탐지를 넘어 "선제적 관리"(요약서 목적과 일치).
4. **glint 보정 전/후 오탐 비교** 시각화 — 과제②와 정확히 일치, 직관적 어필.
5. **현업 정렬** — 출력(Chl-a 맵·면적·등급)을 K-water 실사용 형태로, "무인 상시감시 확장" 1장 마무리.

---

## 11. 리스크 관리

| 리스크 | 신호 | 대비 |
|---|---|---|
| 촬영일↔측정일 불일치 | 매칭 샘플 < 10 | A를 "상대적 분포"로 전환, C/B 비중↑, 위성 NDCI 교차검증 |
| 분할 라벨 병목 | 마스크 지연 | NDCI 약지도로 먼저 → SAM(X-AnyLabeling)으로 품질 보강 |
| 데이터 누수 | IoU 비현실적으로 높음 | **장면 단위 분할 강제**(StratifiedGroupKFold), 인접 타일 분리 |
| 대용량(.egg 76GB) | 메모리 초과·느림 | **타일/윈도우 단위 처리**(rasterio block_windows), 전체 로드 금지 |
| 데모 미완성 | 막판 통합 실패 | 9주차 전 추론 파이프라인 미리 통합, MVP 스택 고정 |
| 데이터 늦게 옴 | 7월에도 미수령 | AI Hub(71352)+Sentinel-2로 파이프라인 선완성, 경로만 교체 |
| 라이선스 충돌 | 제출물 배포 시 | MIT/Apache/BSD 우선, GPL/AGPL/NC 코드는 참고만 |

---

## 12. 부록 마스터 링크

### 도메인·제도

- 물환경정보시스템(WEIS): https://water.nier.go.kr/web
- 조류경보 운영매뉴얼 2025.8(PDF): https://www.water.or.kr/upload/board/2026/04/20260416110044_1.pdf
- 2024 조류독소 기준 도입(서울신문): https://www1.seoul.co.kr/news/society/2024/04/18/20240418500145
- 2025 문의·회남 경계 상향(금강청): https://www.me.go.kr/gg/web/board/read.do?menuId=2290&boardId=1759060&boardMasterId=237
- 위성·항공·드론 원격감시(ZDNet): https://zdnet.co.kr/view/?no=20220614110212
- 국립환경과학원 물환경연구: https://www.nier.go.kr/front/kor/cmm/nier_res03.do?menuNo=12003

### 데이터

- AI Hub 상수원-취수원 통합 수질·녹조(71352): https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=71352
- 조류경보제 OpenAPI(15126738): https://www.data.go.kr/data/15126738/openapi.do
- 공공데이터포털: https://data.go.kr · WAMIS: https://www.wamis.go.kr · K-water 개방포털: https://opendata.kwater.or.kr
- Sentinel-2 GEE 카탈로그: https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED

### 코드·도구 (핵심)

- smp: https://github.com/qubvel-org/segmentation_models.pytorch · Albumentations: https://github.com/albumentations-team/albumentations
- rasterio: https://github.com/rasterio/rasterio · awesome-spectral-indices: https://github.com/awesome-spectral-indices/awesome-spectral-indices
- SUGAR(glint): https://github.com/pakhuiying/SUGAR · pixelwise-regression-unet: https://github.com/stfxecutables/Multichannel-input-pixelwise-regression-u-nets
- AqUavplant: https://github.com/aia39/AqUavplant-Dataset · CyFi: https://github.com/drivendataorg/cyfi · tick-tick-bloom: https://github.com/drivendataorg/tick-tick-bloom
- X-AnyLabeling: https://github.com/CVHub520/X-AnyLabeling · CVAT: https://github.com/cvat-ai/cvat
- leafmap: https://leafmap.org · localtileserver: https://github.com/banesullivan/localtileserver · streamlit-folium: https://github.com/randyzwitch/streamlit-folium

### 선행연구 (핵심)

- 최은영(2021) 대한원격탐사학회지 37(3): KCI `ART002729793` / https://scienceon.kisti.re.kr/srch/selectPORSrchArticle.do?cn=JAKO202119465008022&dbt=NART
- Mishra & Mishra(2012) NDCI 원논문: https://www.sciencedirect.com/science/article/abs/pii/S0034425711003737
- Hedley(2005) glint 원논문: https://www.tandfonline.com/doi/abs/10.1080/01431160500034086
- MicaSense glint 5기법(2023): https://www.mdpi.com/2504-446X/7/9/546
- Chaohu Lake DL(2023): https://www.mdpi.com/2071-1050/15/5/4545
- MicaSense+ML 저수지 Chl-a(2026): https://www.sciencedirect.com/science/article/pii/S2352938526000406

### 학습 (입문자)

- 모두를 위한 딥러닝: https://hunkim.github.io/ml · 혁펜하임: https://youtube.com/@hyukppen
- fast.ai: https://course.fast.ai · learnpytorch: https://www.learnpytorch.io

---

> **검증 한계 메모**: ① 조류경보 운영매뉴얼 2025.8 PDF는 자동 추출 실패 → 단계별 표 원문 직접 확인 권장. ② 'KVI 육안조사 지표', 'K-water 7일 수질예측' 구체 수치, 대청호 단독 연도별 발령일수는 미확정 → 발표 인용 전 보강 검색. ③ NDCI 변환식은 문헌 계수 그대로 쓰지 말고 **현장 Chl-a 실측으로 재보정**. ④ 위성 기반 사전학습 모델은 밴드 차이로 직접 추론 불가 — 코드·방법론 참고로 활용.
>
> 이 문서는 5개 영역 병렬 리서치(선행연구·코드·데이터·도메인·오탐/데모)로 2026-06-28 취합·교차검증했습니다. 막히면 해당 서브에이전트(`algae-domain-expert`/`remote-sensing-engineer`/`segmentation-engineer`/`cv-mentor`)에 위임하세요.
