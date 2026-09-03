# notebooks/

파이프라인 세대(`v1` / `v2`)와 **역할**로 나눠 두었다. 위에서 아래로 실행한다.

```
common/   버전 무관 — 코드 받기 · 환경 만들기
  01_pull_repo.ipynb     GitHub pull (토큰 처리 포함)
  02_setup_venv.ipynb    venv 생성 + 패키지 설치 + CUDA 검증
  09_fix_git.ipynb       git 이 꼬였을 때만

v1/       현행 파이프라인 (상대반사율). 지금 학습·평가는 전부 여기.
  10_fetch_data.ipynb    HF 에서 학습용 촬영일만 받기 + 점검 + 이전 산출물 정리
  20_train.ipynb         UNet vs Attention UNet 동시 학습
  30_results.ipynb       곡선 · 예측 · 오차맵
  40_upload_models.ipynb 학습된 모델 HF 업로드

v2/       절대반사율 파이프라인. 아직 노트북 없음 (README 참고)

_archive/ 옛 노트북. 실행하지 말 것 — 왜 남겨뒀는지는 각 파일 첫 셀에 적어 뒀다.
```

## 서버에서 처음부터

```
common/01_pull_repo → common/02_setup_venv → v1/10_fetch_data → v1/20_train → v1/30_results
```

두 번째부터는 `01_pull_repo` 와 `10_fetch_data` 만 다시 돌리면 된다.

## 노트북 사이의 연결

`v1/10_fetch_data` 가 `.data_state.json` 에 **데이터 경로 · 커밋 해시 · 촬영일 목록**을
남기고, `v1/20_train` 이 그걸 읽는다. 그래서 두 노트북을 따로 돌려도 어긋나지 않고,
학습 결과에 "어느 정답지로 돌았는지"가 기록된다.
