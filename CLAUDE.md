# CLAUDE.md — K-water 드론 녹조 탐지 AI 프로젝트

> 이 파일은 Claude가 이 프로젝트에서 작업할 때 항상 따라야 하는 메인 지침입니다.
> 환경 세팅·실행 명령은 [README.md](README.md), 상세 설계·분석은 `문서/설계/`·`문서/분석/` 참조.
> (구 `제작 자료/녹조탐지_CV_사전준비_종합가이드.md` 는 저장소에 존재하지 않는다 — 드라이브에만 있음.)

## 응답 원칙 (가장 중요)

- **모든 응답은 한국어로.** 코드 주석도 한국어 우선.
- **사용자는 CV/딥러닝 입문자**(Python은 어느 정도 가능). 새 개념·라이브러리는 **왜 쓰는지부터** 짧게 설명하고, 전문용어는 처음 등장 시 풀어 쓴다. "당연히 알 것"으로 넘기지 않는다.
- **"전문가 되기"가 아니라 "돌아가는 파이프라인 1개"가 목표.** 항상 베이스라인 먼저, 점진 개선. 처음부터 복잡한 SOTA로 가지 않는다.
- 막연한 조언 대신 **실행 가능한 코드/명령**을 준다. 단, 되돌리기 어려운 작업(대용량 다운로드, 데이터 삭제/덮어쓰기)은 먼저 확인.

## 프로젝트 한눈에

| 항목 | 내용 |
|---|---|
| 과제 | 무인 드론 영상을 활용한 **녹조 탐지 AI 서비스 개발** (2026 공공기관 AI 챌린지, K-water) |
| 팀 | 학부생 4명 + 산학교수 + K-water 전문가 + 멘토 |
| 대상 수역 | **대청댐(대청호) / 대청회남, 금강 서화천** |
| 기간 | 총 10주 (6/25 OT → 9월 초 챌린지) |

### 핵심 과업 2가지
1. **다중분광 드론영상(2022~2023, 2개년) → Chl-a(클로로필-a) 분포도 맵핑.** 본질은 **의미 분할(Semantic Segmentation) + 점(현장 실측)–면(영상) 결합 회귀.**
2. **영상 오탐(빛 반사=sun glint 등) 판별·스크리닝** — "영상 오류탐지 최소화".

확장 비전: Physical AI(무인화), 부유물·비점오염원 탐지.

## 데이터 규약 (반드시 지킬 것)

- 센서: **MicaSense 5밴드 멀티스펙트럴 드론.** `All.tif`에 반사율 **0~1** 범위로 저장.
- **밴드 순서(절대 혼동 금지): `1=Blue → 2=Green → 3=Red → 4=RedEdge(717nm) → 5=NIR(840nm)`**
  - rasterio는 1-base 인덱스, numpy 배열로 읽으면 0-base. 변환 시 항상 명시적으로 확인.
- 원본 영상: 알집 `.egg` 압축, 연도별 34~42GB(총 ~76GB). 풀면 `All.tif` 등 GeoTIFF. **대용량이므로 타일 단위로 처리.**
- 현장 실측: `(대청회남) YYYY년 Chl-a 측정자료.xlsx` — 측정소 `대청댐5(대청호), 3008B30`, 경도 127°33′9.3″ 위도 36°25′59.2″, **월 1회 상층/중층/하층** 클로로필-a(㎎/㎥).
- 데이터 출처(Google Drive 폴더): `1i3u7b2Ynl8VekjRB3rku99eA424mxgxI`.

## 표준 분석 파이프라인

```
① 반사율 원본 (All.tif, 5밴드 0~1)
   ↓
② 수체 분리  NDWI = (Green − NIR)/(Green + NIR)   → ndwi_b.tif
   ↓  (boundary.tif 하천 경계로 분석 범위 제한)
③ 녹조 지수  NDCI = (RedEdge − Red)/(RedEdge + Red) → greenalgae.tif
   ↓
④ 결과 표출  legend.tif/png, colorbar.png
```
- 비학습 지수 baseline(NDWI 물마스킹 + NDCI 임계값) → 딥러닝(U-Net) 순으로 비교.
- 직접 선행연구: **최은영(2021)** 드론 다중분광 NDCI로 Chl-a 추정 R²=0.86.

## 기술 스택

- Python 3.11~3.12. 지리패키지(rasterio/GDAL) 많으면 **conda** 권장, 아니면 `uv`.
- 딥러닝: **PyTorch + segmentation-models-pytorch(smp) + Albumentations + OpenCV + NumPy/Pandas**.
- 지리: **rasterio, geopandas, shapely**. 시각화: matplotlib, folium.
- 첫 베이스라인: `smp.Unet(encoder_name="resnet34", encoder_weights="imagenet", classes=1)`.
- 손실: **Dice + Focal(또는 BCE)** (녹조 픽셀 소수 → 클래스 불균형).
- 평가지표: **녹조 클래스 IoU + Recall + Precision**(+보조 Dice). pixel accuracy는 불균형에서 무의미.
- 실험관리: **Weights & Biases(W&B)**. 데이터는 Git에 넣지 않는다(Drive/DVC).
- GPU 3단: **로컬**(RTX 5070 Ti Laptop 12GB·RAM 31GB) = 빠른 반복·전처리 검증·소규모 학습·데모 / **학교 GPU 대여** = 5000장 본 학습·하이퍼파라미터 스윕 / **Kaggle·Colab** = 백업.
  - 구 계획의 "Kaggle 주 30h 1순위"는 폐기 — 그 할당량을 전제로 실험 횟수·범위를 줄이지 않는다.
  - 새 병목은 연산이 아니라 **환경 재현**(로컬↔학교 GPU 패키지 버전)과 데이터 반입이다. 경로는 `ALGAE_FRAMES` 등 환경변수로, 하드코딩 금지.

## 반드시 피할 함정

1. **데이터 누수**: 같은 호수/날짜에서 자른 인접 타일이 train·test에 섞이면 성능 과대평가 → **장면(호수·날짜) 단위로 분할.**
2. **타일링**: 정사영상은 수만×수만 픽셀 → **512px 타일.** 추론 시 overlap+블렌딩.
3. **수면 반사(sun glint) 오탐**: glint 장면을 학습데이터에 포함 + **물 마스킹 먼저**(NDWI/경계).
4. **마스크 리샘플링은 항상 nearest**(INTER_NEAREST). 라벨에 보간 금지.
5. **지표 불일치**: 조류경보 법정기준=세포수(cells/mL), 드론 추정=클로로필-a(µg/L). 무엇을 추정하는지 명확히.

## 일정 (산출물 기준)

| 시점 | 마일스톤 |
|---|---|
| 7/13~16 | **EDA 발표(1차)** — 문제정의·데이터이해·접근방법·베이스라인 |
| 8/14 | **중간발표(2차)** — 모델링 비교·개선 |
| 8/29 | **PoC 발표** — 입력영상→분포도 데모(Streamlit/Gradio + 지도) |
| 9월 초 | 챌린지 경진대회 |

## 디렉토리 구조

> 2026-08-08 재정리. **코드 폴더는 영문, 문서 폴더는 한글** 원칙.

```
kwater-algae-ai/
├── README.md                  # 저장소 진입점 — 환경 세팅·실행 명령
├── CLAUDE.md                  # (이 파일) 메인 지침
├── .gitattributes             # *.bat 은 CRLF 강제 (LF 면 cmd 파싱 실패)
├── .claude/
│   ├── skills/algae-detection/SKILL.md   # 녹조 파이프라인 스킬
│   └── agents/                # 서브에이전트 4종
├── src/                       # ★ 파이프라인 코드
│   ├── models/                #   U-Net·AttentionUNet + train_unet.py (순수 PyTorch)
│   ├── scripts/               #   전처리·학습·맵핑 (train_smp.py = smp 기반) + chla_v2/
│   ├── kwater_refl/           #   반사율 보정 패키지 + STEP0~4 실행 bat
│   ├── analysis/              #   분석 실험 스크립트 (_paths.py 로 루트 자동 계산)
│   └── 환경테스트.py
├── apps/                      # 사람이 쓰는 웹 도구
│   ├── region_labeler/        #   물·육지·제외 영역 라벨러
│   └── algae_labeler/         #   녹조 유/무 라벨러 (구 녹조라벨링_도구)
├── 문서/
│   ├── 설계/ 분석/ 기획·발표/
│   ├── CV학습참고서/           #   11챕터 학습서 + Colab 실습
│   └── 참고자료/2018_낙동강/
├── 회의록/                     # 멘토·K-water 미팅, 수업 메모 (구 메모/·수업자료/)
├── 자료/                       # chla_실측.csv · 데이터 인벤토리 · 발표그림
├── notebooks/
└── data/                      # ★ git 추적 제외. 대용량 영상·라벨 (구조는 data/README.md)
```

**경로 규약**
- 코드는 `PROJ = <루트>` 기준. `src/scripts/*.py` 는 `os.path.dirname` **3번**, `src/analysis/*.py` 는 `from _paths import ROOT`.
- 파생 산출물은 전부 `data/03_derived/` 로 나간다 (구 `제작 자료/` 출력 경로는 폐기).
- 원본 프레임 위치는 환경변수 `ALGAE_FRAMES` 로 덮어쓸 수 있다 (기본 `data/01_raw/`).
- 구 `공식 자료/` 폴더는 `data/01_raw/` 로 통합. 오래된 분석 보고서의 경로 표기는 정리 이전 기준이다.

## 서브에이전트 활용 (`.claude/agents/`)

작업 성격에 맞는 에이전트에 위임한다:
- **algae-domain-expert** — 녹조 과학·조류경보제·선행연구·멘토미팅/발표용 도메인 Q&A.
- **remote-sensing-engineer** — rasterio/GDAL, NDWI·NDCI, 타일링, 수체·glint 처리, 좌표/맵핑.
- **segmentation-engineer** — smp U-Net 학습, 손실/지표, 데이터증강, W&B, 점-면 회귀.
- **cv-mentor** — CV/딥러닝 개념을 입문자 눈높이로 설명(코드를 대신 짜기보다 "이해"가 목적).

## 외부 도구 (설치된 플러그인)

- **fiftyone** — 이미지 타일+마스크 데이터셋 시각화·중복탐지·예측 평가(EDA·모델 평가에 활용).
- **huggingface-skills** — 사전학습 모델/데이터셋, SAM 반자동 라벨링.
- **context7** — PyTorch/smp/Albumentations/rasterio 최신 공식문서 조회(API는 추측 말고 조회).
- **duckdb-skills** — Chl-a xlsx/csv 데이터 SQL 분석.
