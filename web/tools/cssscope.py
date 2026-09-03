# -*- coding: utf-8 -*-
"""CSS 를 한 뿌리 아래로 가둔다 — 한 페이지에 앱 넷을 얹기 위한 것.

    python web/tools/cssscope.py --build                       kit.scoped.css · components.scoped.css 재생성
    python web/tools/cssscope.py a.css b.css --scope .pg-label -o out.css

생성 파일 둘 (손으로 고치지 않는다 — 원본을 고치고 --build):
    greenalgae/webkit/kit.css          → web/app/css/kit.scoped.css         (.pg-tool)   도구 판 셋의 키트
    web/app/css/components.css  → web/app/css/components.scoped.css  (.nr)        녹조누리 자기 컴포넌트
label.css · train.css · viewer.css 는 처음에 이 도구로 만들었지만 그 뒤 손질이 들어가 **원본**이다.

규칙:
    .btn            →  .pg-label .btn
    html, body      →  .pg-label            (지면 = 판 뿌리)
    :root           →  .pg-label
    body.x / html:has(..)  →  .pg-label.x / .pg-label:has(..)
    *, *::before    →  .pg-label *, .pg-label *::before
    @media / @supports / @container 안쪽도 같은 규칙
    @font-face / @keyframes / @import / @charset  그대로

**왜 이렇게 하나.** 라벨링·학습·뷰어는 각자 자기 body 를 기준으로 짜였고
(`body{overflow:hidden}` · `.screen{position:fixed}`), 녹조누리와 같은 이름을 쓴다
(`.sec` `.tbl` `.chip` `.btn` `.empty`). 한 DOM 에 그대로 넣으면 서로를 덮어쓴다.
선택자마다 판 뿌리(`.pg-<앱>`)를 앞에 붙이면 네 앱의 CSS 가 한 파일 안에서도 섞이지 않는다.

**한계.** 셀렉터 안의 문자열·괄호를 대충 다룬다 — `:is(a, b)` 처럼 괄호 안에 쉼표가
있으면 괄호 깊이를 보고 쪼개지 않는다. 이 저장소의 CSS 에는 그것으로 충분하다.
`position:fixed` 는 바꾸지 않는다 — 판 안에 가둬야 하는 것(.screen)은 앱 포팅 때
손으로 `absolute` 로 고친다.
"""
from __future__ import annotations

import argparse
import re
import sys

KEEP_AT = ("@font-face", "@keyframes", "@-webkit-keyframes", "@import", "@charset",
           "@namespace", "@page", "@counter-style", "@property")
NEST_AT = ("@media", "@supports", "@container", "@layer", "@document")


def strip_comments(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def split_selectors(sel):
    out, depth, cur = [], 0, []
    for ch in sel:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        out.append("".join(cur).strip())
    return out


_ROOTISH = re.compile(r"^(html|body|:root)(?=$|[\s.:#\[>+~,])")


def scope_one(sel, scope):
    sel = sel.strip()
    if not sel:
        return sel
    # 「html body .x」 처럼 지면이 앞에 둘 서면 하나로 접는다
    sel = re.sub(r"^html\s+body(?=$|[\s.:#\[>+~])", "body", sel)
    if _ROOTISH.match(sel):
        return _ROOTISH.sub(scope, sel, count=1)
    return scope + " " + sel


def scope_block(css, scope):
    """중괄호를 따라가며 셀렉터만 바꾼다. 선언부는 손대지 않는다."""
    out, i, n = [], 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            out.append(css[i:])
            break
        head = css[i:j]
        # 한 블록의 셀렉터/at-규칙 = 마지막 `}` 또는 `;` 이후
        k = max(head.rfind("}"), head.rfind(";"))
        pre, sel = head[:k + 1], head[k + 1:]
        out.append(pre)
        s = sel.strip()
        # 블록 끝 찾기 (중첩 고려)
        depth, e = 0, j
        while e < n:
            if css[e] == "{":
                depth += 1
            elif css[e] == "}":
                depth -= 1
                if depth == 0:
                    break
            e += 1
        body = css[j + 1:e]
        if s.startswith("@"):
            if s.startswith(KEEP_AT):
                out.append(sel + "{" + body + "}")
            elif s.startswith(NEST_AT):
                out.append(sel + "{" + scope_block(body, scope) + "}")
            else:                                   # 모르는 at-규칙은 그대로
                out.append(sel + "{" + body + "}")
        else:
            lead = sel[:len(sel) - len(sel.lstrip())]
            scoped = ", ".join(scope_one(x, scope) for x in split_selectors(s))
            out.append(lead + scoped + " {" + body + "}")
        i = e + 1
    return "".join(out)


def scope_css(css, scope):
    return scope_block(strip_comments(css), scope)


BUILD = (
    # 원본 → 가둘 이름 → 생성 파일. 원본을 고쳤으면 `python web/tools/cssscope.py --build`.
    (("greenalgae/webkit/kit.css",),           ".pg-tool", "web/app/css/kit.scoped.css"),
    (("web/app/css/components.css",),   ".nr",      "web/app/css/components.scoped.css"),
)


def build():
    import os
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for srcs, scope, out in BUILD:
        parts = []
        for f in srcs:
            with open(os.path.join(root, f), encoding="utf-8") as fp:
                parts.append("/* ── %s ── */\n" % f + scope_css(fp.read(), scope))
        text = ("/* 생성 파일 — 손으로 고치지 말 것. web/tools/cssscope.py --build 가 %s 를 %s 아래로 가둔 것. */\n"
                % (", ".join(srcs), scope)) + "\n".join(parts) + "\n"
        with open(os.path.join(root, out), "w", encoding="utf-8", newline="\n") as fp:
            fp.write(text)
        print("  %s  ←  %s  (%s)" % (out, ", ".join(srcs), scope))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--scope", default=None, help="예: .pg-label")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--build", action="store_true", help="kit · components 생성 파일을 다시 만든다")
    a = ap.parse_args()
    if a.build:
        return build()
    if not a.files or not a.scope:
        ap.error("files 와 --scope 가 필요하다 (또는 --build)")
    parts = []
    for f in a.files:
        with open(f, encoding="utf-8") as fp:
            parts.append("/* ── %s ── */\n" % f.replace("\\", "/") + scope_css(fp.read(), a.scope))
    text = ("/* 생성 파일 — 손으로 고치지 말 것. web/tools/cssscope.py 가 %s 를 %s 아래로 가둔 것. */\n"
            % (", ".join(x.replace("\\", "/") for x in a.files), a.scope)) + "\n".join(parts) + "\n"
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(text)
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
