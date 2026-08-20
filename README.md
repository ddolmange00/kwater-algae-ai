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

## 서비스 (v4)

구운 정사영상을 현직자가 현장에서 쓰는 화면으로 만듭니다 — 고정 등급 눈금, 취수탑 경보,
출동 지시. **v3 가 구운 파일만 읽습니다.** 자세한 것은 [`v4/README.md`](v4/README.md).

```bash
python v4/build.py     # 구운 정사영상 → 색인·경보
python v4/serve.py     # http://127.0.0.1:8012/   (또는 녹조대응.bat)
```

**판정을 갈아끼운 판이 v6 입니다** — 화면·눈금·경보 규칙은 그대로 두고 경보가 따르는
판정만 **v1 1차 학습모델**로 바꿉니다 ([`v6/README.md`](v6/README.md)). 나란히 띄워
어디가 갈리는지 봅니다.

```bash
python v6/infer.py --all   # 모델이 판정한다 (GPU · 촬영일당 1.5~3분)
python v6/build.py --all
python v6/serve.py         # http://127.0.0.1:8013/   (또는 녹조대응AI.bat)
```

> 실측: AI 의 대응 대상은 규칙식의 **부분집합**입니다 — 새로 찾아낸 짙음 구역이 세 촬영일
> 모두 0 ha 이고, 걷어낸 곳의 60~100% 가 물가 10 m 띠 안입니다(수면 대비 3.9~7.2배 집중).
> NDCI 값으로는 구분되지 않는 곳을 가릅니다. 근거와 한계는 [`v6/README.md`](v6/README.md).

> v3 뷰어는 색범위를 그날 분위수로 잡아 **날짜 간 비교가 안 됩니다.** 모니터링은 그것이
> 본질이라 v4 는 눈금을 고정했습니다(`v4/grade.py`). 두 화면은 같은 자료를 다른 눈금으로 봅니다.

## 폴더

코드는 **버전별로 나뉜다.** v1 은 학습 파이프라인(전처리 · 라벨링 · 학습), v3 은 정사영상
매핑, v4 는 현장 대응 서비스다. 모두 같은 `data/`(raw)를 읽는다.

| 경로 | 내용 |
|---|---|
| `v1/tools/` | 전처리(`preprocess.py`, `make_algae_labels.py`) · 라벨링 웹앱(`webapp.py`, `web/`) · 모자이크(`mosaic.py`) |
| `v1/greenalgae/` | 모델·데이터셋·손실 (정답 `.npy`만 읽는다. 수식·TIFF 안 읽음) |
| `v1/scripts/` | 학습(`train.py`) · 추론(`infer.py`) |
| `notebooks/` | 서버 학습 절차 (`common/` → `v1/`) |
| `v3/` | 정사영상 합성 + 위성지도 오버레이 ([`v3/README.md`](v3/README.md)). 방사보정이 v1 과 다르다 |
| `v4/` | 현장 대응 서비스 ([`v4/README.md`](v4/README.md)) |
| `v5/` | v1 반사율 위에서 v3 매핑을 돌린 판 (`v5/build.py`) |
| `v6/` | 같은 서비스를 **v1 학습모델 판정**으로 보는 판 ([`v6/README.md`](v6/README.md)) |
| `archive/` | 물러난 것 — v2(절대 반사율) · 옛 모델 사본 · v3 라벨링 앱 ([`archive/README.md`](archive/README.md)) |
| `data/` | 원본 raw (버전 공용, git 제외) · `data/dataset_v3/` 는 v3 전처리 출력 |
| `dataset/` | v1 전처리 출력 (촬영일별 `IMG_*_x/draft/valid.npy`) — 지금은 HF 에만 있다 |
| `dataset_archive/` `dataset_pending/` | 재검수 전 10일 · 라벨링 미완 2일 ([`archive/DATASETS.md`](archive/DATASETS.md)) |
| `runs/` | v1 스케일로 학습된 체크포인트 (`unet2` · `attunet2`) |
| `report/` `report_valtest/` | 전수 평가 보고 (`v1/tools/eval_all.py` 산출) |
| `mosaic/` `sfm/` | 모자이크·자세 출력 (촬영일별 GeoTIFF · 포즈 캐시) |
| `manifests/` | 캡처 매니페스트 CSV |
| `docs/DESIGN.md` | v1 설계 문서 |
| `docs/MOSAIC.md` | 모자이크 설계 근거 (비행 기하 실측값 · 왜 GPS로는 못 붙이는가) |

> **v1 과 v3 의 반사율은 값이 다르다.** 밴드 묶는 계수가 22.3% 차이 나고 v1 은 비네팅을
> 생략한다 — 실측은 [`archive/README.md`](archive/README.md) §1. 그래서 산출을 섞지 않는다:
> v1 은 `dataset*/`, v3 은 `data/dataset_v3/`. 학습된 모델도 학습에 쓴 쪽 전처리로만 돌린다.

## 전처리 (v1 팀 방식)

방사보정(BandSensitivity·DLS) · Green 기준 정합(위상상관+ECC, 40px crop) · NDCI 초안 생성.

```bash
python v1/tools/preprocess.py 20220831 20220916 --out ./dataset --stride 4
# 또는 전처리.bat 20220831
```

출력: `dataset/<date>/IMG_XXXX_x.npy` (5,H,W 반사율) · `_draft.npy` (NDCI) · `_valid.npy` · `_meta.json`

> ⚠ v1의 반사율은 **상대반사율**이다. 밴드 내 비율(NDCI·NDWI)에는 문제없지만 절대값은
> 물리량이 아니다. 근거와 대안은 [`archive/v2/README.md`](archive/v2/README.md).

## 라벨링

```bash
python v1/tools/webapp.py --root ./dataset      # 또는 라벨링.bat
```

라벨링 앱은 **이 한 벌이다.** v3 방사보정용 사본(`v3/label/` · `라벨링v3.bat`)은
2026-08-13 에 물러났다 ([`archive/README.md`](archive/README.md)) — v3 정답지는 앱이 아니라
`python v3/learn/build.py --relabel --threshold <값>` 으로 굽는다.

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
