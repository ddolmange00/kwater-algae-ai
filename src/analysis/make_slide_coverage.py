# -*- coding: utf-8 -*-
"""발표 슬라이드 1장 — "적용 지역: 대청호에서 끝나지 않는다".

    uv run python src/analysis/make_slide_coverage.py

원본 덱(중간발표_기전기전_발표자료_최종버전.pptx)의 시각 규격을 그대로 따른다.
실측으로 뽑은 규격 = 13.333x7.5in · 맑은 고딕 · 본문 #111111 · 테두리 #DDDDDD
· 보조 #888888 · 부연 #444444 · 카드 좌측 0.75in / 폭 11.83in.

레이아웃을 한 곳(LAYOUT)에 정의하고 pptx 와 미리보기 PNG 를 같은 좌표로 굽는다
— 파워포인트를 못 여는 자리에서도 결과를 눈으로 확인하기 위해서다.

산출: data/03_derived/slides/적용지역_확장성.pptx  ·  같은 이름의 .png
"""

import os

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

from _paths import DERIVED  # noqa: E402

SCENES_DIR = os.path.join(DERIVED, "dam_scenes")
OUT = os.path.join(DERIVED, "slides")
FONT = "맑은 고딕"
TTF = r"C:\Windows\Fonts\malgun.ttf"
TTF_B = r"C:\Windows\Fonts\malgunbd.ttf"

INK, MUTE, SUB, LINE, WASH = "111111", "888888", "444444", "DDDDDD", "F2F2F2"

L, W = 0.75, 11.83                     # 본문 좌측·폭 (원본 덱과 동일)

# 왼쪽부터: 우리가 한 곳 1 + 확장 가능한 곳 4
DAMS = [
    ("daecheong", "대청댐", "금강 · 대청호",   "학습 · 검증 완료", True),
    ("soyang",    "소양강댐", "북한강 · 소양호", "적용 가능",       False),
    ("chungju",   "충주댐",  "남한강 · 충주호", "적용 가능",       False),
    ("andong",    "안동댐",  "낙동강 · 안동호", "적용 가능",       False),
    ("hapcheon",  "합천댐",  "황강 · 합천호",   "적용 가능",       False),
]

REASONS = [
    ("01", "지점별 회귀식이 없다",
     "5밴드 반사율만 받는 단일 모델.\n지역마다 식을 새로 맞추지 않는다."),
    ("02", "물마스크에 기대지 않는다",
     "수역 형상·경계를 전제하지 않는다.\n호소·하천 어느 형태든 같은 절차."),
    ("03", "필요한 건 입력 규격 하나",
     "MicaSense 5밴드 정사영상 하나.\nRaw 폴더 등록하면 끝까지 자동."),
]

IMG_W, IMG_H = 2.222, 1.389            # 위성사진 1600x1000 과 같은 1.6:1
GAP = (W - IMG_W * 5) / 4
IMG_T = 2.34


def xs(i):
    return L + i * (IMG_W + GAP)


def build():
    """그리기 명령 목록을 만든다. 두 렌더러가 이걸 공유한다."""
    e = []
    e.append(("text", L, 0.50, 9.00, 0.28, "04 향후 계획", 11, False, MUTE, "l"))
    e.append(("text", L, 0.88, W, 0.80, "적용 지역 — 대청호에서 끝나지 않는다",
              30, False, INK, "l"))
    e.append(("text", L, 1.76, W, 0.34,
              "MicaSense 5밴드 다중분광 영상만 있으면, 어느 수역이든 같은 모델이 그대로 녹조 분포도를 그린다",
              12.5, False, SUB, "l"))

    for i, (slug, name, river, badge, ours) in enumerate(DAMS):
        x = xs(i)
        e.append(("image", x, IMG_T, IMG_W, IMG_H, os.path.join(SCENES_DIR, f"{slug}.jpg")))
        e.append(("rect", x, IMG_T, IMG_W, IMG_H, None, LINE))
        e.append(("text", x, IMG_T + IMG_H + 0.10, IMG_W, 0.30, name, 13.5, True, INK, "l"))
        e.append(("text", x, IMG_T + IMG_H + 0.40, IMG_W, 0.24, river, 9.5, False, MUTE, "l"))
        bt = IMG_T + IMG_H + 0.70
        e.append(("rect", x, bt, 1.62 if ours else 1.20, 0.32,
                  INK if ours else None, INK))
        e.append(("text", x, bt, 1.62 if ours else 1.20, 0.32, badge,
                  10, True, "FFFFFF" if ours else INK, "c"))

    e.append(("line", L, 5.16, W))
    e.append(("text", L, 5.28, W, 0.26, "왜 다른 지역에서도 되는가", 9.5, False, MUTE, "l"))

    cw = (W - 0.36) / 3
    for i, (no, head, body) in enumerate(REASONS):
        x = L + i * (cw + 0.18)
        e.append(("rect", x, 5.58, cw, 1.24, "FFFFFF", LINE))
        e.append(("text", x + 0.30, 5.76, 0.36, 0.28, no, 10, True, MUTE, "l"))
        e.append(("text", x + 0.74, 5.74, cw - 1.04, 0.32, head, 13, True, INK, "l"))
        e.append(("text", x + 0.30, 6.14, cw - 0.60, 0.56, body, 10.5, False, SUB, "l"))

    e.append(("text", L, 7.06, W, 0.26,
              "위성사진 = 국토교통부 브이월드 위성영상 · 각 가로 약 12 km   |   "
              "타 지역 드론 실측 검증은 미실시 — 입력 규격이 같다는 점에 근거한 적용 가능성",
              9, False, MUTE, "l"))
    return e


# ── pptx ────────────────────────────────────────────────────────────────
def to_pptx(e, path):
    from pptx.enum.shapes import MSO_SHAPE
    P = Presentation()
    P.slide_width, P.slide_height = Inches(13.3333), Inches(7.5)
    s = P.slides.add_slide(P.slide_layouts[6])
    for it in e:
        k = it[0]
        if k == "image":
            _, x, y, w, h, p = it
            s.shapes.add_picture(p, Inches(x), Inches(y), Inches(w), Inches(h))
        elif k == "rect":
            _, x, y, w, h, fill, ln = it
            sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y),
                                    Inches(w), Inches(h))
            if fill:
                sh.fill.solid()
                sh.fill.fore_color.rgb = RGBColor.from_string(fill)
            else:
                sh.fill.background()
            sh.line.color.rgb = RGBColor.from_string(ln)
            sh.line.width = Pt(1)
            sh.shadow.inherit = False
        elif k == "line":
            _, x, y, w = it
            sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y),
                                    Inches(w), Emu(9525))
            sh.fill.solid()
            sh.fill.fore_color.rgb = RGBColor.from_string(LINE)
            sh.line.fill.background()
            sh.shadow.inherit = False
        else:
            _, x, y, w, h, t, sz, bold, col, al = it
            tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
            tf = tb.text_frame
            tf.word_wrap = True
            tf.margin_left = tf.margin_right = 0
            tf.margin_top = tf.margin_bottom = 0
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            for j, ln_ in enumerate(t.split("\n")):
                p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
                p.alignment = PP_ALIGN.CENTER if al == "c" else PP_ALIGN.LEFT
                p.line_spacing = 1.25
                r = p.add_run()
                r.text = ln_
                r.font.name = FONT
                r.font.size = Pt(sz)
                r.font.bold = bold
                r.font.color.rgb = RGBColor.from_string(col)
    P.save(path)


# ── 미리보기 PNG (같은 좌표계) ────────────────────────────────────────────
def to_png(e, path, dpi=150):
    def px(v):
        return int(round(v * dpi))

    im = Image.new("RGB", (px(13.3333), px(7.5)), "white")
    d = ImageDraw.Draw(im)
    cache = {}

    def f(sz, bold):
        k = (sz, bold)
        if k not in cache:
            cache[k] = ImageFont.truetype(TTF_B if bold else TTF, int(round(sz * dpi / 72)))
        return cache[k]

    for it in e:
        k = it[0]
        if k == "image":
            _, x, y, w, h, p = it
            im.paste(Image.open(p).convert("RGB").resize((px(w), px(h)), Image.LANCZOS),
                     (px(x), px(y)))
        elif k == "rect":
            _, x, y, w, h, fill, ln = it
            d.rectangle([px(x), px(y), px(x + w), px(y + h)],
                        fill=("#" + fill) if fill else None, outline="#" + ln, width=2)
        elif k == "line":
            _, x, y, w = it
            d.rectangle([px(x), px(y), px(x + w), px(y) + 1], fill="#" + LINE)
        else:
            _, x, y, w, h, t, sz, bold, col, al = it
            fo = f(sz, bold)
            lines = t.split("\n")
            lh = sz * 1.25 * dpi / 72
            total = lh * len(lines)
            cy = px(y) + (px(h) - total) / 2
            for j, s_ in enumerate(lines):
                tw = d.textlength(s_, font=fo)
                tx = px(x) + (px(w) - tw) / 2 if al == "c" else px(x)
                d.text((tx, cy + j * lh + lh * 0.12), s_, font=fo, fill="#" + col)
    im.save(path, quality=95)


def check_fit(e, dpi=150):
    """글이 상자를 넘는지 실제 글꼴로 재서 확인한다 — 넘치면 이름을 찍는다."""
    im = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    bad = 0
    for it in e:
        if it[0] != "text":
            continue
        _, x, y, w, h, t, sz, bold, col, al = it
        fo = ImageFont.truetype(TTF_B if bold else TTF, int(round(sz * dpi / 72)))
        for ln_ in t.splitlines():
            tw = im.textlength(ln_, font=fo) / dpi
            if tw > w + 1e-6:
                bad += 1
                print(f"  넘침 {tw:.2f}in > {w:.2f}in  {ln_[:36]!r}")
    print(f"넘침 {bad}건")
    return bad


def main():
    os.makedirs(OUT, exist_ok=True)
    e = build()
    check_fit(e)
    pp = os.path.join(OUT, "적용지역_확장성.pptx")
    pn = os.path.join(OUT, "적용지역_확장성.png")
    to_pptx(e, pp)
    to_png(e, pn)
    print(f"→ {pp}  {os.path.getsize(pp)/1e6:.2f}MB")
    print(f"→ {pn}  {os.path.getsize(pn)/1e6:.2f}MB")


if __name__ == "__main__":
    main()
