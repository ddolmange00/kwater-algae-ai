# -*- coding: utf-8 -*-
"""작업 기록 — 누가 언제 무엇을 했나. `<DATA>/audit.jsonl` 한 줄에 하나.

로그인은 없다 (내부 계정 체계를 모르는 외주 화면이라). 대신 첫 화면(스플래시)에서 이름을
받아 브라우저에 두고, 화면이 보내는 모든 POST 에 `X-Nuri-User` 로 실어 보낸다. 서버는
그 이름과 함께 무엇을 했는지 한 줄 남긴다 — 출동 지시 · 산출 실행 · 라벨 저장 · 지역 전환 …
읽기(GET)는 남기지 않는다.

    {"ts": "2026-08-26T16:40:12+09:00", "user": "홍길동", "action": "산출 실행", "detail": "합성 20221013", "path": "/api/run"}
"""
from __future__ import annotations

import datetime
import json
import os
import re
import threading

from web.paths import DATA, KST

FILE = os.path.join(DATA, "audit.jsonl")
_LOCK = threading.Lock()

# 경로 → (작업 이름, 본문에서 뽑을 내용)
def summarize(path, body):
    b = body if isinstance(body, dict) else {}
    g = lambda *ks: " ".join(str(b[k]) for k in ks if b.get(k) not in (None, ""))   # noqa: E731
    if path == "/api/run":
        return "산출 실행", g("kind", "date")
    if path == "/api/scum":
        return ("스컴 되돌리기" if b.get("restore") else "스컴 보정"), g("date")
    if path == "/api/ticket":
        return ("지시 변경" if b.get("id") else "지시 작성"), g("id", "status", "work", "hotspot")
    if path == "/api/crew":
        return ("인력 삭제" if b.get("delete") else "인력 변경" if b.get("id") else "인력 추가"), g("id", "name", "status")
    if path == "/api/asset":
        return ("장비 삭제" if b.get("delete") else "장비 변경" if b.get("id") else "장비 추가"), g("id", "name", "state")
    if path == "/api/sites":
        return ("지점 삭제" if b.get("delete") else "지점 변경" if b.get("id") else "지점 추가"), g("id", "name", "group")
    if path == "/api/jobs/cancel":
        return "작업 중단", g("id")
    if path == "/api/regions":
        return "지역 설정 저장", g("active")
    if path == "/api/region/switch":
        return "지역 전환", g("id")
    if path == "/api/restart":
        return "서버 재시작", ""
    if path == "/api/setup/install":
        return "설치", g("group") or ", ".join(map(str, b.get("packages") or []))
    if path == "/api/setup/verify":
        return None, None
    if path == "/api/browse":
        return None, None
    m = re.match(r"/api/label/preprocess/(\d+)", path)
    if m:
        return "전처리", m.group(1)
    m = re.match(r"/api/label/ai/(\d+)", path)
    if m:
        return "AI 사전 라벨", m.group(1)
    m = re.match(r"/api/label/aijob/(\d+)/cancel", path)
    if m:
        return "AI 사전 라벨 중단", m.group(1)
    m = re.match(r"/api/label/cap/(\d+)/(\w+)/save", path)
    if m:
        return "라벨 저장", m.group(1) + " IMG_" + m.group(2)
    if path == "/api/label/raw":
        return "원본 폴더 변경", g("path")
    if path == "/api/train/start":
        return "학습 시작", g("name", "arch", "preset")
    if path == "/api/train/stop":
        return "학습 중지", ""
    if path == "/api/train/apply":
        return "판정 모델 적용", g("name")
    return None, None


def write(user, path, body):
    action, detail = summarize(path, body)
    if not action:
        return
    row = {"ts": datetime.datetime.now().replace(microsecond=0).isoformat() + KST,
           "user": (user or "").strip() or "(이름 없음)", "action": action,
           "detail": detail or "", "path": path}
    with _LOCK:
        os.makedirs(os.path.dirname(FILE), exist_ok=True)
        with open(FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def tail(n=300):
    try:
        with open(FILE, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    out = []
    for line in reversed(lines[-n:]):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out
