# -*- coding: utf-8 -*-
"""
최종 기획서 pptx 에서 발표용 실물 자산 추출 → 자료/발표그림/기획서추출/

원본 = 문서/발표/K-water_녹조탐지_기획서_기전기전_팀원_최종.pptx (ppt/media)
실행 = python src/scripts/extract_deck_assets.py
"""
import os
import zipfile
import io

from PIL import Image

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PPTX = os.path.join(PROJ, "문서", "기획·발표",
                    "K-water_녹조탐지_기획서_기전기전_팀원_최종.pptx")
OUT = os.path.join(PROJ, "자료", "발표그림", "기획서추출")
os.makedirs(OUT, exist_ok=True)

# media 파일명 → (출력명, 설명)
PICK = {
    "image1.jpeg":  ("스컴근접_2017예시.jpg",  "녹조 스컴 근접 실물 (2017 예시)"),
    "image2.jpeg":  ("대청호전경_2024.jpg",    "대청호 전경 — 호수 전체 짙은 초록 (2024 실사진)"),
    "image28.png":  ("지도_광역_3지점.png",    "위성 지도 광역 — 3지점 수질·댐·기상 (2022-08-12)"),
    "image29.png":  ("지도_정답점_경로1.png",  "위성 지도 + AI Hub 정답점 주행 경로 (회남면)"),
    "image30.png":  ("지도_정답점_경로2.png",  "위성 지도 + AI Hub 정답점 주행 경로 (다른 촬영일)"),
    "image13.png":  ("라벨툴_원본프레임.png",  "라벨링 툴 — 원본 자연색 (회남 2022-09-16)"),
    "image41.png":  ("라벨툴_임계낮음.png",    "NDCI 임계 −0.10 — 전반 검출 · 오탐 다수"),
    "image42.png":  ("라벨툴_임계높음.png",    "NDCI 임계 +0.20 — 확실한 곳만 · 놓침 다수"),
    "image40.png":  ("라벨툴_오탐스크리닝.png", "자동 라벨의 착각(정반사·육지) — 사람 스크리닝 대상"),
}


def main():
    z = zipfile.ZipFile(PPTX)
    names = {os.path.basename(n): n for n in z.namelist() if n.startswith("ppt/media/")}
    for src, (dst, desc) in PICK.items():
        if src not in names:
            print(f"  ⚠ 미발견 {src}")
            continue
        with open(os.path.join(OUT, dst), "wb") as f:
            f.write(z.read(names[src]))
        print(f"  추출 {dst}  ({desc})")

    # 합성 ① — 라벨링 임계 딜레마 (좌 = 임계 낮음 · 우 = 임계 높음)
    a = Image.open(os.path.join(OUT, "라벨툴_임계낮음.png")).convert("RGB")
    b = Image.open(os.path.join(OUT, "라벨툴_임계높음.png")).convert("RGB")
    h = min(a.height, b.height)
    a = a.resize((int(a.width * h / a.height), h))
    b = b.resize((int(b.width * h / b.height), h))
    gap = 14
    sh = Image.new("RGB", (a.width + b.width + gap, h), "white")
    sh.paste(a, (0, 0))
    sh.paste(b, (a.width + gap, 0))
    sh.save(os.path.join(OUT, "라벨툴_임계딜레마.png"))
    print("  합성 라벨툴_임계딜레마.png  (좌 −0.10 오탐↑ · 우 +0.20 놓침↑)")

    # 합성 ② — 지도 정답점 2개 촬영일 (좌우)
    a = Image.open(os.path.join(OUT, "지도_정답점_경로1.png")).convert("RGB")
    b = Image.open(os.path.join(OUT, "지도_정답점_경로2.png")).convert("RGB")
    h = min(a.height, b.height)
    a = a.resize((int(a.width * h / a.height), h))
    b = b.resize((int(b.width * h / b.height), h))
    sh = Image.new("RGB", (a.width + b.width + gap, h), "white")
    sh.paste(a, (0, 0))
    sh.paste(b, (a.width + gap, 0))
    sh.save(os.path.join(OUT, "지도_정답점_2일.png"))
    print("  합성 지도_정답점_2일.png")

    # 식② — 설명서 PDF 2쪽 (녹조 산출 흐름 + NDCI 식)
    try:
        import pymupdf
        pdf = os.path.join(PROJ, "문서", "참고자료", "K-water_제공", "녹조영상분석 설명.pdf")
        pg = pymupdf.open(pdf)[2]
        r = pg.rect
        clip = pymupdf.Rect(r.x0 + r.width * 0.03, r.y0 + r.height * 0.10,
                            r.x1 - r.width * 0.03, r.y1 - r.height * 0.07)
        pg.get_pixmap(dpi=160, clip=clip).save(os.path.join(OUT, "식2_NDCI_산출흐름.png"))
        print("  추출 식2_NDCI_산출흐름.png  (설명서 2쪽 — 녹조 산출 4단계 + NDCI 식)")
    except ImportError:
        print("  ⚠ pymupdf 없음 — 식② 페이지 추출 생략")

    # 합성 ③ — 라벨링 도구 (좌 = 원본 자연색 · 우 = 오탐 스크리닝 대상)
    a = Image.open(os.path.join(OUT, "라벨툴_원본프레임.png")).convert("RGB")
    b = Image.open(os.path.join(OUT, "라벨툴_오탐스크리닝.png")).convert("RGB")
    h = min(a.height, b.height)
    a = a.resize((int(a.width * h / a.height), h))
    b = b.resize((int(b.width * h / b.height), h))
    sh = Image.new("RGB", (a.width + b.width + gap, h), "white")
    sh.paste(a, (0, 0))
    sh.paste(b, (a.width + gap, 0))
    sh.save(os.path.join(OUT, "라벨툴_원본_오탐.png"))
    print("  합성 라벨툴_원본_오탐.png")



if __name__ == "__main__":
    main()
