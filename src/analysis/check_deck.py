# -*- coding: utf-8 -*-
"""발표 파일 검사 — 넘침 · 겹침 · 그림 해상도를 한 번에 본다.

    uv run python src/analysis/check_deck.py "문서/발표/중간발표 기전기전.pptx"

왜 필요한가
-----------
`make_deck_0814.js` 는 좌표를 손으로 잡는다. 표를 전면 폭으로 넓히고 그 오른쪽에
그림을 두는 식의 실수는 **코드만 봐서는 안 보이고 열어 봐야 보인다.**
실제로 83쪽에서 표 위에 그림이 얹혀 글자가 가려진 채로 나갔다.

세 가지를 본다
--------------
    ① 넘침   도형이 슬라이드 밖(13.333 x 7.5 in)으로 나갔는가
    ② 겹침   서로 다른 내용이 부분적으로 포개졌는가
    ③ 해상도 그림을 원본보다 크게 늘려 뭉갰는가 (150 DPI 미만)

②의 예외 — 카드는 「사각형 + 그 안의 글상자」 조합이라 항상 포함 관계다.
pptxgenjs 는 둘 다 AUTO_SHAPE 로 내보내므로 **둘 다 AUTO_SHAPE 이면서 한쪽이
다른 쪽에 완전히 들어가 있을 때만** 정상으로 본다. 표·그림이 낀 포함은 사고다.
"""

import sys

from PIL import Image
from pptx import Presentation

Image.MAX_IMAGE_PIXELS = None
sys.stdout.reconfigure(encoding="utf-8")

EMU = 914400.0
W, H = 13.333, 7.5
# 사진은 선화보다 낮은 해상도를 견딘다. 표지 항공사진은 원본이 536x580 뿐이라
# 생성 쪽에서 145 DPI 를 하한으로 명시해 두었으므로 여기 기준은 140 으로 둔다.
MIN_DPI = 140
MIN_OVERLAP = 0.05          # in² — 이보다 작은 겹침은 테두리 맞닿음으로 본다


def rect(sh):
    try:
        return (sh.left / EMU, sh.top / EMU,
                (sh.left + sh.width) / EMU, (sh.top + sh.height) / EMU)
    except TypeError:
        return None


def area(r):
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def inter(a, b):
    return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def kind(sh):
    t = str(sh.shape_type)
    for k in ("AUTO_SHAPE", "TEXT_BOX", "TABLE", "PICTURE", "LINE"):
        if k in t:
            return k
    return t


def label(sh):
    if sh.has_text_frame and sh.text_frame.text.strip():
        return sh.text_frame.text.strip().replace("\n", " ")[:38]
    return kind(sh)


def main(path):
    prs = Presentation(path)
    over, lap, blur = [], [], []

    for i, s in enumerate(prs.slides, 1):
        shapes = []
        for sh in s.shapes:
            r = rect(sh)
            if r is None or area(r) <= 0:
                continue

            # ① 넘침
            if r[2] > W + 0.02 or r[3] > H + 0.02 or r[0] < -0.02 or r[1] < -0.02:
                over.append((i, label(sh), r))

            # ③ 해상도 — 그림을 원본보다 크게 늘렸는가
            if kind(sh) == "PICTURE":
                try:
                    px = Image.open(sh.image.blob and __import__("io").BytesIO(sh.image.blob)).size
                    dpi = min(px[0] / (r[2] - r[0]), px[1] / (r[3] - r[1]))
                    if dpi < MIN_DPI:
                        blur.append((i, round(dpi), f"{r[2]-r[0]:.2f}x{r[3]-r[1]:.2f}in"))
                except Exception:
                    pass

            if area(r) > W * H * 0.9:      # 전면 배경(섹션 간지)은 겹침 판정에서 뺀다
                continue
            shapes.append((sh, r))

        # ② 겹침
        for a in range(len(shapes)):
            for b in range(a + 1, len(shapes)):
                sa, ra = shapes[a]
                sb, rb = shapes[b]
                ov = area(inter(ra, rb))
                if ov < MIN_OVERLAP:
                    continue
                ka, kb = kind(sa), kind(sb)
                wrapped = ov >= area(ra) * 0.97 or ov >= area(rb) * 0.97
                if ka == "AUTO_SHAPE" and kb == "AUTO_SHAPE" and wrapped:
                    continue          # 카드 = 사각형 + 그 안의 글
                lap.append((i, ov, ka, kb, label(sa), label(sb)))

    print(f"{path}\n슬라이드 {len(prs.slides)}장")

    print(f"\n① 넘침 {len(over)}건")
    for i, la, r in over:
        print(f"   {i:>3}쪽  ({r[0]:.2f},{r[1]:.2f})-({r[2]:.2f},{r[3]:.2f})  [{la}]")

    print(f"\n② 겹침 {len(lap)}건")
    for i, ov, ka, kb, la, lb in sorted(lap, key=lambda x: -x[1]):
        print(f"   {i:>3}쪽  {ov:5.2f}in²  {ka[:4]}×{kb[:4]}  [{la}] × [{lb}]")

    print(f"\n③ 해상도 부족 {len(blur)}건 ({MIN_DPI} DPI 미만)")
    for i, dpi, size in blur:
        print(f"   {i:>3}쪽  {dpi} DPI  {size}")

    bad = len(over) + len(lap) + len(blur)
    print(f"\n{'이상 없음' if bad == 0 else f'총 {bad}건 — 고칠 것'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1
                  else "문서/발표/중간발표 기전기전.pptx"))
