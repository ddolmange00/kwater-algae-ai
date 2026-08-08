# K-water 녹조 세그멘테이션 — 학습 가이드

드론 다중분광(5밴드) 영상에서 **픽셀별 녹조 유/무**를 맞히는 딥러닝 모델을
학습·평가하는 전체 흐름 정리. 데이터 규약부터 Hugging Face 업로드, 학습 실행까지.

---

## 1. 데이터 스키마 — 이미지 한 장이 갖는 배열

촬영 이미지(캡처) `IMG_XXXX` 마다 아래 `.npy` 들이 세트로 존재한다 (880×1200 급).

| 파일 | dtype / shape | 뜻 | 학습에서 역할 |
|---|---|---|---|
| `_x.npy` | float16/32 (5,H,W) | 5밴드 반사율 (Blue·Green·Red·RedEdge·NIR) | **모델 입력** |
| `_label.npy` | uint8 (H,W) | 0=배경, 1=녹조, **255=학습제외** | **정답** |
| `_valid.npy` | bool (H,W) | False=정합 실패 등 신뢰 불가 | 손실/평가 제외 마스크 |
| `_edit.npy` | uint8 (H,W) | 사람 수정 이력(0 자동/1 지움/2 칠함/3 제외) | 라벨 재생성용(학습엔 불필요) |
| `_draft.npy` | float32 (H,W) | NDCI 초안값 = (RedEdge−Red)/(RedEdge+Red) | 라벨 생성·시각화용 |

학습에서 실제로 쓰는 것:

```
y    = (label == 1)                # 녹조 이진 타깃
mask = valid & (label != 255)      # 이 픽셀에서만 손실·평가
```

> `_edit`·`_draft` 는 **라벨을 만들 때** 쓰는 재료다. 모델 학습·추론에는 `_x`(입력),
> `_label`(정답), `_valid`(마스크) 세 개만 있으면 된다.

---

## 2. Hugging Face 에 무엇을 올리나 (필수 / 권장 / 선택)

데이터셋을 팀·클러스터에서 공유하려면 비공개(private) HF 데이터셋 repo 로 올린다.

- **필수**: `_x.npy`(입력), `_label.npy`(정답), `_valid.npy`(마스크), 그리고 **촬영일**(분할용).
  → 이 셋만 있으면 학습·평가가 완결된다.
- **권장**: `date`/`name` 메타(날짜 단위 분할·추적), 채널 표준화 통계(mean/std) 또는
  전처리 버전 정보(재현성).
- **선택**: `_draft.npy`(NDCI, 분석·시각화), `_edit.npy`(라벨 편집 이력). 용량이 크고
  학습엔 불필요하니 필요할 때만.
- **올리지 말 것**: 원본 TIFF·Metashape 프로젝트(수십 GB, 별도 보관), 개인/무관 파일.

5밴드 입력은 `datasets` 의 **Array3D(shape=(5,H,W))** 피처로 저장한다.
업로드/로드 코드는 `train.py` 의 `push_dataset_to_hf()` / `load_dataset_from_hf()` 참고.

```bash
pip install datasets huggingface_hub
huggingface-cli login              # 또는 HF_TOKEN 환경변수
```
```python
from models.train import push_dataset_to_hf
push_dataset_to_hf("./dataset", "haehaehae/kwater-greenalgae", private=True)
```

---

## 3. 세그멘테이션은 라벨에서 어떻게 배우나

시맨틱 세그멘테이션은 **픽셀마다 클래스를 분류**하는 문제다. 모델(U-Net)은
입력 5밴드를 받아 각 픽셀의 "녹조일 로짓"을 출력하고(`(B,1,H,W)`),
`sigmoid` 를 거쳐 확률이 된다. 학습은:

1. 예측 확률과 정답 `y`(0/1)의 **차이(손실)**를 계산하고,
2. 그 손실을 줄이도록 역전파로 가중치를 조금씩 수정한다.
3. `mask=0` 인 픽셀(255·무효)은 손실에서 **완전히 제외** → 잘못된 정답으로 학습하지 않는다.

즉 사람이 칠한 라벨의 경계·모양을 모델이 밴드 패턴과 연결지어 일반화한다.
날짜가 다른(=학습에 없던) 촬영일에서도 맞히면 제대로 배운 것이다.

---

## 4. 클래스 불균형 — 왜 정확도(accuracy)를 보면 안 되나

수면 대부분은 배경이고 녹조는 소수(전체의 몇 %)다. 이런 불균형에서는:

- **정확도(accuracy)는 함정**: "전부 배경"이라 찍어도 95%+ 가 나온다. 무의미.
- 그래서 **녹조(양성) 클래스 기준 지표**를 본다:
  - **IoU**(교집합/합집합) — 세그멘테이션의 표준 척도. 이 프로젝트의 **주 지표**.
  - **F1 = Dice** — precision·recall 조화평균.
  - **precision**(오탐 적음) / **recall**(누락 적음) — 트레이드오프 파악용.
- **손실도 불균형에 강한 조합**: `BCEWithLogits + Dice`.
  - BCE 는 픽셀별 분류, Dice 는 영역 겹침(소수 클래스에 강함). 둘을 더해 안정적.
  - 필요하면 `--pos-weight` 로 양성 픽셀 가중을 올려 recall 을 끌어올린다.
- **분할은 촬영일 단위**: 같은 촬영일 픽셀이 train·val 에 섞이면(무작위 분할)
  물빛·조도가 비슷해 **성능이 부풀려진다**(누수). 반드시 날짜로 나눈다.
- 평가 임계 τ 는 **검증셋에서만** 고른다(test 에서 고르면 누수).

---

## 5. 두 모델 — U-Net vs Attention U-Net

| | U-Net | Attention U-Net |
|---|---|---|
| 구조 | encoder-decoder + skip | 위 + skip 에 **attention gate** |
| 파라미터 | ~31.0–31.4M | ~31.4–31.9M |
| 특징 | 가볍고 안정적인 베이스라인 | 관심 영역(경계·미세 녹조) 강조 학습 |
| 언제 | 먼저 돌려 기준 잡기 | 잡음 많은 수면에서 recall 개선 노릴 때 |

입출력 규약은 동일: 입력 `(B,5,H,W)` → 출력 `(B,1,H,W)` 로짓.
`--model unet` / `--model attunet` 로 선택. (상세는 `README.md`)

---

## 6. 학습 실행 — 단계별

**0) 환경**
```bash
cd C:\Users\ssung\Documents\repos\kwater-drone-multispectral-chla-mapping
pip install torch numpy            # (repo 의 .venv 사용 권장)
```

**1) 스모크 테스트 — 모델부터 확인**
```bash
python src/models/unet.py
python src/models/attention_unet.py
```
→ `(2,5,256,256) → (2,1,256,256)`, 파라미터 ~31M 출력되면 정상.

**2) 학습 — U-Net 베이스라인**
```bash
python src/models/train_unet.py --root ./dataset --model unet --epochs 50 --crop 512 --batch 4
```
- 촬영일 단위로 train/val 자동 분할(가장 최근 날짜가 val). 지정하려면 `--val-dates 20231006`.
- 매 에폭 `loss / IoU / F1 / precision / recall` 출력, **val IoU 최고** 체크포인트를
  `checkpoints/best_unet.pt` 로 저장(채널 통계·val 날짜 포함).

**3) 학습 — Attention U-Net 비교**
```bash
python src/models/train_unet.py --root ./dataset --model attunet --epochs 50 --val-dates 20231006
```

**4) 불균형 조정(선택)**: recall 이 낮으면
```bash
python src/models/train_unet.py --root ./dataset --model unet --pos-weight 5
```

**5) 데이터 공유(선택)**: `push_dataset_to_hf()` 로 비공개 HF repo 업로드,
클러스터에서 `load_dataset_from_hf()` 로 로드.

---

## 7. 파일 한눈에

| 파일 | 용도 |
|---|---|
| `unet.py` | U-Net 모델 |
| `attention_unet.py` | Attention U-Net 모델 |
| `__init__.py` | `from models import UNet, AttentionUNet` |
| `train.py` | 데이터셋·손실·평가·학습 루프·HF 연동 |
| `README.md` | 모델 입출력 규약·사용 예 |
| `GUIDE.md` | 이 문서 |
