# -*- coding: utf-8 -*-
"""현장 자료 파일을 **비워서** 만든다.

2026-08-26 이전에는 취수탑·대응반·조류제거선 같은 지어낸 표본을 심고 「표본」 배지로
그렸다. 이제 감시지점 · 인력 · 장비는 담당자가 화면(설정 › 감시지점 · 담당자·장비)에서
직접 넣는다 — 지어낸 값이 실무 화면에 남아 있으면 언젠가 진짜로 읽힌다.

    config/sites.json    감시지점  (지도에서 클릭해 추가 · 그룹 1~3)
    ops/crew.json        대응 인력
    ops/assets.json      대응 장비
    ops/tickets.json     출동 지시
"""
from __future__ import annotations

from . import store


def run(force=False, log=print):
    for name in ("sites", "crew", "assets", "tickets"):
        if force or not store.path_exists(name):
            store.save(name, [])
