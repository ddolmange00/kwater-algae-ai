---
name: algae-detection
description: K-water 드론 다중분광 녹조 탐지 파이프라인 작업 시 사용. 트리거 — 다중분광/MicaSense 5밴드 영상·All.tif 처리, NDWI 수체 분리, NDCI 녹조/Chl-a 지수 계산, 정사영상 타일링, sun glint 오탐 스크리닝, U-Net 의미분할 베이스라인, 녹조 분포도 맵핑, 점(현장 실측)-면(영상) 결합 회귀, IoU/Dice 평가. "녹조 분포도 만들어", "Chl-a 맵핑", "수체 마스킹", "녹조 EDA" 등에서 사용.
---

# 녹조 탐지 파이프라인 (K-water 대청호 드론 다중분광)

이 프로젝트의 도메인 규약·파이프라인을 코드로 옮길 때의 표준 절차다. 전체 배경은 루트 `CLAUDE.md`와 `제작 자료/녹조탐지_CV_사전준비_종합가이드.md` 참조.

## 0. 절대 규칙

- **밴드 순서: `1=Blue, 2=Green, 3=Red, 4=RedEdge(717nm), 5=NIR(840nm)`.** `All.tif`는 반사율 0~1.
- rasterio 밴드 인덱스는 **1-base**, numpy 배열은 0-base. 헷갈리면 메타데이터로 확인 후 진행.
- 분모 0 방지: 모든 정규화 지수에 `eps`(예: 1e-6) 추가.
- 마스크/라벨 리샘플링은 **nearest only**.
- train/val/test 분할은 **장면(호수·날짜) 단위** — 인접 타일 누수 금지.

## 1. 반사율 읽기 (rasterio)

```python
import rasterio, numpy as np

with rasterio.open("All.tif") as src:
    arr = src.read().astype("float32")   # (5, H, W), 0~1
    profile = src.profile                # CRS/transform 보존용
blue, green, red, rededge, nir = arr     # 밴드 순서 규약 준수
```

## 2. 수체 분리 — NDWI

```python
eps = 1e-6
ndwi = (green - nir) / (green + nir + eps)   # 물은 NIR 강흡수 → NDWI 큼
water = ndwi > 0.0                            # 임계값은 히스토그램 보고 조정
# boundary.tif(하천 경계)가 있으면 AND로 분석 범위 제한
```

## 3. 녹조 지수 — NDCI (물 픽셀에만)

```python
ndci = (rededge - red) / (rededge + red + eps)  # = (705−665)/(705+665) 계열
ndci_water = np.where(water, ndci, np.nan)       # 물 밖은 제외
```
- 클로로필↑ → RedEdge 반사가 Red보다 커짐. 최은영(2021): NDCI로 Chl-a R²=0.86.
- 운영 단계에선 5밴드 조합 경험식/회귀로 Chl-a 농도 환산.

## 4. sun glint 오탐 스크리닝

- 다중분광: **NIR 기반 보정**(Hedley/Lyzenga) — 물에서 NIR≈0 가정, 잔여 NIR을 가시밴드에서 차감.
- RGB 보조: HSV에서 채도 낮고 명도 높은 픽셀(정반사) 마스킹.
- 프레임 QA: 라플라시안 분산으로 흐린 프레임 제거.
- 다층 방어 순서: ① 좋은 촬영 → ② 물 마스킹 → ③ 프레임/픽셀 QA → ④ 이상탐지 후처리.
- 발표 자료: **glint 보정 전/후 false positive 비교 그림**(과제 "영상 오류 최소화"와 직결).

## 5. 타일링 (정사영상은 수만×수만 px)

- 학습용 **512px 타일**로 분할, 좌표(transform) 보존.
- 추론 후 재조립 시 **overlap + 블렌딩**으로 경계 아티팩트 봉합.
- 물 픽셀이 거의 없는 타일은 제외해 클래스 불균형 완화.

## 6. U-Net 베이스라인 (smp)

```python
import segmentation_models_pytorch as smp
model = smp.Unet(encoder_name="resnet34", encoder_weights="imagenet",
                 in_channels=5, classes=1)   # 5밴드 입력
loss = smp.losses.DiceLoss(mode="binary")     # + Focal/BCE 조합 권장
```
- 입력 5채널이면 인코더 1번째 conv를 5채널로 맞춰야 함(smp `in_channels`가 처리).
- 증강(Albumentations): 마스크 동기 변환, geometric 위주. 색상 증강은 분광 의미 훼손 주의.

## 7. 평가

```python
# 녹조 클래스 기준 IoU / Dice / Recall / Precision (pixel accuracy 금지)
iou = tp / (tp + fp + fn + eps)
dice = 2*tp / (2*tp + fp + fn + eps)
```
- 녹조를 놓치는 것(낮은 Recall)이 위험하나, 오탐 과다는 신뢰 상실 → Precision도 관리.
- 현실 목표: 녹조 마스크 IoU 0.7~0.85.

## 8. 점-면 결합 회귀 (분포도 정량화)

1. 현장 채수 지점의 영상값(NDCI·밴드·CNN 특징) 추출 ↔ 실측 Chl-a 매칭.
2. 회귀(선형/RF/LightGBM) 학습 → 전 픽셀에 적용해 Chl-a 면 분포 산출.
3. 일부 채수점 hold-out으로 R²/RMSE 검증, WEIS 경보 단계와 대조.
4. ⚠️ 드론 촬영 시각 ↔ 현장 채수 시각 **동시성** 확인. xlsx는 월 1회·층별이라 매칭 수가 적음을 명시.

## 도구 연계

- 타일+마스크 데이터셋 EDA·예측 평가 → **fiftyone**.
- rasterio/smp/albumentations API 최신 확인 → **context7**.
- Chl-a xlsx 집계·상관 분석 → **duckdb-skills**.
- SAM 반자동 라벨링·사전학습 인코더 → **huggingface-skills**.
