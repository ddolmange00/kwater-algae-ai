# -*- coding: utf-8 -*-
"""2019 보고서 PDF → 장(章)별 텍스트 분할.

    python src/analysis/extract_2019_pdf.py

176쪽 PDF 를 통째로 읽으면 다루기 어려워 목차 기준으로 장별 파일로 나눈다.
페이지 경계는 목차에 적힌 시작쪽 기준이며, PDF 실제 쪽번호와 1~2쪽 어긋날 수 있어
각 파일 머리에 실제 추출 범위를 적어 둔다.
"""

import os
import re

from pypdf import PdfReader

from _paths import ROOT  # noqa: E402

SRC = os.path.join(ROOT, "문서", "참고자료", "2019_무인항공모니터링",
                   "2019 댐하천 및 하천 무인항공 모니터링 용역 보고서.pdf")
OUT = os.path.join(ROOT, "문서", "참고자료", "2019_무인항공모니터링", "본문_텍스트")

# (파일명, 시작쪽, 끝쪽) — 목차 기준 1-base
CHAPTERS = [
    ("01_과업개요", 1, 17),
    ("02_무인항공촬영_현지조사", 18, 68),
    ("03_영상처리", 69, 99),
    ("04_수질분석", 100, 109),
    ("05_알고리즘개선_녹조분포도", 110, 154),
    ("06_창녕함안보_월류효과", 155, 156),
    ("07_향후_개선방안", 157, 176),
]


def main():
    os.makedirs(OUT, exist_ok=True)
    r = PdfReader(SRC)
    n = len(r.pages)
    print(f"총 {n}쪽")

    # 전체도 한 벌 남긴다 (grep 용)
    full = []
    pages = []
    for i in range(n):
        t = (r.pages[i].extract_text() or "").strip()
        # 머리말 반복 제거
        t = re.sub(r"^2019 댐 및 하천 무인항공 녹조 모니터링 용역\s*", "", t)
        pages.append(t)
        full.append(f"\n\n=== [p{i+1}] ===\n{t}")

    with open(os.path.join(OUT, "_전문.txt"), "w", encoding="utf-8") as f:
        f.write("".join(full))
    print(f"전문 저장: {OUT}/_전문.txt  ({sum(len(p) for p in pages):,}자)")

    for name, a, b in CHAPTERS:
        b = min(b, n)
        body = "".join(f"\n\n=== [p{i+1}] ===\n{pages[i]}" for i in range(a - 1, b))
        head = (f"# 2019 보고서 — {name}\n"
                f"# 추출 범위: p{a} ~ p{b} ({b-a+1}쪽) · 총 {len(body):,}자\n"
                f"# 원본: {os.path.basename(SRC)}\n")
        with open(os.path.join(OUT, f"{name}.txt"), "w", encoding="utf-8") as f:
            f.write(head + body)
        print(f"  {name:<28} p{a:>3}~{b:<3} {len(body):>8,}자")


if __name__ == "__main__":
    main()
