# v3/notebooks/ — 클러스터 서버에서 학습하기

역할로 나눠 두었다. 위에서 아래로 실행한다.

```
common/   세대 무관 — 코드 받기 · 환경 만들기
  01_pull_repo.ipynb     GitHub pull (토큰 처리 포함)
  02_setup_venv.ipynb    venv 생성 + 패키지 설치 + CUDA 검증
  09_fix_git.ipynb       git 이 꼬였을 때만

10_fetch_data.ipynb      HF `v3-radiometry` 에서 학습재료 받기 + 점검 + 이전 산출물 정리
20_train.ipynb           UNet vs Attention UNet 동시 학습
30_results.ipynb         곡선 · 예측 · 오차맵
```

## 서버에서 처음부터

```
common/01_pull_repo → common/02_setup_venv → 10_fetch_data → 20_train → 30_results
```

두 번째부터는 `01_pull_repo` 와 `10_fetch_data` 만 다시 돌리면 된다.

## 노트북 사이의 연결

`10_fetch_data` 가 `.data_state.json` 에 **데이터 경로 · 리비전 커밋 · 촬영일 목록**을
남기고, `20_train` 이 그걸 읽는다. 두 노트북을 따로 돌려도 어긋나지 않고, 학습 결과에
"어느 정답지로 돌았는지"가 남는다.

---

## v1 노트북과 무엇이 다른가

받는 **리비전**이 다르다. 그것 하나뿐이다.

| | main | v3-radiometry |
|---|---|---|
| `x` 의 방사보정 | BandSensitivity 상대보정 · 비네팅 생략 | MicaSense a1·a2·a3 · 비네팅 보정 · π·L/E |
| NDCI 임계값 | 전 촬영일 −0.03 | 촬영일마다 다름 (v1 자동양성률을 재현하는 값) |
| `edit` (사람 판단) | — | **같다. 그대로 쓴다** |
| 분할 · 학습코드 · 하이퍼파라미터 | — | **같다** |

**경로도 파일명도 같아서** 리비전을 잘못 잡으면 오류 없이 옛 스케일로 학습하게 된다.
그래서 `10_fetch_data` 가 `_build.json`(v3 에만 있다)과 촬영일별 임계값이 서로 다른지를
확인하고, `20_train` 이 `revision != 'main'` 을 다시 확인한다.

## 학습재료는 어디서 오나

raw 사진은 서버에 없다 (재검수 12일만 해도 50 GiB). 그래서 **raw 가 있는 로컬에서 만들어
올린다.**

```bash
# 로컬 — raw 가 있는 곳에서 한 번만
python v3/learn/fetch.py labels     # 사람 판단 edit·valid·label  (7.9 GiB)
python v3/learn/build.py            # raw + edit → x·valid·label  (약 9분 · 31.5 GiB)
python v3/learn/upload.py           # HF v3-radiometry 브랜치로

# 서버 — 위 노트북 순서대로
```

전처리를 다시 손보면 `build.py` → `upload.py` 만 다시 돌린다. 노트북은 그대로다.
