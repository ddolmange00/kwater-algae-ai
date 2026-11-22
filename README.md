# K-water 드론 녹조 탐지 AI

무인 드론 다중분광 영상으로 **대청호(대청댐·회남) Chl-a 분포도**를 만들고, **영상 오탐(빛 반사 등)을 걸러내는** 서비스.
2026 공공기관 AI 챌린지 · K-water 과제 · 팀 기전기전.

- 대상 수역 — 대청댐(대청호)·대청회남, 금강 서화천
- 센서 — MicaSense RedEdge-M 5밴드 (`1=Blue 2=Green 3=Red 4=RedEdge(717nm) 5=NIR(840nm)`, 반사율 0~1)
- 작업 지침은 [CLAUDE.md](CLAUDE.md), 도메인 본문은 [문서/](문서/) 참조

---

## 폴더 구조

| 폴더 | 내용 |
|---|---|
| [`src/`](src/) | 파이프라인 코드 — `scripts/`(전처리·학습·맵핑) · `kwater_refl/`(반사율 보정) · `analysis/`(분석 실험) |
| [`apps/`](apps/) | 웹 도구 — `algae_labeler/`(녹조 유무 라벨러) |
| [`문서/`](문서/) | `설계/` · `분석/` · `기획·발표/` · `CV학습참고서/` · `참고자료/` |
| [`회의록/`](회의록/) | 멘토·K-water 미팅, 수업 메모 |
| [`자료/`](자료/) | 실측 csv · 데이터 인벤토리 · 발표 그림 |
| [`notebooks/`](notebooks/) | 주피터 노트북 |
| [`data/`](data/README.md) | **git 추적 제외.** 대용량 영상·라벨. [드라이브](자료/드라이브_링크.md)에서 수령 → [data/README.md](data/README.md) 구조대로 배치 |
| [`최종시연/`](최종시연/0_먼저읽기.md) | 최종 시연 패키지 — 실행·4클래스 재학습·새 모델 오탐률/정답률 평가 |

---

## 환경 세팅 (새 PC에서 한 번만)

### 1. Python 설치

이 PC에는 아직 Python 이 없다. **Microsoft Store 버전은 쓰지 말 것**(경로 문제로 rasterio 등이 깨진다).

```bash
winget install --id Python.Python.3.12 -e --source winget
```

설치 후 터미널을 **새로 열고** 확인:

```bash
py -3.12 --version
```

### 2. uv 설치 (패키지 관리자)

`uv` 는 pip 보다 빠르고, `pyproject.toml` 에 적힌 패키지를 한 번에 맞춰준다.

```bash
winget install --id astral-sh.uv -e --source winget
```

### 3. 패키지 설치

```bash
uv sync --extra dl
```

`.venv/` 가 만들어지고 rasterio·geopandas·opencv **+ PyTorch(GPU)·smp·albumentations** 까지 한 번에 설치된다.

> `--extra dl` 을 빼면 딥러닝 패키지가 **제거된다.** `uv sync` 는 lock 에 없는 패키지를 정리하기 때문이다.
> torch 는 `pyproject.toml` 의 `[tool.uv.sources]` 로 **CUDA 12.8 인덱스**에 고정해 뒀다 —
> RTX 5070 Ti 는 Blackwell(sm_120) 이라 일반 PyPI 빌드로는 GPU 를 못 잡는다.

### 4. 확인

```bash
uv run python src/환경테스트.py
```

패키지 ✅ 16개 + `GPU 사용 가능` 이 뜨면 완료.

**설치 검증 완료 (2026-08-08)** — Python 3.12.10 · torch 2.11.0+cu128 · CUDA 12.8 ·
RTX 5070 Ti Laptop(11.9GB, sm_120) 인식 · smp U-Net GPU 순전파 정상.

---

## 표준 분석 파이프라인

```
① 반사율 원본 (All.tif, 5밴드 0~1)
   ↓
② 수체 분리   NDWI = (Green − NIR)/(Green + NIR)
   ↓  (boundary.tif 하천 경계로 분석 범위 제한)
③ 녹조 지수   NDCI = (RedEdge − Red)/(RedEdge + Red)
   ↓
④ 결과 표출   분포도 GeoTIFF · legend · colorbar
```

비학습 지수 baseline(NDWI 물마스킹 + NDCI 임계값) → 딥러닝(U-Net) 순으로 비교한다.

---

## 자주 쓰는 명령

> 모두 프로젝트 루트에서 실행. 데이터가 `data/` 에 있어야 동작한다.

```bash
uv run python src/scripts/build_ortho.py --all --dry         # raw → 정사영상 계획 확인
```
```bash
uv run python src/scripts/build_ortho.py --dates 20220819    # raw → 정사영상 1일 (16~31분)
```
```bash
uv run python src/scripts/build_algae_dataset.py 20220812   # 학습용 타일 생성
```
```bash
uv run python src/scripts/train_smp.py --smoke               # 1스텝 구조 검증
```
```bash
uv run python src/scripts/train_smp.py --epochs 12           # U-Net 학습 (smp)
```
```bash
uv run python src/scripts/predict_overlay.py                 # 예측 오버레이 패널
```
```bash
uv run python src/scripts/chla_v2/train_v2.py                # Chl-a 교차비행 LOFO-CV
```

**더블클릭 실행**

| 파일 | 하는 일 |
|---|---|
| `녹조라벨링_시작.bat` | 녹조 라벨링 웹앱 (`apps/algae_labeler`) |
| `녹조뷰어_실행.bat` | 녹조 분포도 웹 뷰어 |
| `src/STEP0_setup.bat` ~ `STEP4_apply.bat` | 반사율 보정 파이프라인 → [문서/설계/반사율보정_시작하기.md](문서/설계/반사율보정_시작하기.md) |

---

## 규칙

- **비밀정보를 코드에 넣지 않는다.** API 키는 환경변수 또는 `~/.kaggle/kaggle.json`.
- **데이터는 커밋하지 않는다.** `data/` 는 통째로 `.gitignore`.
- **배치파일은 CRLF + CP949.** LF 로 저장하면 cmd 가 파싱에 실패한다(`.gitattributes` 로 강제).
- **장면(호수·날짜) 단위로 train/test 분할.** 인접 타일이 섞이면 성능이 과대평가된다.
- **마스크 리샘플링은 항상 nearest.** 라벨에 보간 금지.

## 일정

| 시점 | 마일스톤 |
|---|---|
| 7/13~16 | EDA 발표(1차) — 완료 |
| 8/14 | 중간발표(2차) |
| 8/29 | PoC 발표 — 입력영상 → 분포도 데모 |
| 9월 초 | 챌린지 경진대회 |
