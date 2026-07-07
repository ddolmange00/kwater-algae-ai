# 녹조 영상 모니터링 AI (Green-Algae Heatmap U-Net)

대청호 회남 **멀티스펙트럴 드론영상(MicaSense RedEdge, 5밴드)** 의 raw 이미지를 입력받아
**녹조지수 히트맵**을 산출하는 딥러닝 파이프라인.

실측 Chl-a가 없으므로, 원격탐사 공식으로 **임시 정답(pseudo-label)** 을 만들어
`raw → AI → 히트맵` 을 **약지도학습(weak supervision)** 한다.
실측 데이터 확보 시 이 모델을 그대로 파인튜닝하여 실제 농도 예측으로 승급한다.

## 데이터 흐름

```
[교사(공식)]  raw 5밴드 ─(밴드 경량 방사보정)→ NDWI 물분리 → 물에만 (RedEdge-Red)/(RedEdge+Red)
                                                                        │  = 임시 정답 라벨
[학생(AI)]    raw 5밴드 ───────────────────── U-Net ──학습──────────────→ 녹조 히트맵
```

- **밴드 경량 방사보정**: `rad = (DN - BlackLevel) / (ExposureTime × ISO/100)` — 밴드별 노출·게인차 제거
  (raw DN 그대로 쓰면 NDWI·지수가 왜곡됨). All.tif(정사합성) 불필요, 이미지별로 빠르게 처리.
- **NDWI** = (Green − NIR)/(Green + NIR) 로 수체 분리, 물 픽셀에만 녹조지수 계산.

## 저장소 구조

```
greenalgae/            # 코어 패키지
  model.py             #   2-헤드 U-Net (5밴드 → 물마스크 + 녹조지수), base=32 ≈ 7.8M
  dataset.py           #   npz 로더 + 경량보정 정규화 + 랜덤패치/뒤집기/회전 증강
  losses.py            #   물영역 MSE + 물마스크(BCE+Dice)
  metrics.py           #   물영역 R²(공식대비), 물마스크 IoU
scripts/
  make_dataset.py      #   원본 tif → 임시정답 npz 데이터셋 생성 (교사)
  train.py             #   학습 (AMP, 코사인 스케줄, 조기종료, 지표 로깅, resume)
  infer.py             #   raw → 히트맵 추론 (낱장, 이후 스티칭)
  compare_png.py       #   원본|라벨 비교 PNG (검수)
  fix_preview.py       #   라벨 미리보기 PNG
notebooks/             # 실행용 노트북
  01_make_dataset.ipynb  #   데이터셋 생성 + 라벨 확인
  02_train.ipynb         #   학습 + 학습곡선
  03_infer_and_view.ipynb#   추론 + 예측/정답 비교
```

## 데이터셋 형식 (`IMG_XXXX.npz`)

| 키 | dtype | shape | 설명 |
|----|-------|-------|------|
| `x`   | uint16  | (5, H, W) | 5밴드 raw DN — 채널: Blue, Green, Red, RedEdge, NIR |
| `y`   | float16 | (H, W)    | 녹조지수 라벨 (육지 = NaN) |
| `cal` | float32 | (5, 2)    | 밴드별 [BlackLevel, ExposureTime×gain] |

## 설치

```bash
# 서버 GPU(6000 Ada / A10): CUDA에 맞는 torch
pip install torch --index-url https://download.pytorch.org/whl/cu124
pip install -e .            # greenalgae 패키지 + 의존성
```

## 사용

```bash
# 1) 데이터셋 생성 (로컬, 원본 tif 필요)
python scripts/make_dataset.py 20230814          # → dataset/20230814/*.npz

# 2) 학습 (서버 GPU)
python scripts/train.py --data ./dataset/20230814 --epochs 120 --patch 384 --bs 8
#   6000 Ada(48GB): --patch 512 --bs 16   /   A10(24GB): --bs 8
#   지표는 runs/metrics.csv, 체크포인트는 runs/best.pt

# 3) 추론 (히트맵 생성)
python scripts/infer.py --ckpt runs/best.pt --data ./dataset/20230814 --out preds
```

## 평가지표

- **val R²** — 물 영역에서 공식(임시정답) 대비 재현도 (약지도의 상한은 공식 자체)
- **val IoU** — 물마스크 예측 정확도
- **val MSE** — 물 영역 지수 오차 (best 선정 기준)

## 로드맵

- [x] 임시정답 데이터셋 생성 (페이지3 + 밴드 경량보정)
- [x] 2-헤드 U-Net 학습/추론 파이프라인
- [ ] 여러 촬영일 통합 학습 (일반화)
- [ ] 낱장 히트맵 스티칭 (정사 모자이크)
- [ ] 실측 Chl-a 확보 시 파인튜닝 (실제 농도 예측으로 승급)

## 데이터 관련 주의

- 대용량 원본/데이터셋(tif, npz, 보고서)은 `.gitignore`로 제외됨 — **코드만** 버전관리.
- 임시정답은 공식 기반이므로 정확도 상한 = 공식. 실측 확보 전까지 참고용.
