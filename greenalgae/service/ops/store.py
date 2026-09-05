# -*- coding: utf-8 -*-
"""JSON 한 파일 = 한 묶음. 읽고 통째로 다시 쓴다.

DB 를 두지 않은 이유는 규모다 — 한 저수지의 대응 인력·장비·지시는 수백 건이고
동시에 쓰는 사람은 상황실 한둘이다. 자물쇠 하나로 충분하다. 규모가 커지면
이 파일의 `load`/`save` 만 갈아끼우면 된다 (부르는 쪽은 형태를 모른다).

    config/sites.json    감시구역 — 취수탑처럼 "여기에 오면 경보" 인 곳
    ops/crew.json        대응 인력
    ops/assets.json      대응 장비
    ops/tickets.json     출동 지시
"""
from __future__ import annotations

import json
import os
import threading

from greenalgae.paths import CONFIG_DIR, OPS_DIR, ensure

WHERE = {"sites": CONFIG_DIR, "crew": OPS_DIR, "assets": OPS_DIR, "tickets": OPS_DIR,
         "prefs": CONFIG_DIR}   # prefs — 현장이 바꾸는 값 (구역 묶는 여유 등)
_LOCK = threading.Lock()


def path_of(name):
    return os.path.join(WHERE[name], name + ".json")


def path_exists(name):
    return os.path.exists(path_of(name))


def load(name):
    p = path_of(name)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(name, rows):
    ensure(WHERE[name])
    tmp = path_of(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path_of(name))
    return rows


def put(name, row, key="id"):
    """있으면 갱신, 없으면 추가. 바뀐 행을 돌려준다."""
    with _LOCK:
        rows = load(name)
        for i, r in enumerate(rows):
            if r.get(key) == row.get(key):
                rows[i] = dict(r, **row)
                save(name, rows)
                return rows[i]
        rows.append(row)
        save(name, rows)
        return row


def remove(name, rid, key="id"):
    with _LOCK:
        rows = load(name)
        keep = [r for r in rows if r.get(key) != rid]
        if len(keep) != len(rows):
            save(name, keep)
        return len(keep) != len(rows)


def next_id(name, prefix):
    rows = load(name)
    n = 0
    for r in rows:
        v = str(r.get("id", ""))
        if v.startswith(prefix) and v[len(prefix):].isdigit():
            n = max(n, int(v[len(prefix):]))
    return "%s%03d" % (prefix, n + 1)


def sites():
    """감시구역 — 경보 규칙이 보는 곳. 없으면 빈 목록(경보 규칙이 조용히 빠진다)."""
    return load("sites")
