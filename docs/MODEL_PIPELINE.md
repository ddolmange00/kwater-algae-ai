# 레거시 코드 기록 — `greenalgae/` + `scripts/` (커밋 `e70b06a` 기준)

> ## ⚠️ 아래 파일들은 작업 트리에서 **제거됐다.** 이 문서가 유일한 기록이다.
>
> | 제거된 것 | 왜 |
> |---|---|
> | `scripts/make_dataset.py` | 경로가 깨져 있고(2023년 폴더), **수식이 `scripts/` 안에 있었다** (§0 위반) |
> | `scripts/compare_png.py` · `fix_preview.py` | 레거시 npz 규격을 읽는다 |
> | `notebooks/01·02·03·10 · run_all_demo · run_compare_and_push` | 레거시 npz 파이프라인 |
> | `results/` 전체 (`comparison.csv` · `summary.md` · `curves.png` · `samples.png` · `metrics_*.csv`) | **val R² 0.995 를 프로젝트 성과처럼 보이게 한다.** 실제로는 수식 재현도다 (§5에 표 보존) |
>
> **필요하면 커밋 `e70b06a` 에서 꺼낼 수 있다.**
> `make_dataset.py` 의 EXIF 방사보정 로직은 **`tools/` 전처리의 출발점**으로 쓸 값어치가 있다 (§1).
>
> HF 에 올라간 레거시 체크포인트(2023년 4모델)는 **헤드 키가 달라 새 모델에 못 올린다**
> (`head_water.*` → `heads.water.*`, concat 제거). 폐기하고 새로 학습한다.

---

> 이 문서는 **기존 코드가 무엇을 했는지에 대한 사실 기록**이다.
> 앞으로의 설계는 **`docs/DESIGN.md`**를 따른다.
>
> 기존 코드는 "U-Net을 이런 식으로 쓴다"를 보여주는 예시로 작성된 것이며,
> 정답을 **정제되지 않은 NDCI 수식값**으로 두었기 때문에 `results/`의 지표(val R² 0.995)는
> **"수식 재현도"**이지 녹조 탐지 정확도가 아니다.
>
> R² 0.995가 나온 직접적 원인은 두 가지다.
> ① `head_index`가 원본 입력 `x`를 concat으로 직접 받아 **나눗셈 지름길**로 NDCI를 뽑았다.
> ② 정답이 수식 그대로라 **오인식까지 충실히 재현**했다.
>
> 새 설계에서는 정답이 **"수식 초안을 사람이 육안으로 고친 것"**으로 바뀌고, concat이 제거된다.
> 사람은 **지우고(오인식) · 살리고(스컴) · 올린다(지수 오프셋)** — `docs/DESIGN.md` §3.
> **수식은 초안을 깔아주는 도구일 뿐, 정답이 아니다.**

---

## 흐름

```
원본 5밴드 TIFF
   │  scripts/make_dataset.py <날짜>
   ▼
dataset/<날짜>/IMG_XXXX.npz     x=5밴드raw(uint16), y=NDCI라벨(float16), cal=보정계수
   │  scripts/train.py
   ▼
runs/<label>/best.pt · metrics.csv        ※ gitignore
   │  scripts/infer.py
   ▼
preds/<label>/IMG_XXXX_pred.npy
   │  notebooks/run_compare_and_push.ipynb
   ▼
results/comparison.csv · summary.md · curves.png · samples.png
   │  notebooks/18_export_models_to_hf.ipynb
   ▼
HuggingFace: <계정>/kwater-greenalgae-models  (private)
```

---

## 1. 데이터셋 — `scripts/make_dataset.py`

```bash
python scripts/make_dataset.py 20230814
```

경로가 하드코딩돼 있다. **현재 깨진 상태**다.
```python
ROOT = r"D:\수자원공사_프로젝트\(대청회남) 2023년 다중분광영상"   # 존재하지 않음
OUT  = rf"D:\수자원공사_프로젝트\dataset\{DATE}"
```
연도도 다르다 — 레포 원본은 **2022년**(`data/raw_kwater/daecheong_hoenam_2022/`)이고,
HF에 올라간 4모델은 **2023년** 데이터로 학습됐다.

### 하는 일

1. **밴드 경량 방사보정** (EXIF 기반) — 재사용 가치 있음
   ```
   rad = (DN − BlackLevel) / (ExposureTime × ISO/100)
   ```
   보정계수 `cal`을 npz에 함께 저장해 추론 때 같은 보정을 재현한다.
2. NDWI로 물 분리 (`(G−NIR)/(G+NIR) > 0`)
3. 물에만 NDCI 계산 (`(RE−R)/(RE+R)`), 육지는 `NaN` → 이게 정답 `y`
4. npz 저장 + 미리보기 PNG

밴드 정합(RedEdge −27px), EXIF 캡처 매칭, 캘리브레이션 패널 제외는 **들어있지 않다.**

### npz 규격

| 키 | shape | dtype | 내용 |
|---|---|---|---|
| `x` | `(5, H, W)` | `uint16` | 5밴드 raw DN, `[B, G, R, RedEdge, NIR]` |
| `y` | `(H, W)` | `float16` | NDCI 값. 육지 = `NaN` |
| `cal` | `(5, 2)` | `float32` | `[BlackLevel, ExposureTime×gain]` |

---

## 2. 모델 — `greenalgae/model.py`

**2헤드.** 백본 하나에서 물마스크와 지수를 동시에 뽑는다.

```python
return self.head_water(d1), self.head_index(torch.cat([d1, x], 1))
```

`head_index`는 디코더 특징에 **원본 입력 `x`를 concat**해 1×1 conv 2개를 태운다.
정답이 `x`의 두 채널(R, RedEdge)로 결정되는 값이므로, 이 경로가 **나눗셈 지름길**이 된다.
백본은 아무것도 안 배워도 된다. **val R² 0.995의 정체가 이것이다.**
→ 새 설계는 이 concat을 제거한다. **`x`를 끊어야 AI가 자기 함수를 찾는다** (`docs/DESIGN.md` §6).

정규화는 GroupNorm.

### 3개 아키텍처 — `get_model(name, in_ch, base)`

| name | 구조 |
|---|---|
| `unet` | 4단 인코더/디코더 + bottleneck |
| `attunet` | skip에 Attention Gate |
| `hrnet` | /1·/2·/4 병렬 분기 유지 후 융합 (파라미터 적음) |

**모델 구현 자체는 그대로 재사용 가능하다.** 헤드와 정답만 바꾸면 된다.

---

## 3. 학습 — `scripts/train.py`

```bash
python scripts/train.py --data ./dataset/20230814 --model unet --base 64 \
  --epochs 200 --patch 384 --bs 8 --lr 1e-3 --out runs/unet64
```

| 인자 | 기본값 |
|---|---|
| `--model` | `unet` (`unet`/`attunet`/`hrnet`) |
| `--base` | 32 |
| `--epochs` | 60 (실제 학습은 200) |
| `--patch` | 384 |
| `--bs` | 8 |
| `--lr` | 1e-3 (AdamW, wd 1e-4, CosineAnnealing) |
| `--mse-weight` | 10.0 |
| `--patience` | 0 (조기종료 없음) |

**손실**
```python
loss = water_loss(w_logit, mask) + 10.0 * masked_mse(idx, y, mask)
#      └─ BCE + Dice (NDWI 마스크)   └─ 물 영역 MSE (NDCI 값)
```

**증강** — 랜덤 크롭, 좌우/상하 뒤집기, 90° 회전. 분광값을 건드리는 증강 없음 (올바름).

**AMP** — Ampere 이상 bf16, 아니면 fp16+scaler.

**체크포인트** — 매 에폭 `last.pt`, `val_mse` 개선 시 `best.pt`.
`{"model", "opt", "epoch", "best", "base", "arch"}` — `arch`/`base`가 있어 로드 시 재구성 가능.

**분할** — `dataset.py`의 `split_files()`가 무작위 순열. 드론 중복도(70~80%) 때문에
인접 프레임이 학습/검증에 갈린다. → 새 설계는 날짜 단위 10/1/1 (`docs/DESIGN.md` §7).

---

## 4. 추론 — `scripts/infer.py`

```bash
python scripts/infer.py --ckpt runs/unet64/best.pt --data ./dataset/20230814 \
  --out preds/unet64 --tta --png
```

1. 체크포인트의 `arch`/`base`로 모델 재구성 → 가중치 로드
2. npz의 `x`, `cal`로 학습 때와 동일한 정규화 재현
   ```python
   rad = (raw - cal[:,0]) / cal[:,1]
   x   = clip(rad / 3.0e7, 0, 4)          # SCALE = 3.0e7
   ```
3. `w_logit, idx = model(x)` → `water = sigmoid(w_logit) > 0.5`
4. `pred = np.where(water, idx, np.nan)` (육지 = NaN) → `.npy` 저장

**`--tta`** — 좌우/상하 뒤집기 4종 평균. **재사용 가치 있음.**

**타일링/스티칭 없음** — 이미지 전체를 한 번에 forward한다 (학습은 384 패치).
fully-convolutional이라 동작은 하지만 수용영역 문맥이 달라진다.

---

## 5. 결과 · 배포

### `results/` (git 추적)

| 파일 | 내용 |
|---|---|
| `comparison.csv` | `label, model, base, best_val_r2, best_val_iou, epochs, overall_r2, overall_iou, params_M` |
| `summary.md` | 위 표 + best |
| `curves.png` / `samples.png` | 학습곡선 / 예측 비교 |
| `metrics_<label>.csv` | 모델별 에폭 로그 |

현재 값 (200 에폭, `20230814`, **정답 = NDCI 수식**):

| 구성 | arch | base | val R² | val IoU | param |
|---|---|---|---|---|---|
| `unet` | unet | 32 | 0.9869 | 0.9839 | 7.76M |
| `unet64` | unet | 64 | 0.9950 | 0.9914 | 31.04M |
| `attunet` | attunet | 32 | 0.9878 | 0.9821 | 7.85M |
| `hrnet` | hrnet | 48 | 0.9890 | 0.9882 | 1.45M |

**이 R²는 수식 재현도다.** 녹조 탐지 정확도가 아니다.
(`hrnet`이 파라미터 1/21로 거의 같은 점수를 내는 것이 방증이다.)

### HF 업로드/다운로드 — `notebooks/18_export_models_to_hf.ipynb`

`runs/<label>/best.pt`는 gitignore라 GitHub에 없다. 이 노트북으로 HF에 올리고 받는다.
repo: `<계정>/kwater-greenalgae-models` (**private** — 본인 토큰 로그인 필요).

```python
from huggingface_hub import snapshot_download
import torch, sys
sys.path.insert(0, '<프로젝트 루트>')
from greenalgae.model import get_model

path = snapshot_download('<계정>/kwater-greenalgae-models', repo_type='model')
ck = torch.load(f'{path}/unet64/best.pt', map_location='cpu')
model = get_model(ck['arch'], 5, ck['base'])
model.load_state_dict(ck['model']); model.eval()
```

---

## 6. 코드 리뷰에서 추가로 발견한 결함

위 항목들 외에, 코드를 직접 읽으며 찾은 것들이다. 재작성 시 반복하지 말 것.

### `greenalgae/dataset.py`

**입력 표준화가 사실상 없다.** `SCALE = 3.0e7` 나눗셈 하나가 전부다.
주석은 *"BatchNorm이 잔여 스케일 처리"* 라고 돼 있지만 **모델은 GroupNorm을 쓴다.**
GroupNorm은 입력을 표준화하지 않는다. 주석이 틀렸고, 채널별 mean/std 표준화가 빠져 있다.

**하한 0 클립이 음의 반사율을 뭉갠다.**
```python
np.clip(rad / SCALE, 0.0, 4.0)     # ← 하한 0
```
그림자·흑수 화소는 블랙레벨 차감 후 음수가 되는데 전부 0으로 붙어버린다.

**에폭당 이미지 1장에서 패치 1개만 뽑는다.** `__len__`이 파일 수라서다.
180장이면 에폭당 180패치. 200에폭을 돌려도 이미지당 200패치뿐이라 데이터를 극히 적게 소비한다.
희소 영역 대응 샘플링도 없다.

### `scripts/train.py`

**`best.pt`에 저장되는 `best` 값이 한 스텝 뒤처진다.** (실제 버그)
```python
ck = {..., "best": best, ...}      # ← best 갱신 '전'에 딕셔너리를 만든다
torch.save(ck, "last.pt")
if vmse < best:
    best = vmse                    # ← 여기서 갱신
    torch.save(ck, "best.pt")      # ← ck["best"]는 아직 옛날 값
```
`best.pt`에서 resume하면 `best`가 직전(더 나쁜) 값으로 복원된다.

**best 갱신 기준이 `val_mse`(회귀 오차)다.** 새 설계는 **val IoU** 기준이어야 한다 —
사람이 만든 값은 노이지하고, 마스크가 훨씬 일관되기 때문이다 (`DESIGN.md` §5).

**학습은 384 패치, 검증은 전체 이미지 forward.** 수용영역 문맥이 달라진다.

**손실 가중치가 거꾸로다.** `loss = water_loss + 10.0 * masked_mse` 로 **지수 쪽에 10배**를 준다.
"있다/없다"는 사람끼리 잘 맞고 "얼마나 짙다"는 안 맞는다. **마스크에 무게를 실어야 한다** (`DESIGN.md` §5·§7).
그리고 MSE는 이상치에 끌려간다 → **Huber**로 바꾼다.

`torch.cuda.amp.autocast` / `GradScaler` 는 torch 2.4+ 에서 deprecated 경고를 낸다.

### `scripts/make_dataset.py`

**경로가 하드코딩돼 있고 존재하지 않는다** (2023년 폴더). 현재 깨진 상태다.

**K-water가 이미 준 것을 다시 계산한다.** `ndwi_b.tif`(물마스크)가 `Analysis/`에 있는데
NDWI를 새로 계산한다. `All.tif`(5밴드 반사율 정사모자이크)의 존재도 몰랐다. → `DATA.md` 참조.

밴드 정합 · EXIF 캡처 매칭 · 패널 제외는 **들어있지 않다.**

---

## 7. 새 설계로 가져갈 것 / 버릴 것

| | |
|---|---|
| **가져갈 것** | EXIF 방사보정 · U-Net/AttUNet/HRNet 구현 · 학습 루프 골격 · AMP · TTA · HF 배포 |
| **바꿀 것** | 정답: NDCI 수식값 → **수식 초안을 사람이 고친 것** (지우기 · 살리기 · 올리기) |
| | 헤드: `head_index(cat([d1, x]))` → **`x` concat 제거** (지름길 차단) |
| | 손실: MSE 지수 10배 → **Huber, 마스크 쪽에 무게** |
| | 분할: 무작위 → **날짜 단위 10/1/1** (val 필수) |
| | best 기준: `val_mse` → **val IoU** |
| | 표준화: `SCALE` 나눗셈 → **채널별 mean/std (학습 날짜에서만)** |
| | 로더: 에폭당 이미지 1패치 → **이미지당 다중 패치 + 하드 네거티브 마이닝** |
| | 평가: 전체 R² → **`edit` 구역별** (지운 곳 FP율 · 살린 곳 Recall) |
| | 전처리: **패널 반사율 변환 · EXIF 캡처 매칭 · 캡처별 밴드정합** 추가 |
| **버릴 것** | `make_dataset.py` 전체 (경로·정답 정의·전처리 모두 새로 짬) |

**`results/`의 4모델 비교표(R² 0.99)는 새 설계와 비교 불가하다.** 정답 자체가 다르다.
새 베이스라인은 `docs/DESIGN.md` §9의 A/B/C 절제 실험이다.

상세는 **`docs/DESIGN.md`**.
