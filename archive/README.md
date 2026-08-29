# archive/ — 물러난 것들

**삭제가 아니라 이동입니다.**

---

## v7 로 합치면서 옮긴 것 (2026-08-20)

버전 폴더 다섯(`v1` `v3` `v4` `v5` `v6`)이 나란히 있었는데, **버전 다섯이 돌던 게 아니라
파이프라인 하나가 폴더 다섯에 흩어져** 있었습니다 — v5 는 `v3/compose` 를 그대로 부르고,
v6 는 v4 를 환경변수 둘로 부르는 껍데기였습니다. 계보가 아니라 **단계**로 다시 묶은 것이
`v8/` 이고, 아래가 그때 여기로 온 것들입니다.

| 무엇 | 왜 물러났나 |
|---|---|
| `v1/tools/sfm.py` · `mosaic.py` | `v3/pose/` 에 이미 사본이 있었다 (718→731줄 · 1080→1072줄). 살아남은 쪽이 `v8/pose/` 다 |
| `v1/tools/` 자체 모자이크 계열<br>(`make_map` `map_figure` `map_scene` `mosaic_scene` `mosaic_check` `mosaic_fig` `make_rgb_batch`) | `v8/compose/` 가 대체한다 |
| `v1/tools/` 보고·HF 도구<br>(`eval_all` 은 제외 — `v8/learn/` 으로 갔다) | 쓰이지 않는다. 되살리려면 그대로 꺼내 쓰면 된다 |
| `v1/scripts/infer_frames.py` · 지도 스크립트 | `v8/detect/infer.py` 가 대체한다 |
| `v1/greenalgae/mapping.py` · `mosaic.py` | 위와 같다. `model.py` 는 `v8/detect/` 로, `dataset·losses·metrics` 는 `v8/learn/` 으로 갔다 |
| **`v3/learn/`** · `v3/notebooks/` | map-tool 반사율로 **재학습**하려던 코드. 그 굽기가 물러나(§1·§3) 결과 모델을 끼울 자리가 없다 |
| `v3/build.py` · `v3/serve.py` | `v8/build.py --frames` · `v8/view.py` 로 흡수 |
| `v4/paths.py` · `v5/paths.py` · `v6/paths.py` | 경로 상수가 네 벌이라 갈려 있었다 (뷰어는 `v3/out`, 서비스는 `v5/out` 을 봤다). `v8/paths.py` 한 벌 |
| `v6/build.py` · `v6/serve.py` · `v6/__init__.py` | v4 를 환경변수로 부르던 껍데기. `--primary ai` 손잡이 하나가 됐다 |

**되살리는 법**은 그대로입니다 — 폴더를 꺼내 두고 임포트 경로만 `v8.*` 로 맞추면 됩니다.
굽기 산출이 바뀌지 않았다는 것은 대조로 확인했습니다: 20230831 을 다시 구워
`score.tif` · `chla.tif` · `map_rgb.tif` · `meta.json` 이 **바이트 동일**, 같은 캐시
조건에서 `ai.tif` · `ai_prob.tif` 도 **바이트 동일**입니다.

---

## v3 로 정리하던 때 (2026-08-12 ~ 13)

여기 남아 있던 것은 `v2/` · `models/` · `v3/label/` 셋이었습니다.
2026-08-12 에 v3 로 정리하면서 옮겼고, **2026-08-13 에 v1 을 루트로 되돌렸습니다.**

---

## 되돌린 것 (2026-08-13)

`v1` 파이프라인을 다시 살렸습니다. 옮길 때 약속한 대로 **그대로 되돌리기만** 했고
계산은 한 줄도 건드리지 않았습니다. 고친 것은 **묵은 경로 세 가지뿐**입니다 (아래).

| 되돌린 것 | 어디에서 | 어디로 |
|---|---|---|
| `v1/` (전처리 · 라벨링 웹앱 · 학습/추론 · 자체 모자이크) | `archive/v1/` | `v1/` |
| 노트북 (`common/` `v1/` `v2/` `_archive/`) | `archive/notebooks/` | `notebooks/` |
| 학습 산출 체크포인트 | `archive/runs/` | `runs/` |
| 데이터셋 3종 · 재라벨 전 백업 | `archive/dataset*/` `archive/_edit_before_.../` | 루트 |
| 평가 보고 · 프레임 RGB | `archive/report*/` `archive/rgb/` | 루트 |
| 실행기 | `archive/라벨링.bat` `archive/전처리.bat` | 루트 |

v1 코드는 **자기가 `<저장소>/v1/` 에 있다고 보고** `ROOT/dataset` · `ROOT/runs` ·
`ROOT/data` 를 찾습니다 (`v1/tools/preprocess.py` 등의 `ROOT = os.path.dirname(...)`).
`archive/` 밑에 있는 동안은 그 `ROOT` 가 `archive/` 로 잡혀 어긋나 있었습니다 —
그래서 데이터도 함께 되돌렸습니다. v3 라벨링 앱도 `runs/` 와 `report/` 를 루트에서
찾고 있었으므로(`v3/label/server.py`) 이 이동으로 그쪽 경로도 맞아떨어집니다.

### 되돌리면서 고친 것 — 묵은 경로 세 가지

archive/ 로 간 것과는 무관하게, **원래 어긋나 있던** 것들입니다. 되살려 돌려 보니 드러났습니다.

| 어디 | 무엇이 틀렸나 | 어떻게 고쳤나 |
|---|---|---|
| `v1/tools/webapp.py` | `SUSPECTS` · `REPORT` · `RAW` 가 `os.path.dirname(HERE)` 라 `v1/report` 를 봤다. `tools/` 가 루트에 있던 시절 기준이고, v1/ 로 옮길 때 `MODELS` 만 고쳐졌다 | `PROJECT`(저장소 루트) 기준으로 통일 — '의심' 탭과 평가 이미지가 다시 열린다 |
| `preprocess.py` · `mosaic*.py` · `make_rgb_batch.py` | raw 기본 경로가 `ROOT/data` 라 `data/<촬영일>` 을 찾았다. raw 이사가 끝나 실제로는 `data/raw_kwater/daecheong_hoenam_2022/<촬영일>` 이다 | 새 위치를 후보 맨 앞에 두었다 (옛 위치도 그대로 본다) — 24 촬영일이 다 잡힌다 |
| `v1/tools/mosaic.py` | 한국어 콘솔(cp949)에서 `--help` 조차 `UnicodeEncodeError` 로 죽었다 (도움말의 `—`) | 다른 파일과 같은 `sys.stdout.reconfigure` 가드를 넣었다 |

> `dataset/` (재검수 12일)은 2026-08-12 에 지웠다가 2026-08-27 에 raw 에서 다시 만들었습니다
> (`v8/learn/preprocess.py` + `data/labels_reviewed/`). 절차는 [DATASETS.md](DATASETS.md).

**되살렸다고 v3 가 물러난 것은 아닙니다.** 두 방사보정은 값이 다르고(아래 §1),
섞으면 안 됩니다. v3 산출(`data/dataset_v3/`)은 2026-08-27 에 지웠습니다 — 필요하면
`archive/v3/algae_ortho/reflect.py` 로 다시 만듭니다.

---

## 물러난 것 (2026-08-13) — v3 라벨링 앱

`v3/label/` 과 실행기 `라벨링v3.bat` 을 옮겼습니다. **라벨링은 v1 한 벌만 씁니다.**

| 옮긴 것 | 어디에서 | 어디로 |
|---|---|---|
| v3 라벨링 웹앱 | `v3/label/` | `archive/v3/label/` |
| 실행기 | `라벨링v3.bat` | `archive/라벨링v3.bat` |

### 왜

v3 판은 `v1/tools/webapp.py` 를 가져와 **세 군데만** 갈아끼운 것입니다 (데이터 폴더 ·
전역 임계값 · `BAND_SCALE`). 칠하는 법도 단축키도 3-상태 규칙도 같습니다. 즉 같은
라벨링 앱이 두 벌이고, 한쪽만 고치면 갈라집니다 — v6 가 화면·경보 코드를 복사하지 않고
v4 것을 부른 것과 같은 이유입니다 (`v6/README.md`).

한 벌만 남긴다면 v1 쪽입니다. **판정을 내리는 모델이 v1 스케일로 학습됐고**(위 §1),
v5·v6 가 그 위에서 돕니다. v3 방사보정으로 다시 학습하는 일은 `v3/learn/` 에서
진행 중이고, 그쪽이 정답지를 다시 굽는 것은 앱이 아니라 `v3/learn/build.py` 입니다.

### 없어진 손잡이 하나 — 임계값을 눈으로 고르기

v3 앱의 슬라이더와 **[12일 전체 다시 굽기]** 버튼이 같이 물러났습니다. 그 버튼이 하던
일은 `v3/learn/build.py --relabel --threshold <값>` 을 부르는 것뿐이라, 명령으로 그대로
남아 있습니다.

```bash
python v3/learn/build.py --relabel --threshold 0.0921   # 12일 2,673캡처를 같은 기준으로
```

사람이 칠한 `edit` 는 여기서도 안 건드립니다. 잃은 것은 **값을 바꿔 가며 눈으로 보는
것**뿐입니다 — 되살리려면 아래 경로 한 줄을 고쳐야 합니다.

### 되살릴 때 고칠 것 — 경로 한 겹

`archive/v3/label/server.py` 는 자기가 `<저장소>/v3/label/` 에 있다고 보고 저장소 루트를
`dirname(dirname(HERE))` 로 잡습니다 (`RAW` · `REPORT` · `MODELS` · `SUSPECTS`).
`archive/` 밑에서는 그것이 `archive/` 로 잡혀 어긋납니다 — v1 을 되돌릴 때와 같은
증상입니다 (위 §되돌린 것). **코드는 옮기기만 하고 한 줄도 안 고쳤습니다.**
제자리(`v3/label/`)로 되돌리면 그대로 맞습니다.

`ROOT = data/dataset_v3` 는 cwd 기준이라 저장소 루트에서 실행하는 한 그대로입니다 (그 폴더는 2026-08-27 에 지웠으므로 먼저 다시 만들어야 합니다).

---

## 여기 남은 것

| 폴더 | 무엇 | 왜 남았나 |
|---|---|---|
| `v2/` | 절대 반사율 (정식 방사보정 + 반사판 + 표면반사 보정) | 아직 파이프라인에 안 붙었다 (아래 §2) |
| `models/` | U-Net · Attention U-Net 의 **옛 사본** | 현행 정의는 `v1/greenalgae/model.py` 다 |
| `v3/label/` | v3 라벨링 웹앱 + `라벨링v3.bat` | 라벨링은 v1 한 벌만 쓴다 (위 §물러난 것) |

---

## 1. v1 방사보정이 왜 물러났나 — 실측 (2026-08-12)

v1 `make_algae_labels.to_reflectance` 는 이렇게 계산합니다.

```python
L = (BandSensitivity / gain) * (DN - BlackLevel) / exposure
ρ = L / E * 1e-5                     # 비네팅 생략
```

주석에는 **"이 카메라는 표준 방사보정계수가 메타에 없어 BandSensitivity 로 상대보정"** 이라
적혀 있는데, 원본 XMP 를 열어 보면 **있습니다**.

```
MicaSense:RadiometricCalibration = [7.412e-05, 7.271e-08, -3.435e-05]
Camera:VignettingPolynomial      = [-1.529e-04, 1.826e-06, ...]
```

없어서 못 쓴 게 아니라 있는데 안 쓴 것이고, 그 대가가 두 가지입니다.

### ① 밴드 묶는 계수가 22.3% 다르다 — NDCI 전체 폭만큼

| 밴드 | a1 정규화 (v3) | BandSensitivity 정규화 (v1) |
|---|---|---|
| Red | 2.2641 | 0.4417 |
| RedEdge | 2.5687 | 0.3893 |

```
RE/Red        v3 1.1346    ↔    v1 0.8814      (-22.3%)
같은 DN 이면    NDCI +0.0630  ↔       -0.0630     차이 0.1261
```

NDCI 의 p10~p90 폭이 **0.1258** 이니 두 방식의 차이가 신호 전체 폭과 같습니다.
그리고 v1 산출은 물 화소 Green 이 **1.090** 으로 반사율 상한 1 을 넘습니다.

### ② 비네팅 생략의 대가가 밴드마다 다르다

```
Red      모서리/중앙 1.341
RedEdge  모서리/중앙 1.481      ← 밴드마다 다르다
```

그래서 RE/Red 비율 자체가 화면 위치에 따라 흔들립니다 — 모서리에서 NDCI 가 **+0.0512**,
프레임 내 최대 진폭 **0.0542** (NDCI 폭의 43%). 상수 오프셋보다 나쁩니다.
위치에 따라 변하니 나중에 보정할 수 없고, 겹친 프레임마다 값이 달라 이음매가 생깁니다.

### 그래서 되살렸다

**1차 학습 모델(U-Net · Attention U-Net)이 v1 스케일에서 학습됐습니다.**
그 판정을 쓰려면 v1 전처리가 필요합니다 — 위 '되돌린 것' 이 그것입니다. 재학습 때 바꿔야 할 것은
`v3/algae_ortho/` 가 온 브랜치의 `map/docs/1차학습모델.md` §4 에 정리돼 있습니다.
`runs/base_6ch`(로컬 6채널)는 프레임별 표준화라 어느 쪽이든 받습니다.

---

## 2. v2 는 왜 안 붙었나

v2 `radiometry/` 는 패널 기반 **절대** 반사율까지 가고 `glint/` 는 표면반사를 다룹니다 —
v3 보다 앞선 부분입니다. 다만 **밴드 정합을 하지 않습니다**
(`v2/radiometry/reflectance.py`: *"밴드 정합은 여기서 하지 않는다. 방사보정과 기하보정은
별개 단계다"*). NDCI 는 RedEdge/Red 비율이라 정합 없이는 값이 통째로 틀어집니다.

붙이는 방법과 체크리스트는 `v3/compose/source.py` 머리말에 있습니다 —
빌더 하나 등록하면 `v3/build.py --frames v2` 로 돌아갑니다.

---

## 3. v3 로 옮겨간 것

| 옮긴 것 | 어디로 |
|---|---|
| `v1/tools/mosaic.py` 의 프레임 메타·카메라 모델 (105줄) | `v3/capture.py` — 식은 그대로, 결과 일치 확인 |
| `v1/tools/sfm.py` · `mosaic.py` (6dof 자세 솔버) | `v3/pose/` — 자세는 여전히 이걸로 푼다 |

자세 산출물 `sfm/<날짜>/poses.npz` 는 루트의 `sfm/` 에 그대로 있습니다 (v3 의 입력).

---

## v9(녹조누리)로 화면을 합치면서 옮긴 것 (2026-08-25)

화면이 둘이었습니다 — `v8/serve.py`(:8012)와 `v9/serve.py`(:8014). 한동안 나란히 두고
견줬는데, 녹조누리가 옛 화면이 하던 일을 전부 하게 되면서 둘을 둘 이유가 없어졌습니다.
**두 화면이 같은 자료를 다르게 보여 주면 상황실이 어느 쪽을 믿을지 정할 수 없습니다.**

| 무엇 | 어디로 갔나 |
|---|---|
| `v8/serve.py` · `v8/service/app/` · `v8/service/api/` | `v9/` 가 대체. **`v8/service/` 의 나머지(`grade` `methods` `alert` `ops` `index`)는 그대로 살아 있고 v9 가 import 합니다** — 눈금이 두 벌이 되면 안 되기 때문입니다 |
| `bat/녹조대응.bat` | `녹조누리.bat` (+ 뷰어는 `진단뷰어.bat` 으로 따로 뗌) |
| `bat/전처리.bat` | 라벨링 앱 — 「전처리 간격」 슬라이더(1~8, 기본 4)가 `--stride` 를 대신합니다 |
| `bat/녹조스컴.bat` | 녹조누리 「대응」 탭의 **놓친 스컴 되찾기**. `v8/scum/apply.py` 를 하위 프로세스로 그대로 부릅니다 (`v9/api/jobs.py`) |

### 되살리려면

`v8/serve.py` 와 `service/app` · `service/api` 를 원래 자리로 되돌리고, `v8/paths.py` 에
`APP_DIR`(= `service/app`)과 `PORT`(8012/8013)를 다시 넣으면 그대로 돕니다. 자료 경로와
눈금은 하나도 안 바뀌었습니다.

`.bat` 셋은 그대로 꺼내 루트에 두면 됩니다 — 다만 `녹조대응.bat 뷰어` 는 `진단뷰어.bat`
과 겹칩니다.
