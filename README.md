# K-water 드론 다중분광 녹조 매핑

드론 5밴드(MicaSense RedEdge-M) 영상에서 **픽셀별 녹조 유/무**를 판별하고, 좌표 붙은
분포도로 구워, 현장에서 배를 띄우는 사람이 보는 화면까지 냅니다.

핵심 컨셉 한 줄:

> 5밴드 반사율만 보고 녹조 **이진(0/1)** 을 맞춘다. NDCI 수식은 **라벨 만들 때만** 쓰고
> 모델에는 넣지 않는다 — 자세한 근거는 [`docs/DESIGN.md`](docs/DESIGN.md).

## 파이프라인 — 코드는 `greenalgae/` 한 벌입니다

```
                      ① 반사율        ② 자세           ③ 합성
raw 5밴드 TIFF  ──▶  reflect/  ──▶   pose/    ──▶   compose/   ──▶  greenalgae/out/<날짜>/
                     v1 방사보정      6dof SfM        겹침 평균         score.tif  규칙식
                     + 밴드정합       poses.npz       + 수면평면        chla.tif   참고
                                                                       map_rgb.tif 원본
                                          │
                          ④ AI 판정  detect/ ──▶  ai_prob.tif · ai.tif
                                          │
                          ⑤ 후처리   scum/   ──▶  ai.tif 의 흰 구멍만 채움
                                          │
                          ⑤ 서비스   service/ ──▶  greenalgae/data/<판정>/ ──▶ 휴대폰 화면
```

| 단계 | 폴더 | 문서 |
|---|---|---|
| ① 반사율 | `greenalgae/reflect/` | [`REFLECT.md`](greenalgae/docs/REFLECT.md) — 왜 v1 반사율인가 |
| ② 자세 | `greenalgae/pose/` | [`POSE.md`](greenalgae/docs/POSE.md) · [`docs/MOSAIC.md`](docs/MOSAIC.md) |
| ③ 합성 | `greenalgae/compose/` | [`MAPPING.md`](greenalgae/docs/MAPPING.md) |
| ④ AI 판정 | `greenalgae/detect/` | [`DETECT.md`](greenalgae/docs/DETECT.md) — 모델이 규칙식을 **깎는다** |
| ⑤ 후처리 | `greenalgae/scum/` | [`SCUM.md`](greenalgae/docs/SCUM.md) — 판정이 **놓친 흰 스컴**을 되찾는다 |
| ⑤ 서비스 | `greenalgae/service/` | [`SERVICE.md`](greenalgae/docs/SERVICE.md) — 고정 눈금·경보·출동 지시 |
| 학습 | `greenalgae/learn/` | [`docs/DESIGN.md`](docs/DESIGN.md) — 전처리 · 라벨링 · 학습 |

화면은 **녹조누리 하나**입니다 — 터미널을 열지 않고 씁니다 (`녹조누리.bat`).

| 갈래 | 화면 | 무엇 |
|---|---|---|
| 현장 | 현황 · 경보 · 대응 · 이력 | 상황실이 매일 보는 것 |
| 산출 | 촬영일 · 실행 로그 · 판정 방법 | 원본 → 자세 → 산출 → AI 판정 → 색인 을 표에서 실행 |
| 모델 | 라벨링 · 학습 · 모델 목록 | 사람이 육지·경계만 칠하고(`greenalgae/learn/webapp.py`), 이 PC 의 GPU 로 다시 만든다(`trainapp.py`) |
| 설정 | 판정·경보 기준 · 폴더·포트 · 감시지점 · 담당자·장비 | 읽기 전용 · 어느 파일을 고치는지 적혀 있다 |

지역(수역)은 `config/regions.json` 프로필이 정합니다 — 대청호 회남수역이 기본이고, 낙동강 등은
설정 › 지역에서 추가합니다(자동 배치 `regions/<id>/…` 또는 직접 경로). 상단 지역 칩으로 전환하면
서버가 같은 창에서 다시 뜹니다(3~5초). 경위는 [`web/README.md`](web/README.md).

2026-08-26 까지는 라벨링(:8765) · 학습(:8770) · 진단 뷰어(:8011)가 **각자 서버**였고
`.bat` 도 넷이었습니다. 서버 하나로 합치면서 각 모듈은 라우팅 함수(`dispatch()`)만 남기고,
전처리·AI 사전 라벨·학습·산출은 서버 안에서 돌기 때문에 **어느 화면을 보고 있든 계속
돕니다** — 레일 맨 아래 「진행 N」이 그것을 보여 줍니다 (`/api/jobs`).

학습 앱이 「판정에 적용」을 누르면 `runs/active.txt` 한 줄이 바뀌고, 다음 판정부터 그
체크포인트를 씁니다 (`greenalgae/paths.py:_active_ckpt`). 연구실 서버가 없어도 도는 것이 요점입니다 —
수자원공사 PC 에서는 사무실 GPU 한 장이 전부입니다.

## 화면은 녹조누리 한 벌입니다

`web/` 는 굽기·판정·**눈금·경보를 greenalgae 에서 그대로 import** 하고, 가진 것은 화면 한 겹뿐입니다.
2026-08-25 에 옛 화면(`greenalgae/serve.py` :8012)이 [`archive/`](archive/greenalgae-service-screen/) 로
물러나면서 화면이 하나가 됐습니다 — **두 화면이 같은 자료를 다르게 보여 주면 상황실이
어느 쪽을 믿을지 정할 수 없습니다.**

| | 화면 | 포트 |
|---|---|---|
| **`web/serve.py`** | **녹조누리** — 현장 · 산출 · 모델(라벨링·학습) · 설정 | **8014 · 8015** |

진단 뷰어(그날 분위수 눈금 · 날짜 간 비교 불가)는 코드만 남았습니다(`greenalgae/viewer/` · `web/app/js/viewer/` · `/api/viewer`).
2026-08-26 메뉴에서 뺐고, 다시 넣으려면 `web/app/js/nav.js` 의 주석 한 줄. 독립 서버 `greenalgae/view.py`(:8011)는 같은 날 물러났습니다.

녹조누리는 날씨누리의 정보 위계를 그대로 옮겼습니다 — 큰 숫자 하나(**대응 대상 면적**) →
보조지표 셋 → 지도 → 비행 이력(카드) → 면적 추이 → 출처. (판정 신뢰도 도넛 셋은 2026-08-26 뺐다)
치수·색은 실제 스타일시트에서 재서 옮겼고, 무엇을 어떻게 바꿨는지는
[`web/docs/UI.md`](web/docs/UI.md) 에 있습니다.

**예보는 하지 않습니다.** 날씨누리의 「일별 예보」 자리는 **비행 이력**으로 시간축을
뒤집었습니다 — 왼쪽이 과거, 오른쪽 끝이 최신입니다. 자세한 것은
[`web/README.md`](web/README.md).

> **버전 폴더는 없습니다.** 예전에는 `v1` `v3` `v4` `v5` `v6` 이 나란히 있었는데, 버전
> 다섯이 돌던 게 아니라 **파이프라인 하나가 폴더 다섯에 흩어져** 있었습니다 (v5 는 v3 코드를 그대로
> 부르고, v6 는 v4 를 환경변수 둘로 부르는 껍데기였습니다). v7 이 계보가 아니라
> **단계**로 묶었고, greenalgae 은 그 한 벌에 후처리 단계 하나가 더 붙은 것입니다 — 폴더가
> 늘어난 게 아니라 이름이 올라갔습니다. 물러난 것은 [`archive/`](archive/README.md) 에
> 있습니다 — 삭제가 아니라 이동입니다.

## 실행

```bash
python greenalgae/pose/sfm.py 20230831        # ② 자세 (촬영일당 한 번)
python greenalgae/build.py    20230831        # ①③ 굽기 → greenalgae/out/20230831/
python greenalgae/detect/infer.py 20230831    # ④ AI 판정 (GPU · 1.5~3분)
python greenalgae/scum/apply.py   20230831    # ⑤ 놓친 스컴 후처리 (AI 판정에만 심는다)
python greenalgae/index.py                    # ⑤ 색인·경보
python web/serve.py                    # ⑤ 화면  http://127.0.0.1:8014/  (AI 판정이 기본)

#   학습 · 라벨링은 녹조누리 안 (모델 메뉴)
python greenalgae/formula.py 20220831         # 회남 13항식 vs AI — 면적 맞춘 뒤 위치 비교
```

검증은 AI 를 **두 판으로 나눠** 잽니다 — ⑤ 스컴 후처리 전과 후입니다. 후처리는 판정 면적을
바꾸고, 면적이 바뀌면 대조군인 회남식 상위 N 컷도 같이 바뀌기 때문입니다. 한 번에 둘 다
나오며 (`--variant raw|scum` 으로 한 판만), 후처리를 돌렸는지와 무관하게 항상 둘 다 나옵니다.

주 판정을 AI 로 갈아끼우면 **같은 화면·같은 눈금·같은 경보 규칙**으로 8013 에 따로 뜹니다.
나란히 띄워 어디가 갈리는지 봅니다.

```bash
python greenalgae/index.py --primary ai
python web/serve.py --primary ndci     # http://127.0.0.1:8015/  (규칙식 · legacy)
```

> 실측: AI 의 대응 대상은 규칙식의 **부분집합**입니다 — 새로 찾아낸 짙음 구역이 세 촬영일
> 모두 0 ha 이고, 걷어낸 곳의 60~100% 가 물가 10 m 띠 안입니다(수면 대비 3.9~7.2배 집중).
> NDCI 값으로는 구분되지 않는 곳을 가릅니다. 근거와 한계는 [`greenalgae/docs/DETECT.md`](greenalgae/docs/DETECT.md).

더블클릭으로도 됩니다. 루트의 실행기는 **셋**이고, 화면을 가르는 것은 인자입니다 —
코드가 `--primary` 손잡이 하나로 갈리므로 실행기도 그렇게 둡니다.

| 실행기 | 하는 일 |
|---|---|
| `설치.bat` | `.venv` + numpy(서버 최소) → 녹조누리 실행 → **정보 › 설치 마법사**가 GPU 를 보고 나머지(rasterio · torch 판 …)를 설치 · `설치.bat 전부` = 화면 없이 전부 · `설치.bat 라벨링` = numpy 만 |
| `녹조누리.bat` | 색인 + **녹조누리** (현장 · 산출 · 모델 · 설정). AI `:8014` · `ndci` `:8015` (legacy). 색인이 없으면 빈 상태로 뜬다 |
| `밴드비교.bat` | 두 지점의 raw 5밴드 스펙트럼·유사도 `:8830` (별도 도구) |

산출(`build.py`)·AI 판정(`detect/infer.py`)·색인(`index.py`)은 녹조누리 「산출 › 촬영일」
표에서도, 명령으로도 돕니다 — 같은 스크립트를 하위 프로세스로 부릅니다.

> **2026-08-26 에 실행기 셋이 더 물러났습니다** — `라벨링.bat` · `학습.bat` · `진단뷰어.bat`.
> 세 앱의 화면 폴더(`greenalgae/learn/web` · `web_train` · `greenalgae/viewer/web`)와 HTTP 껍데기는 지우고,
> 라우팅만 `dispatch()` 로 남겨 녹조누리 서버가 `/api/label|train|viewer/…` 로 넘깁니다.

> **2026-08-25 에 실행기 셋이 물러났습니다** (`archive/bat/`).
> `녹조대응.bat` → 녹조누리 · `전처리.bat` → 라벨링 앱 · `녹조스컴.bat` → 녹조누리
> 「대응」 탭. 옛 대응 화면(`greenalgae/serve.py` · `service/app` · `service/api`)도
> [`archive/greenalgae-service-screen/`](archive/greenalgae-service-screen/) 으로 갔습니다 —
> **삭제가 아니라 이동입니다.**

### 진단 뷰어는 서비스와 목적이 다릅니다

메뉴에서는 뺐고 코드만 남았습니다(`web/app/js/nav.js` 주석). 뷰어는 색범위를 **그날 분위수**로 잡아 한 장을 잘 보이게 합니다 — 날짜 간 비교가 안 됩니다.
모니터링은 "어제보다 나빠졌나"가 본질이라 서비스는 눈금을 못 박았습니다(`service/grade.py`).
**같은 자료를 다른 눈금으로 보는 두 화면**입니다.

## 학습 (`greenalgae/learn/`)

```bash
python greenalgae/learn/preprocess.py 20220831 --out ./dataset --stride 4   # 또는 라벨링 앱에서
python web/serve.py --label-root ./dataset                           # 라벨링 화면 = 녹조누리 모델 › 라벨링
python greenalgae/learn/train.py
python greenalgae/learn/infer.py --ckpt runs/unet2/best.pt --data ./dataset/20221021 --out preds/v1
```

라벨 3-상태 ([`docs/DESIGN.md`](docs/DESIGN.md) §2): **경계=ignore · 육지=0 · 물에서 NDCI
임계 위=1 / 아래=0**. 저장 인코딩은 `label.npy` uint8 `{0=없음, 1=있음, 255=학습제외}`.

> 타일 추론 코드는 **한 벌입니다** — `greenalgae/detect/tiling.py` 를 서비스 판정과 학습 CLI 가
> 둘 다 임포트합니다. 베끼면 τ 나 창 함수를 한쪽만 고치는 날이 옵니다.

## 폴더

| 경로 | 내용 |
|---|---|
| `greenalgae/` | **현행 파이프라인 한 벌** (위 표) · 진입점 `build` `detect/infer` `scum/apply` `index` `serve` `view` |
| `greenalgae/docs/` | 단계별 설계·실측 근거 |
| `greenalgae/scum/fixed/` | 수역별 물 마스크 — 위성 초안을 사람이 다듬어 승인한 것 (다시 만들 수 없어 추적한다) |
| `docs/` | 설계 문서 (`DESIGN.md` · `MOSAIC.md` · `REPRODUCE.md` · `MODEL_RESEARCH.md`) |
| `archive/` | 물러난 것 — 옛 v1 도구 · v2(절대 반사율) · v3 재학습 ([`archive/README.md`](archive/README.md)) |
| `data/` | 원본 raw · 사람 판단 라벨 (git 제외) |
| `dataset/` `dataset_*/` | 학습셋(재검수 12일) · 재검수 전(`_archive`) · 미완(`_pending`) 촬영일 ([`archive/DATASETS.md`](archive/DATASETS.md)) |
| `runs/` | 학습된 체크포인트 (`unet2` · `attunet2`) |
| `sfm/` | 자세(`poses.npz`)와 자체 모자이크 — 합성이 읽는 **입력** |
| `manifests/` | 캡처 매니페스트 CSV |
| `report/` `report_valtest/` | 전수 평가 보고 (`greenalgae/learn/eval_all.py` 산출) |

## 알아 둘 것

- **반사율은 상대반사율입니다.** 밴드 내 비율(NDCI·NDWI)에는 문제없지만 절대값은
  물리량이 아닙니다. 농도(mg/m³ · cells/mL) 환산은 실측 채수값 회귀 보정 뒤에나 가능합니다.
- **조류경보를 발령하지 않습니다.** 법정 조류경보는 채수 지점 남조류 세포수 기준입니다.
  드론이 주는 것은 지점 농도가 아니라 면적·분포입니다.
- **정답이 없습니다.** AI 가 물가를 지우는 것이 오탐 제거인지 진짜 연안 녹조를 놓치는
  것인지는 실측 채수값이나 현장 확인이 있어야 갈립니다.
- **인증이 없습니다.** 기본 바인드가 `127.0.0.1` 인 이유입니다.
- 현장 자료(취수탑 좌표·대응반·장비)는 아직 **샘플**이라 화면에 「샘플」 배지가 붙습니다.

## 환경

```bash
pip install torch --index-url https://download.pytorch.org/whl/cu124
pip install -e ".[map,tools,viz]"
```

윈도우에서는 `설치.bat` 이 이 과정을 대신합니다 (`.venv` 를 만들고 위를 설치합니다).
라벨링만 쓸 거면 `설치.bat 라벨링` — numpy 하나면 됩니다.

원본 데이터: `data/raw_kwater/daecheong_hoenam_2022/<date>/{Blue,Green,Red,Rededge,Nir}/*.tif`
