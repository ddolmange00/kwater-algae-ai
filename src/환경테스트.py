# 환경 세팅 테스트 파일
# VS Code에서 이 파일을 열고 오른쪽 위 ▷(Run Python File) 버튼을 누르면 됩니다.
# 또는 터미널에서:  uv run python 환경테스트.py

import sys

print("=" * 50)
print(" K-water 녹조 탐지 프로젝트 — 환경 테스트")
print("=" * 50)
print(f"파이썬 버전 : {sys.version.split()[0]}")
print(f"실행 경로   : {sys.executable}")
print("-" * 50)

# 핵심 패키지가 전부 임포트되는지 하나씩 확인
패키지목록 = [
    ("yaml", "PyYAML (원래 에러났던 패키지)"),
    ("numpy", "수치 계산"),
    ("pandas", "표 데이터 분석"),
    ("rasterio", "GeoTIFF(드론 영상) 읽기"),
    ("geopandas", "지리 벡터 데이터"),
    ("shapely", "도형 처리"),
    ("cv2", "OpenCV 영상 처리"),
    ("matplotlib", "그래프 시각화"),
    ("folium", "지도 시각화"),
    ("openpyxl", "엑셀(Chl-a 실측자료) 읽기"),
    ("scipy", "과학 계산(형태학·필터)"),
    ("skimage", "밴드 정렬·마스크 정리"),
    ("sklearn", "Chl-a 회귀·교차검증"),
    ("joblib", "학습된 회귀모델 저장/로드"),
    ("tifffile", "5밴드 tif 입출력"),
    ("flask", "웹 라벨러 서버"),
]

성공, 실패 = 0, 0
for 모듈명, 설명 in 패키지목록:
    try:
        mod = __import__(모듈명)
        버전 = getattr(mod, "__version__", "?")
        print(f"  ✅ {모듈명:12s} {버전:12s}  — {설명}")
        성공 += 1
    except Exception as e:
        print(f"  ❌ {모듈명:12s} 임포트 실패  — {e}")
        실패 += 1

print("-" * 50)
print(f"결과: 성공 {성공}개 / 실패 {실패}개")

# GPU 학습용 PyTorch는 별도 설치(CUDA 12.8+ 빌드)라 따로 확인한다.
print("-" * 50)
try:
    import torch

    print(f"  ✅ torch        {torch.__version__:12s}  — 딥러닝")
    if torch.cuda.is_available():
        print(f"     GPU 사용 가능 : {torch.cuda.get_device_name(0)}")
    else:
        print("     ⚠️  GPU 인식 실패 — CPU로만 학습됩니다.")
        print("        CUDA 12.8 빌드로 재설치:")
        print("        uv pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128")
except Exception as e:
    print(f"  ⬜ torch        미설치  — {e}")
    print("     GPU 학습이 필요하면:")
    print("     uv pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128")

# 프로젝트 경로 규약이 깨지지 않았는지 확인 (폴더를 옮기면 여기서 걸린다)
print("-" * 50)
import os

루트 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for 이름, 경로 in [("프로젝트 루트", 루트), ("data/", os.path.join(루트, "data")),
                 ("자료/", os.path.join(루트, "자료"))]:
    표시 = "✅" if os.path.isdir(경로) else "❌"
    print(f"  {표시} {이름:12s} {경로}")

print("=" * 50)
if 실패 == 0:
    print("🎉 기본 환경 세팅 완료! 이제 작업을 시작할 수 있습니다.")
else:
    print("⚠️  실패한 패키지가 있습니다. Claude에게 위 메시지를 보여주세요.")
print("=" * 50)
