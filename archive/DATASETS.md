# 데이터셋 — 지금 로컬에 뭐가 있고, 지운 건 어떻게 되받나

2026-08-12 정리 · 2026-08-27 재정리. **HF 저장소가 원본이고 로컬은 사본**입니다.

    Haejyn/kwater-drone-multispectral-chla-mapping   (private · dataset)
    22 촬영일 · 4,670 캡처 × {x, valid, edit, label}

---

## 지금 로컬 상태 (2026-08-27 정리)

| 폴더 | 촬영일 | 상태 | 용량 |
|---|---|---|---|
| `dataset/` | 12일 | **재검수 완료 = 학습셋.** 8/27 raw 에서 v1 방식으로 다시 전처리(x·valid·draft)하고 `data/labels_reviewed/` 의 edit·label 을 붙였다 | ~45G |
| `data/labels_reviewed/` | 12일 | 재검수 라벨 **원본** (edit·label·valid, x 없음). HF main 과 같다. `dataset/` 을 다시 만들 때 여기서 붙인다 | 소량 |
| `dataset_archive/` | 10일 | 라벨은 있고 **재검수만 안 됨** — 학습 제외 | 29G |
| `dataset_pending/` | 2일 | **라벨링이 덜 됨** (20231009 40% · 20231012 0%) | 8.1G |
| `_edit_before_20260805relabel/` | 6일 | 그림자 재라벨 **전** edit 백업. HF 에 있는지 확인 안 됨 — 그래서 남겼다 | 1.2G |

### 8/27 에 지운 것

| | 용량 | 왜 지웠나 |
|---|---|---|
| `dataset_legacy_labels/` | 2.2G | 재라벨 전 라벨. HF `legacy-v1` 과 sha256 대조 완료라 사본이 있다 |
| `data/dataset_v3/` | 35G | v3(map-tool) 반사율 눈금이라 현행 모델(v1 눈금)과 못 섞는다. 8/24 여기로 학습해 보니 loss nan. `v8/learn/trainapp.py` 의 학습 루트에서도 뺐다 |
| `data/unlabeled_captures/` · `dataset_archive/.cache/` · `v9/regions.json` | 소량 | 잔해 |

### `dataset_archive/` 10일 — 두 갈래다

| 그룹 | 촬영일 | 뜻 |
|---|---|---|
| `shadow_relabeled` (6일) | 20220812 · 20220819 · 20221015 · 20230814 · 20230816 · 20230831 | 팀원이 처음 라벨링해 보낸 뒤 그림자 재라벨(2026-08-05 인계)까지 반영. 전 캡처 재검수는 아님 (옛 이름 `new_unreviewed`) |
| `not_reviewed` (4일) | 20221011 · 20221013 · 20221021 · 20231006 | 초기 라벨(edit·label 있음) 이후 재검수가 **없었던** 것 |

전 캡처가 `x · valid · edit · label · draft` 를 다 갖고 있습니다 (1,997 캡처).

### `dataset_pending/` 2일 — 정말 덜 됐다

```
20231009   캡처 264 중  edit 106 · label 105   (40%)
20231012   캡처 264 중  edit   0 · label   0   ( 0%)
```

`_label_provenance.json` 의 어느 그룹에도 없습니다. **HF 에도 없습니다.**
raw 는 `data/raw_kwater/daecheong_hoenam_2022/` 에 있어 x 는 다시 만들 수 있지만
20231009 의 106장 라벨은 여기뿐입니다.

### `dataset/` 을 다시 만드는 법 (8/27 에 한 것)

```bash
python v8/learn/preprocess.py 20220831 20220916 ... 20230922 --out ./dataset   # stride 1 = 라벨과 캡처 수 일치
# labels_reviewed 의 edit·label 을 옆에 붙인다 (valid 는 동일함을 확인했다)
python - <<'PY'
import glob, os, shutil
for d in sorted(os.listdir("data/labels_reviewed")):
    if not d.isdigit(): continue
    for f in glob.glob(f"data/labels_reviewed/{d}/IMG_*_[el]*.npy"):   # edit · label
        shutil.copy2(f, f"dataset/{d}/")
PY
```

전처리가 라벨과 같은 값을 내는지는 `dataset/<날>/_meta.json` 의 `ndci_water` 분위수가
`data/labels_reviewed/<날>/_meta.json` 과 일치하는 것으로 확인합니다.

---

## 지운 것을 되받는 법

```bash
# 재검수 12일만 (34.2 GiB)
python v1/tools/fetch_dataset.py --out-path .data_path

# 다른 그룹까지
python v1/tools/fetch_dataset.py --groups reviewed new_unreviewed
```

어느 촬영일을 받을지는 repo 안의 `_label_provenance.json` 이 정합니다.

```python
# 재라벨링 이전 상태가 필요하면
from huggingface_hub import snapshot_download
snapshot_download(REPO, repo_type="dataset", revision="legacy-v1")
```

### 안 올라간 것 — `_draft.npy`

NDCI 초안이라 **라벨링 UI 전용**입니다. HF 에서 일부러 뺐고(약 14GB 절약) raw 에서
다시 만들 수 있습니다. 학습에는 안 씁니다.

---

## 지우기 전에 확인한 것 (2026-08-12)

`dataset/` 45G 를 지우기 전, 업로드 대상 npy **10,692개 전부**를 HF main 과 대조했습니다.

```
HF 에 없음 0 · 크기 불일치 0
표본 18개 sha256 대조 → 전부 일치
```

`dataset_legacy_labels/` 도 `legacy-v1` 태그와 sha256 이 일치합니다
(main 과는 다름 = 재라벨이 반영된 쪽). 즉 재라벨 **전** 상태가 제대로 박제돼 있습니다.

---

## 아직 안 지운 것

| | 용량 | 왜 남겼나 |
|---|---|---|
| `data/incoming_labels/` | 7.9G | 팀원(팀원A·팀원B) **원본 인계자료**. HF 에 없다. 병합 결과(`data/labels_reviewed/`)만 올라가 있어 병합 과정을 다시 검증하려면 이게 유일하다 |
| `data/raw_kwater/` | 107G | **원본 사진.** 이게 없으면 아무것도 재생성 못 한다 |

### raw 는 24 촬영일 전부 있다 (2026-08-13)

구글 드라이브 `folders/1Xb4DN1YL1G47QKmddgGLB_ElGgjdxn3N` 의 24 폴더를 zip 으로 받아 채웠습니다.
08-12 배치에서 `20221011`·`20230910` 두 개(번호 011·016)가 받아지다 끊겨 22일만 들어갔고,
08-13 에 다시 받아 채웠습니다. 전 파일 zip 목록 대조 완료 — 누락 0 · 크기 불일치 0.

라벨 22일(HF) + 미완 2일(`dataset_pending`) = 24일 이고 **raw 24일과 정확히 맞습니다.**
2022·2023 통합본 `.egg` 원본은 `folders/1i3u7b2Ynl8VekjRB3rku99eA424mxgxI` 에 있습니다.
