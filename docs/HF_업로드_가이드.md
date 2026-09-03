# Hugging Face 데이터셋 업로드 가이드 (팀원용)

> ## ⚠️ 이 문서는 역할이 끝났다
>
> 팀원 라벨 zip 을 모으는 절차였고, 그 작업은 2026-08-06 에 끝났다
> (`greenalgae/learn/merge_relabel.py` 로 병합). 지금 이 repo 의 `main` 은 **학습셋**이라
> 여기에 zip 을 올리면 루트에 수 GB 가 얹히고, 서버가 학습 전에 그걸 같이 내려받는다.
>
> **새 라벨이 오면 이렇게 한다:**
> ```bash
> python greenalgae/learn/merge_relabel.py <받은 zip> ...          # 먼저 시험실행
> python greenalgae/learn/merge_relabel.py <받은 zip> ... --apply  # edit 반영 + -0.03 재라벨
> python archive/v1/tools/make_dataset_card.py                     # 카드 갱신
> python archive/v1/tools/upload_dataset_hf.py --data ./dataset --freeze-as <이전상태이름>
> ```
> `--freeze-as` 가 올리기 전에 현재 `main` 을 브랜치+태그로 박제하므로 이전 라벨은 남는다.
>
> 아래는 당시 절차 그대로다.

촬영일자별 zip을 팀 공용 dataset repo에 올리는 방법.

- **repo**: https://huggingface.co/datasets/Haejyn/kwater-drone-multispectral-chla-mapping
- **업로드 노트북**: `notebooks/_archive/upload_dataset_to_hf.ipynb` (보관)
- **파일 규칙**: 촬영일자 이름의 zip 하나 (예: `20231015.zip`, 최대 50GB)

## 업로드 방법 (노트북)

1. 전달받은 `upload_dataset_to_hf.ipynb`를 Jupyter/VSCode/Colab에서 연다.
2. **셀 1** 실행 — 로그인.
   - 노트북에 `SHARED_TOKEN`이 채워져 있으면 그냥 실행하면 끝.
   - 비어 있으면 본인 토큰을 입력 (아래 "본인 계정으로 올리기" 참고).
3. **셀 2** — `ZIP_PATH`를 본인 zip 경로로 바꾸고 실행. 파일명·용량이 맞는지 확인.
4. **셀 3** 실행 — 업로드. 수 GB면 수십 분 걸리니 커널/노트북을 끄지 말 것.
   중간에 끊기면 셀 3을 다시 실행하면 이어서 올라간다.

## 다운로드 (로그인 불필요, repo가 public일 때)

- 웹: repo 페이지 → Files → 원하는 zip 클릭 → download
- 직접 링크: `https://huggingface.co/datasets/Haejyn/kwater-drone-multispectral-chla-mapping/resolve/main/<파일명>.zip`
- 파이썬:
  ```python
  from huggingface_hub import hf_hub_download
  path = hf_hub_download('Haejyn/kwater-drone-multispectral-chla-mapping',
                         '20231009.zip', repo_type='dataset')
  ```

## 본인 계정으로 올리기 (공유 토큰이 없을 때)

1. https://huggingface.co 계정 생성
2. HF 아이디를 소유자(Haejyn)에게 알려서 repo collaborator로 추가받기
3. https://huggingface.co/settings/tokens → "New token" → **Write** 권한으로 발급
4. 노트북 셀 1 실행 시 토큰 입력

## 자주 겪는 문제

| 증상 | 원인 / 해결 |
|---|---|
| `403 Forbidden` | collaborator 미등록 또는 Read 토큰 사용 → 소유자에게 추가 요청 / Write 토큰 재발급 |
| `DLL load failed while importing hf_xet` | Windows 보안 정책이 가속 모듈 차단 → 셀 3 상단 `HF_HUB_DISABLE_XET` 주석 해제 후 커널 재시작 |
| 업로드 중 네트워크 끊김 | 셀 3 재실행 (이미 올라간 부분은 건너뜀) |
| 50GB 초과 zip | zip을 나눠서 (예: 날짜별·센서별) 업로드 |

## 보안 주의 (토큰이 든 노트북)

- `SHARED_TOKEN`이 채워진 노트북은 **팀 내부(메신저·드라이브)로만** 공유한다.
- GitHub 등 공개 저장소에 push하기 전에 반드시 토큰 값을 지운다.
  공개 repo에서 토큰이 발견되면 Hugging Face가 자동으로 폐기한다.
- 토큰이 유출된 것 같으면 소유자가 https://huggingface.co/settings/tokens 에서 즉시 해당 토큰을 삭제(revoke)하면 된다.
