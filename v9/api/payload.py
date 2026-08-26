# -*- coding: utf-8 -*-
"""색인 → 화면이 먹는 모양. **읽기만 한다.**

## 두 자료원, 하나의 규칙

    v8/data/<판정>/index/*.json   진짜 색인 — 있으면 **언제나 이쪽**
    v9/demo/data/*.json            표본     — 진짜가 하나도 없을 때만

섞지 않는다. 진짜가 하나라도 있으면 표본은 통째로 빠진다 — 진짜 촬영일 옆에 지어낸
촬영일이 나란히 서면 어느 쪽이 실제인지 화면에서 가릴 수 없기 때문이다.

## 화면이 새로 필요로 하는 것 — `series`

기상청 「일별 예보」·「시간별 예보」 자리에 우리는 **비행 이력**과 **면적 추이**를 넣는다
(예보가 없으므로 시간축을 뒤집었다 — `v9/docs/UI.md`). 둘 다 *모든 촬영일의 요약*이
한 번에 필요한데 v8 색인은 하루치 파일 하나라, 여기서 모아 준다.
"""
from __future__ import annotations

import json
import os
import time

STARTED = time.time()      # 서버가 언제 떴나 — 화면이 「다시 떴다」를 알아채는 데 쓴다 (지역 전환)

from v8.service import grade, methods
from v8.service.alert import rules
from v9.paths import (alert_json, demo_dates, demo_index_json, index_json,
                      indexed_dates, REGION, REGION_CENTER, REGION_LABEL, REGION_ZOOM)


# ── 자료원 고르기 ────────────────────────────────────────────────────
def real_dates():
    return indexed_dates()


def source_of():
    """`("real", [날짜…])` 또는 `("demo", [날짜…])`. 빈 목록이면 `("none", [])`."""
    d = real_dates()
    if d:
        return "real", d
    d = demo_dates()
    return ("demo", d) if d else ("none", [])


def _read(path):
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def index_of(date):
    """그 촬영일의 색인. 진짜가 없으면 표본."""
    src, dates = source_of()
    if date not in dates:
        return None
    return _read(index_json(date) if src == "real" else demo_index_json(date))


def alerts_of(date):
    """경보 사건. 표본은 색인에서 **그 자리에서 판정한다** — 규칙은 v8 것 하나뿐이다."""
    src, _ = source_of()
    if src == "real":
        return (_read(alert_json(date)) or {}).get("events", [])
    idx = index_of(date)
    if not idx:
        return []
    try:
        return rules.evaluate(idx)
    except Exception:                       # 표본이 규칙이 기대하는 필드를 다 못 채웠을 때
        return _demo_alerts(idx)


def _demo_alerts(idx):
    """v8 규칙이 표본에서 걸려 넘어지면 같은 임계값으로 최소한만 낸다."""
    b = idx["methods"][idx["primary"]]
    ev = []
    if b["severe_ha"] >= 1.0:
        ev.append({"level": "경보", "rule": "severe_area",
                   "title": "심각 %.1f ha" % b["severe_ha"],
                   "detail": "심각 등급 1 ha 초과 · 대응 대상 %.1f ha"
                             % b["act_ha"]})
    d = idx.get("delta") or {}
    if (d.get("act_pct") or 0) >= 30:
        ev.append({"level": "주의", "rule": "growth",
                   "title": "%d일 만에 %+.0f%%" % (d.get("days", 0), d["act_pct"]),
                   "detail": "대응 대상 면적 %+.1f ha (%s 대비)"
                             % (d.get("act_ha", 0), d.get("from", "이전 비행"))})
    if b["shore_share"] >= 0.28:
        ev.append({"level": "확인", "rule": "shore_bias",
                   "title": "물가 편중 %.0f%%" % (b["shore_share"] * 100),
                   "detail": "대응 대상의 %.0f%% 가 물가 10 m 이내 · 실제 연안 녹조 여부 "
                             "육안 확인 필요"
                             % (b["shore_share"] * 100)})
    return ev


# ── 화면용 페이로드 ─────────────────────────────────────────────────
def status(date):
    """한 촬영일 전체 — 히어로·지도·품질·목록이 전부 이 하나를 먹는다."""
    idx = index_of(date)
    if not idx:
        return None
    ev = alerts_of(date)
    rank = {l: i for i, l in enumerate(rules.LEVELS)}
    top = max(ev, key=lambda e: rank.get(e["level"], -1)) if ev else None
    return dict(idx, alerts=ev, alert_top=top,
                region=idx.get("region", REGION_LABEL))


def series():
    """모든 촬영일의 한 줄 요약 — 비행 이력 표와 추이 차트가 먹는다 (오래된 날부터)."""
    src, dates = source_of()
    rows = []
    for d in sorted(dates):                          # 왼쪽이 과거, 오른쪽 끝이 최신
        idx = index_of(d)
        if not idx:
            continue
        b = idx["methods"][idx["primary"]]
        ev = alerts_of(d)
        rank = {l: i for i, l in enumerate(rules.LEVELS)}
        top = max(ev, key=lambda e: rank.get(e["level"], -1)) if ev else None
        gh = b["grade_ha"]
        rows.append({
            "date": d,
            "demo": bool(idx.get("demo")),
            "flight": idx.get("flight", {}),
            "water_ha": b["water_ha"],
            "grade_ha": gh,
            "act_ha": b["act_ha"],
            "severe_ha": b["severe_ha"],
            "grade_max": max((i for i, v in enumerate(gh) if v >= 0.5), default=0),
            "value": b["value"],
            "shore_share": b["shore_share"],
            "count_median": idx["quality"]["count_median"],
            "cov_frac": idx["quality"]["cov_frac"],
            "alert": (top or {}).get("level"),
            "alert_n": len(ev),
            "delta": idx.get("delta"),
        })
    return {"source": src, "series": rows}


def config():
    """눈금·등급·레벨 — 화면은 자기 색을 갖지 않는다 (`v8/service/grade.py` 가 진실)."""
    src, dates = source_of()
    return {
        "primary": methods.PRIMARY,
        "methods": [dict(m, scale=(grade.spec(m["id"]) if m["id"] in grade.SCALES
                                   else None))
                    for m in methods.METHODS],
        "grade_names": list(grade.NAMES),
        "ramp": [[x, "#%02x%02x%02x" % c] for x, c in grade.RAMP],
        "shore_m": grade.SHORE_M,
        "act": grade.ACT, "severe": grade.SEVERE,
        "levels": list(rules.LEVELS),
        "source": src,
        "dates": dates,
        "region": {"id": REGION, "name": REGION_LABEL, "center": REGION_CENTER, "zoom": REGION_ZOOM},
        "started": STARTED,
    }
