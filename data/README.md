# data/ — 데이터 폴더 (git 추적 제외)

대용량 데이터는 저장소에 넣지 않는다. 이 폴더는 git 에 **README 만** 올라가며,
내용물은 [구글 드라이브](../자료/드라이브_링크.md)에서 받아 채운다.

## 가장 중요한 규칙 — 남의 데이터와 우리 데이터를 섞지 않는다

| 구분 | 폴더 | 성격 |
|---|---|---|
| 🔒 **공공기관(K-water) 제공** | `00_reference/` · `01_raw/` | **읽기 전용. 절대 수정·덮어쓰기 금지.** 원본이 오염되면 되돌릴 방법이 없다 |
| ✏️ **우리가 만든 것** | `02_interim/` · `03_derived/` · `04_labels/` | 전부 재생성 가능. 마음껏 지우고 다시 만들어도 된다 |

**어떤 스크립트도 `00_`·`01_` 에 쓰기를 하지 않는다.** 산출물은 반드시 `02_` 이상으로 내보낸다.
읽기 전용 속성이 걸려 있으므로 실수로 덮어쓰면 오류가 나서 즉시 알아차릴 수 있다.

```
data/
├── 00_reference/    🔒 K-water 제공 참고자료 — 2018년 보고서.zip 등
├── 01_raw/          🔒 K-water 제공 원본 영상 (2022·2023년 다중분광, .egg 해제본)
│   ├── 20220812/          촬영일별 폴더
│   │   ├── Analysis/          All.tif · boundary.tif · greenalgae.tif · ndwi_b.tif
│   │   │                      legend.tif/png · colorbar.png  ← K-water 가 만든 결과물
│   │   ├── Blue/  Green/  Red/  RedEdge/  NIR/    밴드별 raw 프레임 IMG_*_N.tif
│   ├── 20220819/  20220831/  20221015/
│   └── 20230814/  20230816/  20230831/
├── 02_interim/      ✏️ 중간 산출물 — 정렬·보정된 프레임
├── 03_derived/      ✏️ 파생 산출물 (재생성 가능)
│   ├── 매칭표_2022.csv         점(실측)-면(영상) 매칭표
│   ├── algae_dataset_2022/     학습용 타일 (_x.npy · _label.npy · _valid.npy)
│   ├── Chla_분포도/             Chl-a 분포도 출력
│   └── 뷰어/                    웹 뷰어 (process_alltif.py 산출)
├── 04_labels/       ✏️ 라벨링 결과 (algae_labeler 산출)
└── 05_models/       ✏️ 학습된 모델 체크포인트
    ├── unet/            best.pt · last.pt · best.json · metrics.csv · dataset.json
    └── attunet/         (동일 구성)
```

## 1차 학습모델 (2026-08-08 수령)

팀원 4명이 각자 ~6개 촬영일을 라벨링해 합친 5,000장으로 학습한 모델.

| | UNet | AttUNet |
|---|---|---|
| val IoU (best) | 0.8794 | 0.8547 |
| val Dice | 0.9359 | 0.9217 |
| best epoch | 36 / 56 | 42 / 62 |
| 임계값 τ | 0.3 | 0.1 |
| 파라미터 | 7.76M | 7.85M |

- 아키텍처 = base 32 · depth 4 · ConvTranspose 업샘플 · 입력 5밴드 · 출력 1클래스
- 체크포인트 키(`e1.body`·`d1.body`·`head`)가 우리 코드와 다름 → 팀원 구현(HF `Haejyn/kwater-drone-multispectral-chla-mapping`)으로 학습됨
- **위 수치는 전부 검증셋(20220920·20230910) 기준.** 테스트셋(20220831·20230919) 평가는 아직 없음
- τ 를 에폭마다 검증셋에서 재탐색했으므로 낙관 편향 있음 — 최종 10에폭 평균은 0.866
- 체크포인트에 정규화 통계(`mean`·`std`)가 들어 있고, 그 값이 All.tif 반사율 범위와 맞지 않음 → **입력 스케일 확인 필요**

## 참고

- 코드는 `PROJ/data/...` 기준으로 경로를 잡는다. 폴더 이름을 바꾸면 스크립트가 깨진다.
- 원본 프레임 위치는 환경변수 `ALGAE_FRAMES` 로 덮어쓸 수 있다.
  ```bash
  setx ALGAE_FRAMES "D:\kwater\20220812"
  ```
- 소용량 자료(`자료/실측/*.xlsx`, `자료/chla_실측.csv`, 인벤토리)는 `data/` 가 아니라
  `자료/` 에 있고 git 으로 관리한다.
- 밴드 순서 규약: `1=Blue · 2=Green · 3=Red · 4=RedEdge(717nm) · 5=NIR(840nm)`
- `01_raw/*/Analysis/` 안의 `greenalgae.tif` 등은 **K-water 가 만든 결과물**이다.
  우리 결과와 비교할 때 정답지로 쓰되, 우리 산출물과 같은 폴더에 두지 않는다.
