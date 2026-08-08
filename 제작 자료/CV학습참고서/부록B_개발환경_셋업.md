# 부록 B. 개발환경 셋업 — 0에서 첫 코드까지

> 📌 이 부록에서 배우는 것
> - 내 컴퓨터에 GPU가 없어도 딥러닝을 공부하는 현실적인 방법
> - Google Colab / Kaggle Notebooks 시작하기
> - (로컬에서 할 경우) 파이썬 가상환경과 패키지 설치
> - Git/GitHub 최소한의 사용법

학습 단계에서는 **내 컴퓨터에 아무것도 설치하지 않아도 됩니다.** 브라우저만 있으면 충분해요. 아래 순서대로 따라오세요.

---

## B-1. 가장 빠른 출발: Google Colab (설치 0)

**Colab**은 구글이 제공하는 무료 클라우드 주피터 노트북입니다. 브라우저에서 파이썬 코드를 실행하고, **무료 GPU**까지 빌려 씁니다.

1. https://colab.research.google.com 접속 → 구글 계정 로그인.
2. `파일 → 새 노트` 클릭.
3. 코드 셀에 `print("hello")` 입력 후 `Shift+Enter`로 실행.
4. **GPU 켜기**: 상단 메뉴 `런타임 → 런타임 유형 변경 → 하드웨어 가속기: GPU → 저장`.
5. 확인:
   ```python
   import torch
   print(torch.cuda.is_available())   # True면 GPU 사용 가능
   print(torch.cuda.get_device_name(0))
   ```

**장점**: 무료, 설치 불필요, PyTorch·NumPy·OpenCV·matplotlib가 이미 깔려 있음.
**한계**: 세션이 일정 시간(대략 12시간 이내, 유휴 약 90분) 지나면 끊기고, 그러면 **메모리의 변수·학습 중이던 모델이 사라집니다.** 무료 GPU 사용량 한도는 공개되지 않고 수요에 따라 변동해요. → 그래서 **모델 가중치·중간 결과는 Google Drive에 저장**하는 습관이 중요합니다.

```python
# Colab에서 내 구글 드라이브 연결하기
from google.colab import drive
drive.mount('/content/drive')
# 이후 '/content/drive/MyDrive/...' 경로에 파일 저장 가능
```

---

## B-2. 본 프로젝트의 추천 메인: Kaggle Notebooks

학습을 넘어 **실제로 모델을 오래 돌릴 때**는 Kaggle이 더 안정적입니다.

- **주당 30시간**의 무료 GPU(NVIDIA P100 또는 T4 ×2)를 줍니다. Colab보다 한도가 **명확**해요.
- 개별 세션 최대 약 9시간, **백그라운드 실행**을 지원해 탭을 닫아도 학습이 계속됩니다.
- Kaggle에 올라온 **공개 데이터셋을 클릭 한 번으로 마운트**할 수 있어, 데이터 기반 프로토타이핑에 최적입니다.

시작: https://www.kaggle.com 가입 → 우측 상단 프로필 → `Settings`에서 **휴대폰 인증**(GPU 활성화 조건) → `Create → New Notebook` → 우측 `Settings`에서 Accelerator를 GPU로.

> 🌊 녹조 프로젝트 연결: 공개 데이터(예: Water Segmentation)를 마운트해 베이스라인을 돌리고, 학교 GPU 서버가 생기면 그쪽으로 옮기는 흐름이 자연스럽습니다.

---

## B-3. (선택) 내 컴퓨터에 직접 환경 만들기

로컬에서 코드를 정리하고 싶다면 **가상환경(virtual environment)**을 꼭 쓰세요. 시스템 파이썬을 직접 더럽히면 나중에 충돌로 고생합니다.

### 방법 1) uv — 2026년 기준 가장 빠르고 깔끔

```bash
# uv 설치 (macOS / Linux)
curl -LsSf https://astral.sh/uv/install.sh | sh

# 프로젝트 폴더에서 가상환경 + 파이썬 버전 지정
uv venv --python 3.12
source .venv/bin/activate          # (Windows: .venv\Scripts\activate)

# 패키지 설치 (CPU 기준 예시)
uv pip install numpy pandas matplotlib opencv-python pillow
uv pip install torch torchvision    # GPU 버전은 pytorch.org 안내 참고
uv pip install segmentation-models-pytorch albumentations
```

### 방법 2) conda — GDAL/rasterio 같은 지리정보 패키지가 많을 때 유리

```bash
# Miniconda 설치 후
conda create -n algae python=3.11
conda activate algae
conda install numpy pandas matplotlib
pip install torch torchvision segmentation-models-pytorch albumentations
```

> 💡 순수 파이썬 패키지만 쓸 거면 **uv**, 위성영상(GeoTIFF)·GDAL 등 C 라이브러리가 섞이면 **conda**가 편합니다. 학습 단계에선 어느 쪽이든 OK.

### 설치 확인
```python
import numpy, cv2, torch, segmentation_models_pytorch as smp
print(numpy.__version__, cv2.__version__, torch.__version__)
```

---

## B-4. Git / GitHub 최소 사용법

코드를 버전 관리하고 팀과 협업하려면 Git이 필요합니다. **딱 이 정도만** 알면 시작할 수 있어요.

```bash
git clone https://github.com/<팀계정>/<레포>.git   # 처음 한 번: 원격 저장소 복제
cd <레포>

# 작업 후
git status                    # 무엇이 바뀌었나 확인
git add .                     # 변경분을 무대에 올리기
git commit -m "U-Net 베이스라인 추가"   # 스냅샷 저장
git pull                      # 원격의 최신 변경 받아오기(충돌 예방: 작업 전 습관)
git push                      # 내 커밋을 원격에 올리기
```

- **`.gitignore`**에 데이터·체크포인트·가상환경을 꼭 넣으세요(용량 폭발 방지):
  ```
  data/
  checkpoints/
  .venv/
  __pycache__/
  *.pth
  ```
- 원본 이미지·모델 가중치는 Git에 직접 넣지 말고 Google Drive / Kaggle Dataset / DVC로 관리합니다.
- 팀 작업은 **브랜치**(각자 작업 → Pull Request로 합치기) 습관을 들이면 충돌이 줄어요.

---

## ✅ 핵심 요약
- 학습 단계는 **Colab(설치 0)** 으로 즉시 시작. GPU는 메뉴에서 켠다.
- 오래 돌릴 땐 **Kaggle(주 30h, 백그라운드)** 이 더 안정적.
- 세션은 끊긴다 → **모델·결과는 Drive에 저장**하는 습관.
- 로컬은 **가상환경(uv 또는 conda)** 필수, 시스템 파이썬 직접 사용 금지.
- Git은 `add → commit → pull → push` 4박자 + `.gitignore`부터.

## 🧠 셀프 체크
1. Colab에서 GPU가 켜졌는지 한 줄로 확인하는 코드는?
   <details><summary>정답 보기</summary>`import torch; print(torch.cuda.is_available())` → True면 OK.</details>
2. 학습하던 모델이 세션 종료로 날아가지 않게 하려면?
   <details><summary>정답 보기</summary>주기적으로 가중치(state_dict)를 Google Drive 등 영구 저장소에 저장한다.</details>
3. 데이터 폴더를 Git에 올리면 안 되는 이유는?
   <details><summary>정답 보기</summary>용량이 너무 커서 저장소가 비대해지고 협업이 느려진다. `.gitignore`로 제외하고 별도 저장소(Drive/DVC)로 관리한다.</details>

## 📚 더 깊이 보기
- Google Colab 공식 소개 — https://colab.research.google.com — 설치 없이 바로 시작
- Kaggle Notebooks 문서 — https://www.kaggle.com/docs/notebooks — 무료 GPU·데이터셋 마운트
- uv 공식 문서 — https://docs.astral.sh/uv/ — 빠른 파이썬 환경/패키지 관리
- GitHub Git 핸드북 — https://docs.github.com/get-started — Git 기초 한국어 가이드 포함
