# 녹조누리 Windows 데모 패키지 계획

## 결론

데모 배포물은 다음 두 개로 나눈다.

1. `Nokjonuri-Windows-x64.zip` — 앱·런타임·모델 1개, 운영 데이터는 빈 상태
2. `Nokjonuri-Demo-Input-YYYYMMDD.zip` — 실제 원본 처리를 시연할 때만 따로 전달하는 5밴드 원본

기본 앱 패키지에는 표본·데모·학습 데이터셋을 넣지 않는다. 화면 시연은 루트의 `더미 데이터 생성.bat`으로만 만들고 `clean`으로 제거한다.

## 1. 지원 환경

- Windows 10/11 64비트
- CPU 기본 실행을 반드시 보장한다.
- NVIDIA GPU가 있으면 설치 마법사가 CUDA용 PyTorch를 선택한다.
- GPU·CUDA가 없어도 화면, 라벨링, 색인, CPU 판정은 실행되어야 한다.
- 완전 오프라인 실행을 위해 포터블 Python 3.11 x64와 고정 버전 wheel을 패키지에 포함한다.

## 2. 포함할 것

- `greenalgae/`, `web/`, `config/`, `docs/` 배포용 문서
- `녹조누리 시작.bat` — **받는 사람이 누르는 단추 하나**. `.venv` 가 없거나 판이 3.11 이
  아니거나 꾸러미가 비면 설치부터 하고 이어서 띄운다
- `데모 설치.bat`, `녹조누리.bat`, `설치.bat`, `더미 데이터 생성.bat`
- `setup.bat`, `run.bat` — 위 둘의 알맹이. 배치끼리 부르는 이름은 ASCII 여야 한다
  (cmd 는 배치에 적힌 한글 파일 이름으로 다른 배치를 못 연다 · 31c3714)
- `시작하는 법.txt` — 압축을 푼 자리에서 바로 보이는 한 장
- `녹조누리 실행.lnk` 생성기와 녹조누리 아이콘
- 모델은 `runs/` 아래 **있는 것을 전부** 담는다 (교수님이 「모델 › 모델 목록」에서
  갈아 끼워 「모델 › 결과 비교」로 견줄 수 있어야 한다). 지금 걸린 것은
  `runs/active.txt` 가 가리키는 한 벌이고, 배포 스크립트가 그 파일을 읽어 정한다
  — 예전처럼 `runs/unet2` 를 코드에 박아 두지 않는다
- 오프라인 설치 파일:
  - Python 3.11 x64 포터블 런타임
  - CPU 기본 wheel: torch, numpy, pillow, rasterio, opencv-python, pyproj, tifffile, imagecodecs, scipy, matplotlib
  - Visual C++ Runtime 확인·안내
- 빈 폴더는 첫 실행이 만든다:
  - `greenalgae/data/ai/{index,alerts,config,ops,members}`
  - `greenalgae/out`, `greenalgae/cache`, `greenalgae/reflect/cache`, `sfm`

## 3. 제외할 것

- `dataset*`, 라벨, 전처리 `*.npy`, Hugging Face 캐시
- 학습 도중 산물 (모델 가중치 자체는 담는다 — 2절)
- `last.pt`, `metrics.csv`, `dataset.json`
- 원본 TIFF, `greenalgae/out`, `sfm`, 판정 캐시, 색인·경보·출동 지시·담당자 데이터
- `.git`, 테스트 산출물, 스크래치, 발표자료, 임시 파일
- 개인 사진. `members` 폴더는 빈 상태로 배포한다.

## 4. 패키지 생성기

`tools/build_demo_package.ps1` 하나가 다음을 자동화한다.

1. Git 작업 트리가 깨끗한지 확인
2. 임시 스테이징 폴더 생성
3. 허용 목록만 복사
4. `runs/active.txt` 가 가리키는 가중치의 SHA-256 과 크기 검사
5. 금지 패턴 검사: `dataset`, `*.npy`, `runs/` 밖의 `*.pt`, 색인 JSON, 원본 TIFF
6. 임시 폴더에서 설치·기동 스모크 테스트
7. `MANIFEST.json` 생성 — 파일명, 크기, SHA-256, 빌드 커밋
8. ZIP 생성과 ZIP 풀기 후 재검증

## 5. 첫 실행 UX

1. 사용자는 `녹조누리 실행.lnk`만 더블클릭한다.
2. 런타임이 없으면 설치 마법사가 오프라인 wheel로 설치한다.
3. 필수 폴더를 만들고 모델 SHA-256를 확인한다.
4. 바탕화면에 녹조누리 아이콘 바로가기를 만든다.
5. 서버 기동 후 `http://127.0.0.1:8014/` 현장 › 현황을 연다.
6. 데이터가 없으면 빈 상태와 다음 행동만 표시한다.

## 6. 데모 입력 패키지

실제 산출 시연이 필요하면 원본을 앱과 분리한다.

- 폴더 구조: `<촬영일>/Blue,Green,Red,Rededge,Nir`
- 개인정보·현장 메모·이전 산출물 제외
- 압축 해제 후 `config/regions.json`의 원본 경로만 지정
- 2022-08-12는 전처리 5밴드 캡처 223개, SfM 비행 고도 충족 219개를 기준으로 QA
- 화면만 시연할 때는 실제 원본 대신 `더미 데이터 생성.bat`을 사용

## 7. 필수 QA

### 깨끗한 Windows 11 VM · Python 없음

- ZIP 풀기 → 바로가기 실행 → 오프라인 설치 → 브라우저 열림
- 기본 사용자 아이콘·이름, 현장 › 현황 착지, 빈 상태 확인
- 더미 생성 → 연습 데이터 표시 → 도움말 화면 25장 → `clean` → 빈 상태
- CPU로 모델 로드·작은 테스트 입력 판정

### NVIDIA GPU Windows 10/11

- GPU 탐지, CUDA wheel 설치, `torch.cuda.is_available()`
- 모델 1개만 목록에 표시되고 판정에 적용되는지
- 2022-08-12 전처리 223개 인식, 시간 간격으로 제외된 캡처 0개
- SfM은 시간 간격으로 제외하지 않고 저고도 4개만 제외
- 정사영상 합성 → AI 판정 → 색인 생성 → 현황 표시

### 패키지 검사

- 학습 데이터셋 0개, 프로필 사진 0개, 운영 데이터 0개
- `*.pt` 정확히 1개
- 색인·경보·담당자·출동 지시·감사 로그 0개
- 모든 파일이 `MANIFEST.json`의 SHA-256와 일치

## 8. 작업 순서

1. 현재 UI·도움말·처리 플로우 마감
2. 2022-08-12 전처리·SfM 재검증
3. 의존성 버전 잠금과 오프라인 wheelhouse 생성
4. `tools/build_demo_package.ps1` 구현
5. 깨끗한 CPU VM 검증
6. NVIDIA GPU PC 검증
7. 실제 데모 입력을 분리 패키지로 생성
8. 최종 ZIP·SHA-256·시연 순서표 인계
