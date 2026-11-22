# -*- coding: utf-8 -*-
"""발표 슬라이드 1장 — "기존 알고리즘 식의 문제" (R² 설명 추가판).

    uv run python src/analysis/make_slide_r2.py

`make_slide_coverage.py` 와 같은 구조다 — 레이아웃을 한 곳(build)에 정의하고
pptx 와 미리보기 PNG 를 같은 좌표로 굽는다. 파워포인트를 못 여는 자리에서도
결과를 눈으로 확인하기 위해서다.

⚠ 이 파일은 **파란 템플릿 덱**(Problem / Solution 섹션 머리를 쓰는 쪽)용이다.
  흑백 중간발표 덱의 양식(`_deckstyle.py`)과 색이 다르므로 그쪽을 import 하지 않는다.
  `_deckstyle.py` 를 고치면 그림 24장을 다시 구워야 한다는 경고가 그 파일에 있다.

⚠ 템플릿 원본 파일이 이 PC 에 없어 **색·글꼴은 슬라이드 이미지를 보고 맞춘 값**이다.
  원본과 미세하게 다르면 아래 ACCENT/SCRIPT 두 상수만 고치면 전부 따라 바뀐다.

── 원문 대조로 고친 것 (2026-08-27) ──────────────────────────
  · "고미교" → **고령교**  (2019 보고서 낙동강 신규지역 5개소에 '고미교'는 없다)
  · "R² 0.5 기준" → **참고선 0.5**  (법정·공식 기준이 아니라 관례선이다)
  · 그림 안의 화살표 해석문("설명력 우수/부족")을 걷어내고 슬라이드 본문으로 옮김
    (PRINCIPLES §7-6-b — 그림 안에는 데이터와 데이터 이름만)

산출: data/03_derived/slides/기존식_R2설명.pptx  ·  같은 이름의 .png
"""

import os

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from _paths import DERIVED  # noqa: E402

OUT = os.path.join(DERIVED, "slides")

# ── 글꼴 ──────────────────────────────────────────────────────────────
FONT_K = "맑은 고딕"          # 본문 — 덱 본문 글꼴과 같은 것
FONT_S = "Segoe Script"       # 섹션 머리 · 번호 · 쪽번호 (템플릿의 손글씨체)
TTF = {
    ("k", False): r"C:\Windows\Fonts\malgun.ttf",
    ("k", True): r"C:\Windows\Fonts\malgunbd.ttf",
    ("s", False): r"C:\Windows\Fonts\segoesc.ttf",
    ("s", True): r"C:\Windows\Fonts\segoescb.ttf",
}

# ── 색 ────────────────────────────────────────────────────────────────
ACCENT = "1F7AC8"   # 템플릿 파랑 — 섹션 머리 · 제목 띠
DEEP = "16375F"     # 강조(대청댐) — 짙은 남색
BAR = "A8C8E8"      # 일반 막대 — 연파랑
INK = "111111"      # 1차 잉크
SUB = "444444"      # 2차 잉크
MUTE = "888888"     # 흐린 글자
LINE = "DDDDDD"     # 격자
WASH = "F4F8FC"     # 카드 바탕
EDGE = "D6E4F2"     # 카드 테두리
RED = "C0392B"      # 참고선

L, W = 0.75, 11.83  # 본문 좌측·폭

# ── 자료 (2019 무인항공모니터링 본보고서 표 5-8) ──────────────────────
# 문서/기획/01_문제상황/과거보고서/2019보고서/05_알고리즘개선_녹조분포도.md §3-3
SITES = [
    ("보현산", 0.815, False),
    ("신천합류", 0.700, False),
    ("충주댐", 0.664, False),
    ("강정고령", 0.650, False),
    ("사문진교", 0.540, False),
    ("고령교", 0.510, False),
    ("용소천합류", 0.440, False),
    ("대청댐", 0.291, True),
]

# ── 차트 자리 ─────────────────────────────────────────────────────────
PX, PW = 6.10, 6.30          # 플롯 좌측·폭
PT, PB = 2.62, 5.92          # R²=1.0 위치 · 바닥선
PH = PB - PT
SLOT = PW / len(SITES)
BARW = 0.50


def ypos(v):
    """R² 값 → 슬라이드 y 좌표(inch)."""
    return PB - PH * v


def build():
    """그리기 명령 목록. 두 렌더러가 이걸 공유한다."""
    e = []

    # ── 머리 ──────────────────────────────────────────────────────────
    e.append(("text", L, 0.26, 3.0, 0.46, "Problem", 25, True, ACCENT, "l", "s"))
    e.append(("line", L, 0.80, W, ACCENT, 1.6))

    # 제목 띠
    e.append(("round", L, 1.02, 5.95, 0.76, ACCENT, None))
    e.append(("text", L + 0.34, 1.02, 0.70, 0.76, "2", 30, True, "FFFFFF", "l", "s"))
    e.append(("text", L + 1.05, 1.02, 4.60, 0.76, "기존 알고리즘 식의 문제",
              21, True, "FFFFFF", "c", "k"))

    # ── 왼쪽 — R² 설명 ────────────────────────────────────────────────
    CW = 4.25
    e.append(("rect", L, 2.14, CW, 1.34, WASH, EDGE))
    e.append(("text", L + 0.28, 2.34, CW - 0.56, 0.30,
              "R² (결정계수)", 15, True, INK, "l", "k"))
    e.append(("text", L + 0.28, 2.68, CW - 0.56, 0.28,
              "관측된 값의 변동 중 그 식이 설명해 낸 비율", 11.5, False, SUB, "l", "k"))
    e.append(("line", L + 0.28, 3.02, CW - 0.56, LINE, 1.0))
    e.append(("text", L + 0.28, 3.08, CW - 0.56, 0.28,
              "1.0 = 완전히 설명    ·    0 = 전혀 설명 못 함",
              10.5, False, MUTE, "l", "k"))

    # 대청댐 강조
    e.append(("text", L, 3.66, 2.10, 0.82, "0.291", 42, True, DEEP, "l", "k"))
    e.append(("text", L + 2.16, 3.74, 2.10, 0.30, "대청댐", 15, True, INK, "l", "k"))
    e.append(("text", L + 2.16, 4.06, 2.10, 0.28, "8개 지점 중 최하위", 11, False, MUTE, "l", "k"))
    e.append(("text", L, 4.62, CW, 0.30,
              "실제 변동의 약 29% 만 설명한다", 13.5, True, INK, "l", "k"))
    e.append(("text", L, 4.94, CW, 0.30,
              "나머지 71% 는 이 식 밖에 있다", 13.5, True, DEEP, "l", "k"))

    # 주의
    e.append(("line", L, 5.42, CW, LINE, 1.0))
    e.append(("text", L, 5.54, CW, 0.28,
              "R² 는 정확도가 아니라 설명력이다", 11.5, True, SUB, "l", "k"))
    e.append(("text", L, 5.84, CW, 0.52,
              "게다가 이 값은 학습에 쓴 자료에 다시 맞춰 본 적합 R² 다.\n"
              "새 자료에 대한 교차검증 R² 는 보고서에 없다.",
              10.5, False, MUTE, "l", "k"))

    # ── 오른쪽 — 지점별 R² ────────────────────────────────────────────
    e.append(("text", PX - 0.62, PT - 0.44, 1.20, 0.26, "R²", 10.5, True, SUB, "l", "k"))
    e.append(("text", PX + 1.20, PT - 0.44, PW - 1.20, 0.26,
              "2019 사업 지점별 결정계수", 10.5, False, MUTE, "r", "k"))

    for i in range(6):                       # 0.0 ~ 1.0, 0.2 간격
        v = i * 0.2
        y = ypos(v)
        e.append(("line", PX, y, PW, LINE, 1.0))
        e.append(("text", PX - 0.62, y - 0.13, 0.50, 0.26,
                  f"{v:.1f}", 9.5, False, MUTE, "r", "k"))

    # 참고선 0.5 — 색이 아니라 파선으로 가른다
    y5 = ypos(0.5)
    x = PX
    while x < PX + PW - 0.02:
        e.append(("rect", x, y5 - 0.008, min(0.11, PX + PW - x), 0.016, RED, None))
        x += 0.19
    e.append(("text", PX + PW - 2.40, y5 - 0.38, 2.40, 0.24,
              "참고선 0.5", 9.5, False, RED, "r", "k"))

    for i, (name, v, hi) in enumerate(SITES):
        cx = PX + i * SLOT + SLOT / 2
        top = ypos(v)
        e.append(("rect", cx - BARW / 2, top, BARW, PB - top,
                  DEEP if hi else BAR, None))
        e.append(("text", cx - SLOT / 2, top - 0.30, SLOT, 0.26,
                  f"{v:.3f}", 12 if hi else 10.5, hi, DEEP if hi else INK, "c", "k"))
        e.append(("text", cx - SLOT / 2, PB + 0.10, SLOT, 0.26,
                  name, 10 if hi else 9.5, hi, INK if hi else SUB, "c", "k"))

    e.append(("line", PX, PB, PW, MUTE, 1.0))

    # ── 결론 한 줄 ────────────────────────────────────────────────────
    e.append(("rect", L, 6.52, 0.07, 0.46, ACCENT, None))
    e.append(("text", L + 0.24, 6.52, W - 0.24, 0.46,
              "8개 지점 중 대청댐이 최하위다 — 우리 대상 수역이 곧 그 식이 가장 못 맞힌 곳이다",
              14, True, INK, "l", "k"))

    # ── 각주 · 쪽번호 ─────────────────────────────────────────────────
    e.append(("text", L, 7.08, W - 1.0, 0.26,
              "2019 무인항공모니터링 본보고서 표 5-8  ·  지점 전용 14변수 log 다중회귀  ·  "
              "지점당 관측 10회  ·  보고서 원문 \"모형의 적합성이 부족\"",
              9, False, MUTE, "l", "k"))
    e.append(("text", L + W - 0.90, 7.00, 0.90, 0.38, "14", 17, True, ACCENT, "r", "s"))

    return e


# ── pptx ────────────────────────────────────────────────────────────────
def to_pptx(e, path):
    P = Presentation()
    P.slide_width, P.slide_height = Inches(13.3333), Inches(7.5)
    s = P.slides.add_slide(P.slide_layouts[6])

    def box(kind, x, y, w, h, fill, ln):
        sh = s.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
        if fill:
            sh.fill.solid()
            sh.fill.fore_color.rgb = RGBColor.from_string(fill)
        else:
            sh.fill.background()
        if ln:
            sh.line.color.rgb = RGBColor.from_string(ln)
            sh.line.width = Pt(1)
        else:
            sh.line.fill.background()
        sh.shadow.inherit = False
        return sh

    for it in e:
        k = it[0]
        if k == "rect":
            box(MSO_SHAPE.RECTANGLE, *it[1:])
        elif k == "round":
            sh = box(MSO_SHAPE.ROUNDED_RECTANGLE, *it[1:])
            sh.adjustments[0] = 0.12
        elif k == "line":
            _, x, y, w, col, th = it
            box(MSO_SHAPE.RECTANGLE, x, y, w, th / 72.0, col, None)
        else:
            _, x, y, w, h, t, sz, bold, col, al, fnt = it
            tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
            tf = tb.text_frame
            tf.word_wrap = True
            tf.margin_left = tf.margin_right = 0
            tf.margin_top = tf.margin_bottom = 0
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            for j, ln_ in enumerate(t.split("\n")):
                p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
                p.alignment = {"c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}.get(al, PP_ALIGN.LEFT)
                p.line_spacing = 1.25
                r = p.add_run()
                r.text = ln_
                r.font.name = FONT_S if fnt == "s" else FONT_K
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

    def f(sz, bold, fnt):
        key = (sz, bold, fnt)
        if key not in cache:
            cache[key] = ImageFont.truetype(TTF[(fnt, bold)], int(round(sz * dpi / 72)))
        return cache[key]

    for it in e:
        k = it[0]
        if k in ("rect", "round"):
            _, x, y, w, h, fill, ln = it
            xy = [px(x), px(y), px(x + w), px(y + h)]
            kw = dict(fill=("#" + fill) if fill else None,
                      outline=("#" + ln) if ln else None, width=2)
            if k == "round":
                d.rounded_rectangle(xy, radius=px(h) * 0.12, **kw)
            else:
                d.rectangle(xy, **kw)
        elif k == "line":
            _, x, y, w, col, th = it
            d.rectangle([px(x), px(y), px(x + w), px(y) + max(1, int(th * dpi / 72))],
                        fill="#" + col)
        else:
            _, x, y, w, h, t, sz, bold, col, al, fnt = it
            fo = f(sz, bold, fnt)
            lines = t.split("\n")
            lh = sz * 1.25 * dpi / 72
            cy = px(y) + (px(h) - lh * len(lines)) / 2
            for j, s_ in enumerate(lines):
                tw = d.textlength(s_, font=fo)
                if al == "c":
                    tx = px(x) + (px(w) - tw) / 2
                elif al == "r":
                    tx = px(x) + px(w) - tw
                else:
                    tx = px(x)
                d.text((tx, cy + j * lh + lh * 0.12), s_, font=fo, fill="#" + col)
    im.save(path, quality=95)


def check_fit(e, dpi=150):
    """글이 상자를 넘는지 실제 글꼴로 재서 확인한다 — 넘치면 이름을 찍는다."""
    im = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    bad = 0
    for it in e:
        if it[0] != "text":
            continue
        _, x, y, w, h, t, sz, bold, col, al, fnt = it
        fo = ImageFont.truetype(TTF[(fnt, bold)], int(round(sz * dpi / 72)))
        for ln_ in t.splitlines():
            tw = im.textlength(ln_, font=fo) / dpi
            if tw > w + 1e-6:
                bad += 1
                print(f"  넘침 {tw:.2f}in > {w:.2f}in  {ln_[:40]!r}")
    print(f"넘침 {bad}건")
    return bad


def main():
    os.makedirs(OUT, exist_ok=True)
    e = build()
    check_fit(e)
    pp = os.path.join(OUT, "기존식_R2설명.pptx")
    pn = os.path.join(OUT, "기존식_R2설명.png")
    to_pptx(e, pp)
    to_png(e, pn)
    print(f"→ {pp}  {os.path.getsize(pp)/1e6:.2f}MB")
    print(f"→ {pn}  {os.path.getsize(pn)/1e6:.2f}MB")


if __name__ == "__main__":
    main()
