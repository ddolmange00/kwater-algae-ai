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
if 실패 == 0:
    print("🎉 환경 세팅 완료! 이제 작업을 시작할 수 있습니다.")
else:
    print("⚠️  실패한 패키지가 있습니다. Claude에게 위 메시지를 보여주세요.")
print("=" * 50)
