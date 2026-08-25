# -*- coding: utf-8 -*-
"""공용 키트 — 네 앱이 같은 색·글꼴·부품을 나눠 쓰는 자리.

    tokens.css   색·글꼴·치수 (서울시립대 전용색)   ← 색을 고칠 곳은 여기 하나다
    kit.css      리셋·표·버튼·칩·배지·입력
    font/        Pretendard Variable (woff2, OFL 1.1)
    MOOD.md      이 디자인이 무엇을 지키는지 (측정값)

앱 서버 넷이 `/_kit/...` 로 이 폴더를 그대로 내려준다. 파이썬 쪽에서 필요한 것은
**어디에 있나(DIR)** 와 **무슨 형식으로 내보내나(ctype)** 뿐이라 그 둘만 둔다.

글꼴을 왜 저장소에 같이 두나: 현장 PC 는 사내망이라 CDN 을 못 받고, 그렇다고
"설치돼 있으면 쓴다" 로 두면 아무 PC 에도 안 깔려 있어 사실상 늘 맑은 고딕이었다.
"""
from __future__ import annotations

import os

DIR = os.path.dirname(os.path.abspath(__file__))

# 확장자를 못 박아 둔다 — 이 폴더 밖은 물론이고 안에서도 이 셋만 나간다.
_CTYPE = {
    ".css":   "text/css; charset=utf-8",
    ".woff2": "font/woff2",
    ".txt":   "text/plain; charset=utf-8",
}


def ctype(path: str) -> str:
    """확장자로 정한다. mimetypes 는 PC 마다 레지스트리를 읽어 답이 갈린다 —
    윈도우에서 .css 가 text/plain 으로 나가면 화면이 통째로 민무늬가 된다."""
    return _CTYPE.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
