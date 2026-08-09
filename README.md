# K-water 드론 다중분광 녹조 매핑

드론 5밴드(MicaSense RedEdge-M) 영상에서 **픽셀별 녹조 유/무**를 판별한다.

핵심 컨셉 한 줄:

> 5밴드 반사율만 보고 녹조 **이진(0/1)** 을 맞춘다. NDCI 수식은 **라벨 만들 때만** 쓰고
> 모델에는 넣지 않는다 — 자세한 근거는 [`docs/DESIGN.md`](docs/DESIGN.md).

## 파이프라인

```
학습:  raw 5밴드 → 전처리 → 라벨링 → 학습
추론:  raw 5밴드 → 전처리 → 모델(이진) → 이진 × NDCI → 지수맵
지도:  지수맵(프레임별) → 모자이크 → 좌표 붙은 분포도 한 장
```

## 폴더

코드는 **버전별로 나뉜다.** v1은 동결된 현행 파이프라인, v2는 절대 반사율 기반 전처리다.
둘 다 같은 `data/`(raw)를 읽는다.

| 경로 | 내용 |
|---|---|
| `v1/tools/` | 전처리(`preprocess.py`, `make_algae_labels.py`) · 라벨링 웹앱(`webapp.py`, `web/`) · 모자이크(`mosaic.py`) |
| `v1/greenalgae/` | 모델·데이터셋·손실 (정답 `.npy`만 읽는다. 수식·TIFF 안 읽음) |
| `v1/scripts/` | 학습(`train.py`) · 추론(`infer.py`) |
| `v2/` | 절대 반사율 전처리 — 정식 방사보정 + 반사판 + 표면반사 보정 ([`v2/README.md`](v2/README.md)) |
| `data/` | 원본 raw (버전 공용, git 제외) |
| `dataset/` | v1 전처리 출력 (촬영일별 `IMG_*_x/draft/valid.npy`) |
| `mosaic/` | 모자이크 출력 (촬영일별 GeoTIFF · 매칭/포즈 캐시) |
| `manifests/` | 캡처 매니페스트 CSV |
| `docs/DESIGN.md` | v1 설계 문서 |
| `docs/MOSAIC.md` | 모자이크 설계 근거 (비행 기하 실측값 · 왜 GPS로는 못 붙이는가) |

## 전처리 (v1 팀 방식)

방사보정(BandSensitivity·DLS) · Green 기준 정합(위상상관+ECC, 40px crop) · NDCI 초안 생성.

```bash
python v1/tools/preprocess.py 20220831 20220916 --out ./dataset --stride 4
# 또는 전처리.bat 20220831
```

출력: `dataset/<date>/IMG_XXXX_x.npy` (5,H,W 반사율) · `_draft.npy` (NDCI) · `_valid.npy` · `_meta.json`

> ⚠ v1의 반사율은 **상대반사율**이다. 밴드 내 비율(NDCI·NDWI)에는 문제없지만 절대값은
> 물리량이 아니다. 근거와 대안은 [`v2/README.md`](v2/README.md).

## 라벨링

```bash
python v1/tools/webapp.py --root ./dataset      # 또는 라벨링.bat
```

라벨 3-상태 (`docs/DESIGN.md` §2): **경계=ignore · 육지=0 · 물에서 NDCI 임계 위=1 / 아래=0**.
저장 인코딩은 `label.npy` uint8 `{0=없음, 1=있음, 255=학습제외}`.

## 학습 / 추론

```bash
python v1/scripts/train.py     # 날짜 단위 분할, 표준화 통계는 체크포인트에 저장
python v1/scripts/infer.py     # 5밴드 → 이진 → 이진 × NDCI → 지수맵
```

## 모자이크 (프레임 → 지도)

프레임은 74%씩 겹치고 어디를 찍었는지 모른다. 겹침을 **중앙값**으로 합치면 태양반사가
지워지고, 좌표가 붙은 분포도 한 장이 나온다. 근거는 [`docs/MOSAIC.md`](docs/MOSAIC.md).

```bash
# 권장 — 6dof SfM (정확한 판). 외주 정사영상 대비 국소 어긋남 중앙 4.5 m
python v1/tools/sfm.py 20221013 --out ./sfm --wgs84
python v1/tools/sfm.py 20221013 --stage render --source heat --preds preds/v1

# 평면 호모그래피판 (빠르지만 국소 30 m). 남겨둔 이유는 docs/MOSAIC.md §10
python v1/tools/mosaic.py 20221013 --out ./mosaic --cell 1.0
```

출력: `sfm/<date>/<source>_sfm.tif` (EPSG:32652) · `_wgs84.tif` (EPSG:4326) ·
`_count.tif` (중복도) · `.png` (퀵룩)

> 짐벌이 없어 GPS+자세만으로는 못 붙인다(지상오차 91~181m). 상대기하는 SIFT 매칭 +
> 번들조정이 정하고, GPS는 카메라 중심을 구속해 축척과 절대위치를 잡는다.
> 겹침(중앙 11겹)은 문제가 아니라 자산이다 — 중앙값으로 합치면 태양반사가 지워진다.

검증: `v1/tools/mosaic_check.py`(수치) · `v1/tools/mosaic_fig.py`(외주와 시각 비교)

## 분포도 (발표용 지도)

녹조만 흰 배경에 떠 있으면 "어디인지"가 안 읽힌다. 같은 격자의 RGB 정사영상을 회색조로
배경에 깔면 호안선·마을·도로가 함께 보인다.

```bash
python v1/tools/sfm.py 20221013 --stage render --source rgb   # 배경이 먼저 필요
python v1/tools/make_map.py 20221013                          # 연속 컬러바
python v1/tools/make_map.py 20221013 --classes                # 등급 범례 + 면적표
```

출력: `map_<source>.png` (범례·축척·방위·위경도 눈금) · `map_<source>_rgb.tif`
(지오레퍼런싱 8bit RGB — QGIS·웹지도에 그대로 얹힌다)

> 색 규칙: 배경은 회색조(색이 있으면 = 데이터), 연속 자료는 **단일 색상 램프**.
> 무지개(turbo/jet)는 밝기가 단조롭지 않아 크기 비교가 깨지므로 쓰지 않는다.

## 환경

```bash
pip install torch --index-url https://download.pytorch.org/whl/cu124
pip install -e .
```

원본 데이터: `(대청회남) 2022년 다중분광영상/<date>/{Blue,Green,Red,Rededge,Nir}/*.tif`
