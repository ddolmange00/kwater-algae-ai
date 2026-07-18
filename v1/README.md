# v1 — 팀 전처리 + 두 화면 라벨러

팀원의 검증된 전처리(`make_algae_labels.py`)를 **그대로** 돌려 데이터를 만들고,
우리 두 화면 라벨러로 라벨을 단다. 방사보정·정합·지수는 전부 팀 코드를 호출하므로
**팀 학습 데이터와 같은 파이프라인**이다.

## 구성

```
v1/
├─ make_algae_labels.py   팀 전처리 원본 (방사보정·정합·지수)  ← 건드리지 않는다
├─ make_refl.py           팀 반사율 전용 스크립트 (참고)
├─ build_dataset.py       다리: 팀 전처리 → 우리 앱 포맷(.npy)
├─ webapp.py              두 화면 라벨러 서버
├─ web/                   프론트 (index.html·app.js·gl.js·style.css)
├─ dataset/               build_dataset.py 산출물 (20220831, 20220916)
└─ 라벨링.bat             실행 바로가기
```

## 팀 방식이 우리 최상위 tools/ 와 다른 점

| | v1 (팀 방식) | 최상위 tools/ |
|---|---|---|
| 방사보정 | BandSensitivity 상대보정 · DLS `SpectralIrradiance` · ×1e-5 | 패널로 교정한 DLS · ρ=π·L/(k·E) |
| 밴드 정합 기준 | **Green** | **Red** |
| NDCI 평활 | **없음** | 나누기 전 5×5 |
| 밴드 접미사 | _1=B _2=G _3=R **_4=NIR _5=RedEdge** | 매니페스트(촬영시각) |
| 크기 | 880×1200 (crop 40px) | 960×1280 |

`build_dataset.py` 는 `make_algae_labels.py` 의 `to_reflectance / estimate_warps /
load_capture / indices` 를 그대로 호출한다. **방사보정 로직을 바꾸려면 그 파일만
고치면 된다** — 우리 앱 코드는 손댈 필요가 없다.

## 데이터 만들기

```bash
# 저장소 루트에서 (.venv 활성 · opencv-python 필요)
python v1/build_dataset.py 20220831 20220916
#   테스트:  python v1/build_dataset.py 20220831 --limit 5
```

원본은 `data/raw_kwater/daecheong_hoenam_2022/<date>/{Blue,Green,Red,Rededge,Nir}/`.
출력은 캡처별 `_x.npy`(5밴드 반사율) · `_draft.npy`(NDCI, 물 아님=NaN) · `_valid.npy`,
촬영일 폴더에 `_meta.json`(붓 기본값, 팀 NDCI 스케일: 색범위 0~0.30 · 임계 0.10).

## 라벨링

```
라벨링.bat            (또는  cd v1 && python webapp.py --root dataset)
```

- **왼쪽 = 참조** 배경만 (RGB / Red / RedEdge / 위색). 편집 안 함.
- **오른쪽 = 같은 이미지 + 클로로필 지수**. 여기서 칠한다.
- 지우개(`E`) → 지수 색이 사라진다(NaN, 녹조 아님). 진하기(`1/2/3`)·스컴(`S`) → 색이 그 값으로.
- 손 도구(`H`)·`Space+드래그`로 이동, 휠로 확대(화면 이탈 안 함).
- 저장 → `_label.npy`(임계 위만 지수, 나머지 NaN) + `_edit.npy`.

임계 슬라이더로 **녹조에만 색이 남을 때까지** 민다. 실측이 없으므로 눈으로 정한다.
