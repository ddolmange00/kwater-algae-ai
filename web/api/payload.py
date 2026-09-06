# -*- coding: utf-8 -*-
"""색인 → 화면이 먹는 모양. **읽기만 한다.**

## 자료원은 하나

    greenalgae/data/<판정>/index/*.json   색인 — 없으면 화면은 **비어 있다고** 보인다

표본(지어낸 값)은 두지 않는다 (2026-08-27). 빈 화면이 지어낸 화면보다 낫다 —
없는 것을 있는 것처럼 그리면 어느 쪽이 실제인지 화면에서 가릴 수 없다.

## 화면이 새로 필요로 하는 것 — `series`

기상청 「일별 예보」·「시간별 예보」 자리에 우리는 **비행 이력**과 **면적 추이**를 넣는다
(예보가 없으므로 시간축을 뒤집었다 — `web/docs/UI.md`). 둘 다 *모든 촬영일의 요약*이
한 번에 필요한데 greenalgae 색인은 하루치 파일 하나라, 여기서 모아 준다.
"""
from __future__ import annotations

import json
import os
import time

STARTED = time.time()      # 서버가 언제 떴나 — 화면이 「다시 떴다」를 알아채는 데 쓴다 (지역 전환)

from greenalgae.service import grade, methods
from greenalgae.service.alert import rules
from greenalgae.service.index import clusters
from web.paths import (alert_json, index_json, indexed_dates,
                      REGION, REGION_CENTER, REGION_LABEL, REGION_ZOOM)


# ── 자료원 고르기 ────────────────────────────────────────────────────
def real_dates():
    return indexed_dates()


def pending_dates():
    """원본·정사영상은 있는데 **아직 색인이 없는** 촬영일 — 최신 먼저.

    화면이 색인된 날짜만 보여 주던 것을 고치려고 낸다 (2026-09-06). 받은 그대로
    열면 촬영일 목록이 비어 있어서, 무엇을 해야 하는지가 「산출 › 촬영일로 가라」는
    글 한 줄에만 있었다. 여기 날짜가 있으면 현황에서 바로 돌릴 수 있다.
    """
    from greenalgae import paths as gp
    have = set(real_dates())
    seen = set()
    for base in (gp.RAW_ROOT, gp.SFM_DIR, gp.OUT_DIR):
        try:
            seen |= set(gp.dates_in(base))
        except OSError:
            pass
    return sorted(seen - have, reverse=True)


def source_of():
    """자료 종류와 날짜. 더미는 외부 생성기가 만든 색인의 명시적 표지만 읽는다."""
    d = real_dates()
    if not d:
        return ("none", [])
    rows = [_read(index_json(x)) for x in d]
    if rows and all(r and r.get("source") == "dummy" and r.get("dummy") is True for r in rows):
        return ("dummy", d)
    return ("real", d)


def _read(path):
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def index_of(date):
    """그 촬영일의 색인. 없으면 None."""
    if date not in source_of()[1]:
        return None
    return _read(index_json(date))


def alerts_of(date):
    """경보 사건 — 색인할 때 greenalgae 규칙이 써 둔 것(alerts/<날짜>.json)을 그대로."""
    return (_read(alert_json(date)) or {}).get("events", [])


# ── 화면용 페이로드 ─────────────────────────────────────────────────
def status(date):
    """한 촬영일 전체 — 히어로·지도·품질·목록이 전부 이 하나를 먹는다."""
    idx = index_of(date)
    if not idx:
        return None
    ev = alerts_of(date)
    rank = {l: i for i, l in enumerate(rules.LEVELS)}
    top = max(ev, key=lambda e: rank.get(e["level"], -1)) if ev else None
    # 붙어 있는 구역을 묶은 목록 — 출동 지시·지도가 이것을 쓴다.
    # 원본 hotspots 는 그대로 둔다 (배가 갈 좌표는 쪼갠 쪽이 맞다).
    out = dict(idx, alerts=ev, alert_top=top, region=idx.get("region", REGION_LABEL))
    k = rules.cluster_k()
    out["cluster_k"] = k
    for m, b in (out.get("methods") or {}).items():
        b["clusters"] = clusters.merge(b.get("hotspots") or [], k)
    return out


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
            "flight": idx.get("flight", {}),
            "water_ha": b["water_ha"],
            "grade_ha": gh,
            "act_ha": b["act_ha"],
            "severe_ha": b["severe_ha"],
            "grade_max": max((i for i, v in enumerate(gh) if v >= 0.5), default=0),
            "grade": b.get("grade"),                     # 그 날 등급 — 색인이 정한 값 (p90) · 화면은 이것 하나
            "suspects": len(idx.get("suspects") or []),
            "scum": idx.get("scum"),          # 수면 집적 — 없으면 None (안 잰 날)
            "value": b["value"],
            "shore_share": b["shore_share"],
            "count_median": idx["quality"]["count_median"],
            "cov_frac": idx["quality"]["cov_frac"],
            "alert": (top or {}).get("level"),
            "alert_n": len(ev),
            # 단계별로 몇 건인가 — 이력표가 상단 배지와 같은 모양으로 그린다.
            # 최고 단계 하나만 주면 「2단계 6건」이 그 6건 전부 2단계인지
            # 2단계 하나에 나머지가 확인인지 구별되지 않는다.
            "alert_lv": {l: sum(1 for e in ev if e["level"] == l)
                         for l in rules.LEVELS if any(e["level"] == l for e in ev)},
            "delta": idx.get("delta"),
        })
    return {"source": src, "series": rows}


def config():
    """눈금·등급·레벨 — 화면은 자기 색을 갖지 않는다 (`greenalgae/service/grade.py` 가 진실)."""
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
        # 아직 안 구운 촬영일 — 화면이 목록에 함께 얹고 거기서 바로 돌린다
        "pending": pending_dates(),
        "region": {"id": REGION, "name": REGION_LABEL, "center": REGION_CENTER, "zoom": REGION_ZOOM},
        "started": STARTED,
    }
