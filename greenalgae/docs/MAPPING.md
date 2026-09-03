# ③ 합성 — 녹조 정사영상 · 위성지도 오버레이

> 이 문서는 `v3/README.md` 였다. 합성 코드는 `greenalgae/compose/`, 뷰어는 `greenalgae/viewer/` 다.

**map-tool 의 합성 방식으로 굽고, 위성지도 위에 얹습니다.** Docker/ODM 없이 돕니다.

`feature/map-tool` 브랜치의 `map/` 은 raw 사진에서 ① 자세(ODM) → ② 수면평면 → ③ 판정 → ④ 합성
을 돕니다. 여기서는 **① 만 우리 것으로 갈아끼우고 ②③④ 는 map-tool 코드를 그대로** 씁니다.
자세는 `greenalgae/pose/` 의 6dof SfM 이 풀어 `sfm/<날짜>/poses.npz` 로 남기므로 Docker 가 필요 없습니다.
물러난 것들은 [`archive/`](../../archive/README.md) 에 있습니다 — 삭제가 아니라 이동입니다.

| 단계 | map-tool | 여기 |
|---|---|---|
| ① 자세 | ODM (Docker · 3GB 이미지) | **`greenalgae/pose/sfm.py`** → `sfm/<날짜>/poses.npz` |
| ② 수면 평면 | `ortho.find_water_plane` | 그대로 |
| ③ 판정 | `frames.ndci` | **`compose/engine.py`** — NDCI · Chl-a 기존식을 한 번에 |
| ④ 합성 | `ortho.mosaic` | 그대로 ← **겹침 처리가 여기** |
| ⑤ 지도에 얹기 | `run.py map_overlay` | 그대로 · 기본은 `warp` (아래 §얹는 방식) |

---

## 갈아끼우기 — 무엇을 어디서 바꾸나

각 단계가 파일 하나라 바꿀 곳이 한 군데씩입니다.

| 바꾸고 싶은 것 | 어디 | 어떻게 |
|---|---|---|
| **전처리(반사율)** | `compose/source.py` | 빌더 하나 등록 (`@register("v2")`) → `--frames v2` |
| **자세(정합 방식)** | `greenalgae/pose/` · `--sfm-dir` | `<dir>/<날짜>/poses.npz` 형식만 맞추면 다른 솔버도 됨 |
| **프레임 선별 규칙** | `compose/select.py` | 상수 3개 (`TILT_MAX_DEG` · `FAR_FACTOR` · `AREA_LO/HI`) |
| **수면 평면** | `compose/plane.py` | 탐색 범위·간격, 또는 `--water-z` 로 직접 |
| **겹침 규칙** | `algae_ortho/ortho.py` `mosaic()` | map-tool 코드라 손대면 "그대로" 가 깨진다 |
| **얹는 방식** | `raster.py` `MODES` | `maptool` / `warp` |
| **색·투명도** | `overlay/render.py` | `RAMPS` · 종류별 `_score` 등 |

### 나란히 굽고 비교하기

```bash
# 변형을 다른 폴더에 굽는다
python greenalgae/build.py 20230831 --frames v2 --out greenalgae/out_v2
python greenalgae/build.py 20230831 --sfm-dir sfm_odm --out greenalgae/out_odm

# 화면에 같이 띄우려면 overlay/layers.py 에 두 줄
#   SOURCES["v2"] = ".../out_v2"
#   LAYERS += composite("v2", "v2 전처리", "설명")

python greenalgae/compare.py 20230831         # 정량 대조 (겹침 규칙이 다른 두 합성)
python greenalgae/sharpness.py 20230831       # 겹침 평균이 수면 무늬를 얼마나 지우나
```

굽기 폴더에는 원본 RGB 가 **두 장** 들어갑니다 — `map_rgb.tif`(물은 겹침 평균, 판정과
같은 규칙)와 `map_rgb_best.tif`(물까지 최선 뷰 한 장). 평균은 태양반사를 지우는 대신
수면 무늬까지 지워서(국소대비 육지 15.06% ↔ 수면 0.55%), 오탐을 눈으로 가릴 그림이
따로 필요합니다. 판정에는 평균 쪽만 씁니다 — 경위는 [`compose/rgbbest.py`](../compose/rgbbest.py) 머리말.

무엇을 갈아끼웠는지는 `out/<날짜>/meta.json` 의 `frames_source` · `sfm_dir` 에 남습니다.

> ⚠ **v2 전처리를 붙일 때** — v2 `radiometry/` 는 방사보정만 하고 **밴드 정합을 안 합니다**
> ("밴드 정합은 여기서 하지 않는다. 방사보정과 기하보정은 별개 단계다").
> map-tool `reflect.py` 는 같이 합니다. NDCI 는 RedEdge/Red **비율**이라 정합이 어긋나면
> 값이 통째로 틀어집니다 — 브랜치 실측 2.6px 차이가 심각구역 위치의 60~75% 를 바꿉니다.
> 20230831 실측 정합량도 Blue (+8.2, −40.3)px · NIR (+25.7, −4.2)px 로 작지 않습니다.
> 자세한 것은 `compose/source.py` 머리말.

---

## ④ 겹침 처리 — map-tool 방식

```
가중치 w = 가장자리 페더(바깥 12%) × cos⁴(시선 천정각)

  물   = w 가중 평균        겹침이 자산 — 7장이면 잡음 1/√7
  육지 = w 최대 프레임 하나   평면 가정이 깨져 평균하면 이중상
```

물/육지는 `Σ(w·water)/Σw > 0.5` 로 가릅니다. 판정값은 가중 평균이고, 덤으로
`score_std`(관측 산포 = 신뢰도)와 `count`(기여 프레임 수)가 같이 나옵니다.

> v1 의 자체 모자이크(`sfm/`)는 **화소별 중앙값**이라 규칙이 다릅니다.
> 소수 프레임에만 나타나는 태양반사를 지우는 데 유리한 대신, 겹침을 평균으로 쓰지 않습니다.
> 화면에서 두 결과를 나란히 켜서 비교할 수 있습니다.

---

## 실행

### 0. 자세 풀기 (촬영일당 1회 · 이미 있으면 건너뜀)

```bash
cd greenalgae/pose && python sfm.py 20230831 --raw ../../data/raw_kwater/daecheong_hoenam_2022 --out ../../sfm
```

`sfm/<날짜>/poses.npz` 가 생깁니다. Docker/ODM 은 필요 없습니다.

### 1. 굽기 (촬영일당 1회 · 약 4분)

```bash
python greenalgae/build.py 20230831
python greenalgae/build.py 20230831 --res 0.5 --water-z -21.5
```

`greenalgae/out/<날짜>/` 에 `map_rgb.tif` · `score.tif`(NDCI) · `chla.tif` · `meta.json` 이 생깁니다.

**판정은 한 번 읽고 여러 식을 같이 냅니다** (`compose/engine.py`). 프레임 읽기가 비용의
대부분이라 식마다 합성을 다시 돌리면 시간이 배로 듭니다. 파일은 식마다 하나씩 나오고
**밴드 배치가 같아서**(판정 · score_std · count · water · alpha) 읽는 쪽은 이름만 바꿔 끼웁니다.

| 식 | 파일 | 무엇 | 단위 |
|---|---|---|---|
| NDCI | `score.tif` | (RedEdge−Red)/(RedEdge+Red) — 두 밴드 **비율** | 무차원 |
| Chl-a 기존식 | `chla.tif` | K-water 회남 13항 로그회귀 — 5밴드 **로그** | µg/L |

물 판별은 둘이 같은 것을 씁니다 — **NDWI(Green, NIR) > 0** (`algae_ortho/frames.py:86`).
그래서 두 식의 차이는 물의 범위가 아니라 **그 물 안에서 어디를 녹조로 보나** 뿐입니다.

> ⚠ Chl-a 기존식은 로그항이라 **밴드 간 비율**이 맞아야 삽니다. 보정 이전 프레임을 넣으면
> 0 µg/L 로 붕괴합니다(참조 구현 실측). map-tool 은 raw 보정 반사율을 쓰므로 조건을 만족하지만,
> **절대값은 여전히 못 믿습니다** — 20230831 물화소 중앙이 54.6 µg/L 로 회남 실측 자릿수를
> 벗어납니다. 순서(어디가 더 짙은가)만 쓰십시오.

> 학습 모델이 나오면 `compose/engine.py` 의 `SCORES` 에 한 줄 더하면 됩니다 —
> 참조 구현 `map/algae_ortho/pipeline.py:make_compare_engine` 와 같은 자리입니다.

### 2. 보기

`녹조누리.bat` → **모델 › 진단 뷰어**. 독립 서버(`greenalgae/view.py` :8011 · `진단뷰어.bat`)는
2026-08-26 에 물러났고, 라우팅은 `greenalgae/viewer/server.py:dispatch` 가 `/api/viewer/…` 로 받습니다.

### 3. 검증

```bash
python greenalgae/compare.py 20230831      # 겹침 규칙 대조 (map-tool vs v1)
```

---

## 파일 구성

**굽는 것과 얹는 것은 파일로만 만납니다** — 서로를 임포트하지 않습니다.

```
raw 사진 + 자세  ──compose──▶  out/<날짜>/*.tif  ──overlay──▶  브라우저
```

```
greenalgae/
  paths.py          경로·좌표계 상수 — 여기서만 정한다
  capture.py        원본 TIFF → GPS·시각·내부표정 (자세 솔버에서 흡수, 식 그대로)
  raster.py         GeoTIFF 입출력 · 얹는 방식(maptool/warp) — rasterio 를 아는 유일한 곳

  reflect/          ① 반사율
    v1.py             BandSensitivity·DLS + 밴드정합 (기본)
    adapter.py        Frames 계약 어댑터 · 소스 레지스트리에 "v1" 등록

  pose/             ② 자세 (6dof SfM)
    sfm.py mosaic.py  솔버 — sfm/<날짜>/poses.npz 를 낸다
    load.py           poses.npz → shots·cam (좌표·카메라 규약을 맞추는 곳)

  compose/          ③ 합성
    maptool/          map-tool 에서 가져온 것. **수정하지 않는다.**
    source.py         프레임 소스 레지스트리 + 왜곡보정
    select.py         선별       v1 규칙 — map-tool 에 없는 단계인 이유가 파일에 있다
    plane.py          수면 평면  물화소 NCC 스윕
    engine.py         판정       NDCI · Chl-a
    blend.py          겹침 규칙
    rgbbest.py        물까지 최선 뷰 RGB
    run.py            조립       순서만 정한다. 판단은 각 단계 파일에

  viewer/           진단 뷰어 (얹기)
    layers.py         무엇을 얹나 — 레이어 레지스트리
    render.py         어떻게 그리나 — 색·투명도 (rasterio 를 모른다)
    server.py         HTTP 라우팅 (그림도 목록도 모른다)
    web/              index.html · app.js · style.css

  build.py view.py compare.py sharpness.py   얇은 진입점 (인자 파싱만)
  out/<날짜>/                                map_rgb.tif · score.tif · meta.json
```

---

## 레이어

파일이 있으면 뜨고, 없으면 조용히 빠집니다.

| id | 출처 | 파일 | 내용 |
|---|---|---|---|
| `mt_rgb` | `greenalgae/out/` | `map_rgb.tif` | 드론 RGB — **map-tool 합성** |
| `mt_ndci` | `greenalgae/out/` | `score.tif` | NDCI — map-tool 합성 |
| `mt_chla` | `greenalgae/out/` | `chla.tif` | Chl-a 기존식(µg/L) — K-water 회남 13항 로그회귀 |
| `mt_count` | `greenalgae/out/` | `score.tif` | 화소마다 몇 장이 겹쳤나 |
| `v1_rgb` | `sfm/` | `rgb_sfm.tif` | 드론 RGB — v1 중앙값 |
| `v1_ndci` | `sfm/` | `ndci_sfm.tif` | NDCI — v1 중앙값 |
| `v1_classes` | `sfm/` | `map_ndci_classes_rgb.tif` | NDCI 등급 — v1 |

NDCI 색범위는 **물 화소** 2~98% 분위수로 잡습니다(육지가 섞이면 눈금이 끌립니다).
값이 낮을수록 옅게 그려 겹쳐도 아래가 보입니다.

---

## 두 가지 규약 — 갈아끼우며 맞춘 것

### 좌표 — pyproj 가 필요 없는 이유

map-tool 은 ENU 로 합성한 뒤 `enu_to_utm_affine`(pyproj)로 UTM 에 붙입니다.
우리 `poses.npz` 의 R·C 는 **이미 UTM 52N 절대좌표**라(`greenalgae/pose/sfm.py:686`
`C + ctr  # UTM 절대로 복귀`) 그 아핀이 항등입니다.

```
C[:,0] = UTM E    C[:,1] = UTM N    C[:,2] = 타원체고 − WATER_H(100 m)
```

### 카메라 — 프레임을 펴서 넣는 이유

자세는 v1 이 **왜곡보정 좌표계**에서 풀었습니다. map-tool 의 `project()` 는 k1·k2 만 있는
모형이라 XMP 의 k3·접선왜곡을 못 담습니다. 그래서 프레임을 미리 펴고 `k1=k2=0` 으로 넣습니다.
펼 때 주점을 영상 정중앙으로 옮깁니다 — `project()` 가 주점을 중앙으로 가정하기 때문입니다.

```
원래 주점 (634.8, 486.6)  →  중앙 (639.5, 479.5)     7 px · 지상 약 2 m
```

---

## 얹는 방식 — `map-tool` / `4326 워핑`

왼쪽 패널에서 바꿉니다 (API 는 `?mode=`). **기본값은 `warp`** 입니다 (`raster.DEFAULT_MODE`).

### `maptool` — `map/run.py` 와 같은 방식

```python
f = max(max(s.height, s.width) // maxdim, 1)      # 정수배 솎아 읽기
a = s.read(out_shape=(s.count, s.height // f, s.width // f))
b = transform_bounds(s.crs, "EPSG:4326", *s.bounds, densify_pts=21)
```

UTM 격자를 **워핑 없이** PNG 로 만들고 축정렬 상자에 얹습니다. `map/` 화면과 같은 그림입니다.

> 정수배 솎기라 `2811px` 는 `2811 // 2000 = 1` → **안 줄어듭니다**. 그래서 PNG 가 큽니다.

### `warp` — 4326 으로 다시 굽기

`WarpedVRT` 로 4326 에 맞춘 뒤 얹습니다.

### 둘의 차이는 자오선 수렴각입니다

원본은 UTM 52N 북향 정렬인데 Leaflet 의 `imageOverlay` 는 이미지를 위경도 축에 나란한
사각형에 넣습니다. 이 지점(127.58°E, 36.43°N) 실측:

```
자오선 수렴각                 -0.84°
maptool 로 얹었을 때 모서리    32 ~ 42 m 어긋남
```

파이프라인이 직접 만든 `ndci_sfm_wgs84.tif` 를 정답으로 물마스크를 대조하면:

| 방식 | 물마스크 IoU | 무게중심 이동 |
|---|---|---|
| `maptool` | 0.860 | 5.9 m |
| `warp` | 0.982 | 0.1 m |

회전이라 중심은 제자리고 어긋남은 가장자리에 몰립니다.
`map/` 화면과 똑같이 볼 때는 `maptool`, 위성과 정합을 맞출 때는 `warp` 를 쓰십시오.

---

## API

`map/` 과 같은 계약입니다 — PNG 를 주고 경계는 `X-Bounds` 헤더에 `[w, s, e, n]` (EPSG:4326).

| 경로 | 응답 |
|---|---|
| `GET /api/dates` | `{"dates": ["20230831", …]}` |
| `GET /api/layers?date=` | 그 날 있는 레이어 목록 |
| `GET /api/layer?date=&id=&maxdim=&mode=` | `image/png` + `X-Bounds` |

`maxdim` 은 긴 변 화소 수(기본 2000, 256~4000). `mode` 는 `warp`(기본) 또는 `maptool`.
렌더 결과는 `(날짜, 레이어, maxdim, 방식)` 으로 캐시됩니다.

---

## 가져온 코드

`greenalgae/compose/maptool/` 는 `feature/map-tool` 의 `map/algae_ortho/` 에서 가져왔습니다.
**수정하지 않습니다** — 갈아끼운 부분은 전부 `compose/` 쪽에 있습니다.

| 파일 | 가져옴 |
|---|---|
| `ortho.py` | ✅ 투영 · 수면평면 · **mosaic(겹침 처리)** |
| `frames.py` | ✅ 프레임 읽기 · 물마스크 · NDCI |
| `reflect.py` | ✅ raw DN → 복사휘도 → 반사율 |
| `pose.py` | ❌ ODM(Docker) 호출 → `compose/pose.py` 가 대신한다 |
| `pipeline.py` | ❌ 촬영일 전체 실행기 → `compose/run.py` 가 대신한다 |
| `severity.py` | ❌ 심각구역 폴리곤 (pyproj 필요) |

---

## 한계

- **`sfm/<날짜>/poses.npz` 가 있어야** 구울 수 있습니다. 없으면 `greenalgae/pose/sfm.py` 로 먼저 풉니다.
- 색은 그날 분위수로 잡으므로 **촬영일 사이 밝기 비교는 하면 안 됩니다.**
- **절대 농도는 못 믿습니다** — 반사율 절대 스케일이 실제의 1/50~1/100 (브랜치 문서).
- NDCI 는 물가가 붉게 뜨는데 상당 부분이 **혼합 화소로 인한 경계 인공물**입니다
  (브랜치 실측: 규칙식 물가 편중 3.3~4.3배 · 학습 모델 1.4~1.5배).
