# K-water 드론 다중분광 녹조 매핑

드론 5밴드(MicaSense RedEdge-M) 영상에서 **픽셀별 녹조 유/무**를 판별한다.

핵심 컨셉 한 줄:

> 5밴드 반사율만 보고 녹조 **이진(0/1)** 을 맞춘다. NDCI 수식은 **라벨 만들 때만** 쓰고
> 모델에는 넣지 않는다 — 자세한 근거는 [`docs/DESIGN.md`](docs/DESIGN.md).

## 파이프라인

```
학습:  raw 5밴드 → 전처리 → 라벨링 → 학습
추론:  raw 5밴드 → 전처리 → 모델(이진) → 이진 × NDCI → 지수맵
```

## 폴더

| 경로 | 내용 |
|---|---|
| `tools/` | 전처리(`preprocess.py`, `make_algae_labels.py`) · 라벨링 웹앱(`webapp.py`, `web/`) |
| `greenalgae/` | 모델·데이터셋·손실 (정답 `.npy`만 읽는다. 수식·TIFF 안 읽음) |
| `scripts/` | 학습(`train.py`) · 추론(`infer.py`) |
| `dataset/` | 전처리 출력 (촬영일별 `IMG_*_x/draft/valid.npy`) |
| `docs/DESIGN.md` | 설계 문서 (이 프로젝트의 기준) |

## 전처리 (v1 팀 방식)

방사보정(BandSensitivity·DLS) · Green 기준 정합(위상상관+ECC, 40px crop) · NDCI 초안 생성.

```bash
python tools/preprocess.py 20220831 20220916 --out ./dataset --stride 4
# 또는 전처리.bat 20220831
```

출력: `dataset/<date>/IMG_XXXX_x.npy` (5,H,W 반사율) · `_draft.npy` (NDCI) · `_valid.npy` · `_meta.json`

## 라벨링

```bash
python tools/webapp.py --root ./dataset      # 또는 라벨링.bat
```

라벨 3-상태 (`docs/DESIGN.md` §2): **경계=ignore · 육지=0 · 물에서 NDCI 임계 위=1 / 아래=0**.
저장 인코딩은 `label.npy` uint8 `{0=없음, 1=있음, 255=학습제외}`.

## 학습 / 추론

```bash
python scripts/train.py     # 날짜 단위 분할, 표준화 통계는 체크포인트에 저장
python scripts/infer.py     # 5밴드 → 이진 → 이진 × NDCI → 지수맵
```

## 환경

```bash
pip install torch --index-url https://download.pytorch.org/whl/cu124
pip install -e .
```

원본 데이터: `(대청회남) 2022년 다중분광영상/<date>/{Blue,Green,Red,Rededge,Nir}/*.tif`
