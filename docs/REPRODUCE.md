# 다른 환경에서 재현하기

원본 raw 만 있으면 처음부터 끝까지 다시 만들 수 있다. **외주 산출물(`Analysis/All.tif`)은
필요 없다** — 격리 폴더(밴드 5개만, Analysis 없음)에서 전체 파이프라인이 도는 것을 확인했다
(`docs/MOSAIC.md` §10).

---

## 0. 환경

```bash
git clone https://github.com/Haejyn/kwater-drone-multispectral-chla-mapping.git
cd kwater-drone-multispectral-chla-mapping
python -m venv .venv && . .venv/Scripts/activate     # Linux/mac: . .venv/bin/activate
pip install -r requirements.txt
```

매핑(전처리 + 모자이크/SfM)만 돌린다면 **torch 는 빼도 된다**:

```bash
pip install numpy scipy "opencv-python>=4.8" "tifffile>=2023.7.10" imagecodecs matplotlib
```

검증한 조합 (2026-08-09):

| | 버전 |
|---|---|
| Python | 3.12.10 |
| numpy | 2.5.1 |
| scipy | 1.18.0 |
| opencv-python | 5.0.0 |
| tifffile | 2026.6.1 |
| matplotlib | 3.11.0 |
| OS | Windows 11 |

> OpenCV 는 **4.8 이상**이어야 한다. `sfm.py` 가 쓰는
> `recoverPose(E, pts1, pts2, K) -> (retval, R, t, mask)` 오버로드가 그 아래에서는 다르게 동작한다.

## 1. 원본 데이터 배치

git 에 원본은 없다(대용량, `.gitignore`). 촬영일 폴더를 저장소 루트에 둔다.

```
kwater-drone-multispectral-chla-mapping/
└── (대청회남) 2022년 다중분광영상/       ← 또는 data/  (코드가 둘 다 찾는다)
    ├── 20221011/{Blue,Green,Nir,Red,Rededge}/*.tif
    ├── 20221013/…
    └── 20221021/…
```

다른 위치면 모든 명령에 `--raw <경로>` 를 주면 된다. 폴더 이름에 한글·공백이 있으므로
셸에서는 따옴표로 감쌀 것.

`Analysis/`, `*.psx` 는 있어도 되고 없어도 된다. 코드는 읽지 않는다.

## 2. 전처리 — raw TIFF → `dataset/`

```bash
python greenalgae/learn/preprocess.py 20221011 20221013 20221021 --out ./dataset
```

날짜당 약 1분, 3GB. 산출물: `dataset/<date>/IMG_*_{x,draft,valid}.npy` + `_meta.json`.

> ⚠ 이미 라벨(`_label.npy`·`_edit.npy`)이 있는 날짜를 재전처리할 때는 **먼저 `_valid.npy` 를
> 백업**하고 새것과 비교해라. 밴드정합 워프는 캡처 목록에 따라 달라질 수 있고, 달라지면
> 화소 격자가 밀려 기존 라벨이 어긋난다. 20221021(20→195캡처)에서는 비트 단위로 동일했지만
> 보장은 아니다.
>
> ```bash
> cp dataset/20221021/*_valid.npy /tmp/bk/          # 재전처리 전
> python - <<'PY'                                    # 재전처리 후
> import glob, os, numpy as np
> d = [(np.load(f) != np.load(os.path.join('dataset/20221021', os.path.basename(f)))).mean()
>      for f in glob.glob('/tmp/bk/*_valid.npy')]
> print('불일치 화소비율 최대', max(d) if d else 0)   # 0 이면 라벨 그대로 유효
> PY
> ```

## 3. 지도 만들기 — `sfm/`

권장 경로는 **6dof SfM** 이다 (외주 정사영상 대비 국소 어긋남 중앙 4.5 m).
평면 호모그래피판(`mosaic.py`)은 30 m 에서 막힌다 — 이유는 `docs/MOSAIC.md` §10.

```bash
# 한 번에
python greenalgae/pose/sfm.py 20221013 --out ./sfm --source ndci --cell 1.0 --wgs84

# 또는 단계별 (각 단계는 캐시된다)
python greenalgae/pose/sfm.py 20221013 --stage track                      # tracks.npz  (~20 s · 매칭은 torch)
python greenalgae/pose/sfm.py 20221013 --stage solve --max-iter 400        # poses.npz   (~30 s GPU · ~50 s CPU · greenalgae/pose/bundle.py)
python greenalgae/pose/sfm.py 20221013 --stage render --source ndci --wgs84
```

산출물:

| 파일 | 내용 |
|---|---|
| `sfm/<date>/<source>_sfm.tif` | GeoTIFF, EPSG:32652 (UTM 52N, 1 m) |
| `sfm/<date>/<source>_sfm_wgs84.tif` | GeoTIFF, EPSG:4326 (위경도) |
| `sfm/<date>/<source>_sfm_count.tif` | 셀별 중복도 (품질 확인) |
| `sfm/<date>/<source>_sfm.png` | 퀵룩 3패널 (지도·중복도·프레임간 IQR) |

`--source` 는 `ndci`(모델 없이 가능) · `ndwi` · `rgb` · `heat`/`prob`/`mask`(모델 추론 결과,
`--preds preds/v1` 과 같이 씀).

## 3b. 발표용 분포도

값 래스터 위에 원본 지형을 배경으로 깔아 위치가 읽히게 한다.

```bash
python greenalgae/pose/sfm.py 20221013 --stage render --source rgb    # 배경 먼저
# (지금 저장소에 없는 옛 도구) python archive/v1/tools/make_map.py 20221013                           # 연속 컬러바
# (지금 저장소에 없는 옛 도구) python archive/v1/tools/make_map.py 20221013 --classes                 # 등급 범례 + 면적표
```

출력: `map_<source>.png` · `map_<source>_rgb.tif` (지오레퍼런싱 8bit RGB).
색 규칙과 등급 구간의 함정은 `docs/MOSAIC.md` §12.

## 4. 모델 결과 지도 (선택)

```bash
python greenalgae/learn/infer.py --ckpt runs/unet2/best.pt --data ./dataset/20221013 --out preds/v1 --tta
python greenalgae/pose/sfm.py 20221013 --stage render --source heat --preds preds/v1 --wgs84
```

## 5. 검증 (선택 — 외주 산출물이 있을 때만)

`Analysis/All.tif` 가 있으면 독립 기준으로 대조할 수 있다. **기하만 비교할 것** — All.tif 는
방사보정이 우리와 달라 값은 비교 대상이 아니다(`docs/MOSAIC.md` §9).

```bash
python greenalgae/pose/sfm.py 20221013 --stage render --source rgb        # 비교엔 RGB 가 필요
# (지금 저장소에 없는 옛 도구) python archive/v1/tools/mosaic_fig.py 20221013 --mosaic ./sfm --stem rgb_sfm \
       --label "OURS 6dof SfM"
```

기대값 (20221013): 국소 어긋남 중앙 **4.5 m** · p90 16.1 m · 계통 (−0.6, +0.2) m.

---

## 재현성에 대해 — 어디까지 같은가

**같아야 하는 것.** RANSAC·LMEDS 는 OpenCV 전역 RNG 를 쓰므로 `mosaic.SEED = 0` 으로 고정해
두었다(`build_matches`·`spanning_init`·`build_tracks` 진입점마다 `cv2.setRNGSeed`). 같은 입력·같은
라이브러리 버전이면 트랙과 포즈가 재현된다.

**달라질 수 있는 것.**
- **OpenCV 버전이 다르면** SIFT 구현·RANSAC 내부가 달라 특징점과 inlier 집합이 바뀐다.
  포즈는 미터 수준에서 비슷하게 나오지만 비트 단위로 같지는 않다.
- **BLAS/스레드 수**에 따라 `scipy.least_squares` 의 부동소수 누적 순서가 달라져 마지막
  자릿수가 흔들릴 수 있다. 결과 품질(재투영 0.4 px 수준)에는 영향이 없다.
- **밴드정합 워프**는 캡처 목록에 의존한다(§2 경고).

즉 목표는 "비트 단위 동일"이 아니라 **같은 품질 지표가 재현되는 것**이다. 판정 기준:

| 지표 | 기대값 (20221013) | 확인 위치 |
|---|---|---|
| 번들 재투영오차 | **0.4 px** 내외 (p90 ~1.1) | `--stage solve` 로그 |
| GPS 잔차 | 2~4 m | 〃 |
| 기울기 중앙 | 11~19° (DLS 실측 13~27°와 정합) | 〃 |
| 정사보정 중복도 중앙 | 6~8겹 | `--stage render` 로그 |
| 외주 대비 국소 어긋남 | 중앙 5 m 내외 | `mosaic_fig.py` |

이 범위를 벗어나면 재현 실패로 보고 로그를 비교할 것. 특히 **재투영오차가 30 px 근처에서
멈추면** 번들이 수렴하지 못한 것이다 — `docs/MOSAIC.md` §11 의 "막혔던 지점" 표를 볼 것.

## 자주 걸리는 것

| 증상 | 원인·해결 |
|---|---|
| `Green TIFF 를 못 찾았다` | raw 경로. `--raw "<폴더>"` 로 명시 |
| `'ndci' 값 맵을 하나도 못 찾았다` | `dataset/<date>` 가 비었다 → §2 전처리 먼저 |
| 프레임 수가 2배로 잡힘 | Windows 는 대소문자를 안 가려 `*.tif`/`*.TIF` 가 같은 파일을 둘 다 잡는다. 현재 코드는 `normcase` 로 중복 제거함 |
| `ModuleNotFoundError: scipy` | `pip install scipy` |
| 번들이 몇 분씩 걸림 | 정상. 20221013 기준 트랙 5분 + 번들 5분 |
