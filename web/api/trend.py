# -*- coding: utf-8 -*-
"""통계·예측 — 비행 이력에서 추세를 뽑는다.

## 예측 모형 (2026-08-27)

녹조는 곱으로 자란다 — 하루 10 % 씩. 그래서 면적이 아니라 **로그 면적**에 직선을 맞춘다
(지수 성장 모형 · y = ln(면적 + 0.5)). 30일(rules.PREV_MAX_DAYS) 안에 이어진 비행만 쓰고,
최근 6회까지 본다.

    비행 2회   기울기 하나뿐 — 단순 연장. 폭은 변화량의 ½~1½ 배. 신뢰 「낮음」
    비행 3회+  최소제곱 직선 · 잔차 표준오차 · **80 % 예측구간**(t 분포) · R² · 기울기 유의성(t 검정)
               구간은 멀수록 넓어진다 (1 + 1/n + (t−t̄)²/Sxx). 폭이 가운데의 3배를 넘으면 「범위 너무 넓음」

날씨·수온·유입량으로 값을 바꾸지 않는다. 이름은 「예측」 화면이지만 값은 언제나 범위다.
기상청 예보(web/api/weather.py)는 2026-08-27 부터 화면에 **곁들인다** — 판정 옆 「날씨 → 증식·집적 쪽」
한 줄과 「촬영 적기」 타일. 범위 숫자는 그대로다: 날씨-면적 상관을 비행 이력으로 확인하기 전엔 방향만 적는다.

    변화율   직전 비행 대비 하루당 증감 (ha/일)
    도달     심각 SEVERE_HA · 감시구역 SITE_NEAR_M 까지 며칠
    지속     같은 자리 구역이 몇 비행 연속인지 (좌표가 반경 안에 겹치면 같은 구역)
    자리     모든 비행의 구역을 300 m 자리로 묶어 몇 비행에 나왔나 — 감시구역 후보
    작년     전년 같은 시기(±20일) 비행과 견줌
"""
from __future__ import annotations

import datetime
import math

from greenalgae.service.alert import rules
from web.api import payload

WINDOW = 6            # 예측에 쓰는 최근 비행 수
LEVEL = 80            # 예측구간 (%) — 지금은 과거 평균오차 폭을 쓴다(_forecast)
FORECAST_MAX_DAYS = 7  # 예측 지평 — 비행 간격이 불규칙해 그 너머는 창작이다
# t 분포 90 % 분위 (양측 80 %) — 자유도 1..10, 그 위는 1.34 로 본다
_T90 = {1: 3.078, 2: 1.886, 3: 1.638, 4: 1.533, 5: 1.476, 6: 1.440, 7: 1.415, 8: 1.397, 9: 1.383, 10: 1.372}
DIRS = ("북", "북동", "동", "남동", "남", "남서", "서", "북서")


def _t90(df):
    return _T90.get(max(1, df), 1.34)


def _d(s):
    return datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def _days(a, b):
    return (_d(b) - _d(a)).days


def _add(s, n):
    return (_d(s) + datetime.timedelta(days=n)).strftime("%Y%m%d")


_ROWS_CACHE = {"stamp": None, "rows": None}


def _rows():
    """비행마다 한 줄 — 화면 카드가 쓰는 등급·경보는 payload.series 와 같은 값이다.

    **한 요청 안에서 두 번 불린다** — `compute()` 가 한 번, 그 안의 `curve()` 가 또 한 번.
    색인 24 일을 두 번 읽으면 `/api/trend` 가 2.2 초가 된다(실측 2026-09-05 ·
    `/api/series` 는 0.55 초). 색인 파일이 바뀌면 자동으로 버린다 — 산출을 새로 돌린 뒤
    옛 값을 보여 주는 일이 없어야 한다.
    """
    stamp = payload.index_stamp() if hasattr(payload, "index_stamp") else _index_stamp()
    if _ROWS_CACHE["stamp"] == stamp and _ROWS_CACHE["rows"] is not None:
        return _ROWS_CACHE["rows"]
    rows = _rows_build()
    _ROWS_CACHE.update(stamp=stamp, rows=rows)
    return rows


def _index_stamp():
    """색인 폴더의 상태 지문 — 파일 수와 가장 최근 수정시각."""
    import glob
    import os
    from web.paths import INDEX_DIR
    fs = glob.glob(os.path.join(INDEX_DIR, "*.json"))
    return (len(fs), max((os.path.getmtime(f) for f in fs), default=0))


def _rows_build():
    meta = {r["date"]: r for r in payload.series()["series"]}
    rows = []
    for d in sorted(payload.source_of()[1]):
        idx = payload.index_of(d)
        if not idx:
            continue
        p = idx["methods"][idx["primary"]]
        m = meta.get(d) or {}
        q = idx.get("quality") or {}
        rows.append({"date": d,
                     "act": float(p.get("act_ha") or 0), "severe": float(p.get("severe_ha") or 0),
                     "judged": float(p.get("judged_ha") or idx.get("water_ha") or 0),
                     "water": float(p.get("water_ha") or idx.get("water_ha") or 0),
                     "grade_ha": list(p.get("grade_ha") or []),
                     "grade_max": m.get("grade_max", 0), "alert": m.get("alert"), "alert_n": m.get("alert_n", 0),
                     "delta": idx.get("delta"), "count_median": q.get("count_median"), "cov_frac": q.get("cov_frac"),
                     "hotspots": p.get("hotspots") or [], "sites": p.get("sites") or []})
    return rows


# ── 회귀 ─────────────────────────────────────────────────────────────
def _ols(ts, ys):
    """최소제곱 직선 → dict(b, a, se, r2, sxx, tbar, n, t_b). se 는 잔차 표준오차."""
    n = len(ts)
    tbar, ybar = sum(ts) / n, sum(ys) / n
    sxx = sum((t - tbar) ** 2 for t in ts)
    if sxx == 0:
        return {"b": 0.0, "a": ybar, "se": 0.0, "r2": 0.0, "sxx": 0.0, "tbar": tbar, "n": n, "t_b": 0.0}
    b = sum((t - tbar) * (y - ybar) for t, y in zip(ts, ys)) / sxx
    a = ybar - b * tbar
    sse = sum((y - (a + b * t)) ** 2 for t, y in zip(ts, ys))
    sst = sum((y - ybar) ** 2 for y in ys)
    se = math.sqrt(sse / (n - 2)) if n > 2 else 0.0
    r2 = 1 - sse / sst if sst > 0 else 1.0
    t_b = (b / (se / math.sqrt(sxx))) if se > 0 else float("inf") if b else 0.0
    return {"b": b, "a": a, "se": se, "r2": max(0.0, r2), "sxx": sxx, "tbar": tbar, "n": n, "t_b": t_b}


def _predict(fit, t):
    """예측값과 80 % 예측구간 (로그 눈금)."""
    y = fit["a"] + fit["b"] * t
    if fit["n"] <= 2 or fit["se"] == 0:
        return y, y, y
    half = _t90(fit["n"] - 2) * fit["se"] * math.sqrt(1 + 1 / fit["n"] + (t - fit["tbar"]) ** 2 / fit["sxx"])
    return y - half, y, y + half


def _forecast(chain, cur, fn=None, cmeta=None):
    """예측 카드가 쓰는 모양 — **지도와 같은 모형**으로 만든다.

    예전에는 이 함수가 자기 회귀(로그-선형)를 따로 돌렸다. 그래서 한 화면에서 위 카드는
    "70.7~113.0 ha", 아래 지도는 "49.6 ha" 를 말하는 일이 생겼다 — 같은 날 같은 자료로
    두 숫자가 갈리면 상황실은 둘 다 안 믿는다. 이제 `curve()` 가 **과거로 시험해 고른**
    모형 하나를 둘 다 쓴다.

    폭(lo~hi)은 회귀의 예측구간이 아니라 **그 모형이 과거에 실제로 틀린 폭**(평균절대오차)
    이다. 근거가 관측이라 설명하기 쉽고, 표본이 적을 때 예측구간이 터무니없이 벌어지는
    문제도 없다.
    """
    pts = chain[-WINDOW:]
    if len(pts) < 2 or fn is None:
        return None
    mae = cmeta.get("mae_ha") if cmeta else None
    steps = [d for d in (2, 4, 7) if d <= FORECAST_MAX_DAYS]
    fc = {"model": (cmeta or {}).get("model"), "n": len(pts), "level": LEVEL,
          "step": steps[0], "mae_ha": mae, "tested": (cmeta or {}).get("tested"),
          "scores": (cmeta or {}).get("scores"),
          # 기상을 실제로 썼나 — 화면이 「무엇으로 예측했나」를 밝힐 수 있게 같이 넘긴다.
          # (`curve()` 의 meta 에만 두면 화면까지 안 온다 — 실측 2026-09-05)
          "weather": (cmeta or {}).get("weather"),
          "basis": [r["date"] for r in pts], "horizons": [], "stats": {}}
    for k in ("act", "severe"):
        fc["stats"][k] = {"growth_pct_day": (cmeta or {}).get("growth_pct_day") if k == "act" else None,
                          "r2": (cmeta or {}).get("r2") if k == "act" else None,
                          "significant": bool(mae is not None and mae < max(cur[k] * 0.3, 1.0))}
    for h in steps:
        a, sv = fn(h)
        row = {"days": h, "date": _add(cur["date"], h), "usable": True}
        for k, mid in (("act", a), ("severe", sv)):
            w = mae if mae is not None else max(mid * 0.3, 0.5)
            row[k] = {"lo": round(max(0.0, mid - w), 1), "mid": round(mid, 1), "hi": round(mid + w, 1)}
        fc["horizons"].append(row)
    first = fc["horizons"][0]
    dmid = first["act"]["mid"] - cur["act"]
    fc["dir"] = "up" if dmid > max(0.5, cur["act"] * 0.05) else "down" if dmid < -max(0.5, cur["act"] * 0.05) else "flat"
    n, t = len(pts), (cmeta or {}).get("tested") or 0
    rel = (mae / cur["act"]) if (mae is not None and cur["act"] > 0) else None
    fc["confidence"] = ("high" if (t >= 5 and rel is not None and rel <= 0.1)
                        else "mid" if (t >= 3 and rel is not None and rel <= 0.3) else "low")
    fc["conf_text"] = ("지난 비행 %d회 시험 · 평균 오차 %.1f ha" % (t, mae)) if (t and mae is not None)         else "비행 %d회 · 시험할 과거 없음" % n
    return fc


def _dist(a, b):
    dy = (a["lat"] - b["lat"]) * 111000.0
    dx = (a["lon"] - b["lon"]) * 111000.0 * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, dy)


def _near(h, g):
    return _dist(h, g) <= max(300.0, float(h.get("radius_m") or 0) + float(g.get("radius_m") or 0))


def _where(p):
    """기준점(지역 center)에서 8방위·거리 — 「남동쪽 · 기준점에서 1.2 km」."""
    c = payload.REGION_CENTER or [p["lat"], p["lon"]]
    o = {"lat": c[0], "lon": c[1]}
    dy = (p["lat"] - o["lat"]) * 111000.0
    dx = (p["lon"] - o["lon"]) * 111000.0 * math.cos(math.radians(o["lat"]))
    dist = math.hypot(dx, dy)
    if dist < 150:
        return {"dir": "가운데", "km": round(dist / 1000, 1), "text": "기준점 부근"}
    ang = (math.degrees(math.atan2(dx, dy)) + 360) % 360
    d = DIRS[int((ang + 22.5) // 45) % 8]
    km = dist / 1000
    return {"dir": d, "km": round(km, 1), "text": "%s쪽 · 기준점에서 %.1f km" % (d, km)}


def _frequent(rows, cur, link_m=300.0):
    clusters = []
    spots = [(r["date"], h) for r in rows for h in r["hotspots"]]
    spots.sort(key=lambda x: -float(x[1].get("ha") or 0))
    for d, h in spots:
        c = next((c for c in clusters if _dist(h, c) <= link_m), None)
        if c is None:
            c = {"lat": h["lat"], "lon": h["lon"], "dates": {}}
            clusters.append(c)
        if d not in c["dates"] or float(h.get("ha") or 0) > c["dates"][d]:
            c["dates"][d] = float(h.get("ha") or 0)
    total = len(rows)
    out = []
    for c in clusters:
        n = len(c["dates"])
        if total >= 2 and n < 2:
            continue
        has = list(c["dates"].values())
        site = next((s for s in cur["sites"] if _dist(c, s) <= float(s.get("radius_m") or 300)), None)
        out.append({"lat": round(c["lat"], 6), "lon": round(c["lon"], 6), "flights": n, "total": total,
                    "share": round(n / total, 2) if total else 0,
                    "mean_ha": round(sum(has) / len(has), 2), "max_ha": round(max(has), 2),
                    "last": max(c["dates"]), "covered": site.get("name") if site else None,
                    "where": _where(c)})
    out.sort(key=lambda x: (-x["flights"], -x["mean_ha"]))
    return out[:6]


# ── 전체 ─────────────────────────────────────────────────────────────
def compute(date=None):
    """그 촬영일 기준의 추이·예측. `date` 를 안 주면 마지막 촬영일.

    2026-09-05 — 예전에는 인자가 없어 **언제나 `rows[-1]`(최신)** 만 봤다. 화면에서
    날짜를 옮겨도 예측·도달·지속이 한 글자도 안 바뀌었고, 그 사실이 화면에 적혀
    있지도 않아 「예측이 고장났다」로 보였다.

    고른 날짜 **뒤의 촬영일은 쓰지 않는다**(`hist`). 8월을 보면서 9월 자료로 예측하면
    「미래를 보고 예측」이 되어 숫자가 뜻을 잃는다.
    """
    rows = _rows()
    out = {"n": len(rows), "latest": rows[-1]["date"] if rows else None, "max_days": rules.PREV_MAX_DAYS,
           "rate": None, "forecast": None, "reach": None, "persist": [], "frequent": [], "yoy": None,
           "advice": [], "verdict": None, "flights": []}
    if not rows:
        return out
    i = len(rows) - 1
    if date:
        for k, r in enumerate(rows):
            if r["date"] == str(date):
                i = k
                break
    cur = rows[i]
    hist = rows[:i + 1]          # 그 촬영일까지 — 예측·지속·작년대비가 보는 범위
    out["asof"] = cur["date"]    # 무엇을 기준으로 낸 값인가 (화면이 밝힐 수 있게)
    out["cur"] = {"date": cur["date"], "act": cur["act"], "severe": cur["severe"]}
    out["series"] = [{"date": r["date"], "act": r["act"], "severe": r["severe"], "grade_max": r["grade_max"],
                      "alert": r["alert"], "alert_n": r["alert_n"]} for r in hist[-8:]]
    out["flights"] = [{"date": r["date"], "water": r["water"], "judged": r["judged"], "grade_ha": r["grade_ha"],
                       "act": r["act"], "severe": r["severe"], "alert": r["alert"], "alert_n": r["alert_n"],
                       "grade_max": r["grade_max"],
                       "d_act": (r["delta"] or {}).get("act_ha"), "days": (r["delta"] or {}).get("days"),
                       "count_median": r["count_median"], "cov_frac": r["cov_frac"],
                       "spots": len(r["hotspots"]), "spot_max": max([float(h.get("ha") or 0) for h in r["hotspots"]] or [0])}
                      for r in rows]

    chain = [cur]
    for r in reversed(hist[:-1]):
        if _days(r["date"], chain[0]["date"]) <= rules.PREV_MAX_DAYS:
            chain.insert(0, r)
        else:
            break

    if len(chain) >= 2:
        prev = chain[-2]
        dd = _days(prev["date"], cur["date"]) or 1
        out["rate"] = {"days": dd, "from": prev["date"],
                       "act": round((cur["act"] - prev["act"]) / dd, 2),
                       "severe": round((cur["severe"] - prev["severe"]) / dd, 2)}
    else:
        out["rate_why"] = "%d일 안 직전 비행 없음" % rules.PREV_MAX_DAYS if len(hist) >= 2 else "비행 1회"

    _crow, _fn, _cmeta = curve(cur["date"])
    out["forecast"] = _forecast(chain, cur, _fn, _cmeta)
    if not out["forecast"]:
        out["forecast_why"] = "%d일 안 비행 %d회 · 2회부터" % (rules.PREV_MAX_DAYS, len(chain))

    # 도달
    fc = out["forecast"]
    slope = None
    if fc and fc["horizons"][0]["usable"]:
        slope = (fc["horizons"][0]["severe"]["mid"] - cur["severe"]) / fc["step"]
    elif out["rate"]:
        slope = out["rate"]["severe"]
    reach = {"severe": None, "sites": []}
    thr = rules.SEVERE_HA
    if cur["severe"] >= thr:
        reach["severe"] = {"state": "already", "thr": thr}
    elif slope is not None and slope > 0:
        reach["severe"] = {"state": "days", "days": int(math.ceil((thr - cur["severe"]) / slope)), "thr": thr}
    elif slope is not None:
        reach["severe"] = {"state": "none", "thr": thr}
    if len(chain) >= 2:
        prev = chain[-2]
        dd = _days(prev["date"], cur["date"]) or 1
        pm = {s["id"]: s for s in prev["sites"]}
        for s in cur["sites"]:
            m, q = s.get("severe_m"), pm.get(s["id"])
            if m is None:
                continue
            row = {"id": s["id"], "name": s.get("name"), "m": m, "thr": rules.SITE_NEAR_M}
            if m <= rules.SITE_NEAR_M:
                row["state"] = "already"
            elif q and q.get("severe_m") is not None and (q["severe_m"] - m) > 0:
                rate = (q["severe_m"] - m) / dd
                row.update(rate=round(rate, 1), state="days", days=int(math.ceil((m - rules.SITE_NEAR_M) / rate)))
            else:
                row["state"] = "none"
            reach["sites"].append(row)
    out["reach"] = reach

    # 같은 자리 지속
    for h in sorted(cur["hotspots"], key=lambda x: -(x.get("score") or x.get("ha") or 0))[:5]:
        runs, prev_ha, hh = 1, None, h
        for r in reversed(chain[:-1]):
            g = next((g for g in r["hotspots"] if _near(hh, g)), None)
            if not g:
                break
            runs += 1
            if prev_ha is None:
                prev_ha = float(g["ha"])
            hh = g
        out["persist"].append({"id": h["id"], "ha": h["ha"], "grade": h.get("grade"), "runs": runs,
                               "delta": None if prev_ha is None else round(float(h["ha"]) - prev_ha, 2),
                               "lat": h["lat"], "lon": h["lon"], "where": _where(h)})

    # 작년 이맘때
    cd = _d(cur["date"])
    best = None
    for r in hist[:-1]:
        rd = _d(r["date"])
        if rd.year >= cd.year:
            continue
        try:
            same = rd.replace(year=cd.year)
        except ValueError:
            continue
        off = abs((same - cd).days)
        if off <= 20 and (best is None or off < best[0]):
            best = (off, r)
    if best:
        r = best[1]
        out["yoy"] = {"date": r["date"], "act": r["act"], "severe": r["severe"],
                      "d_act": round(cur["act"] - r["act"], 1), "d_severe": round(cur["severe"] - r["severe"], 1)}

    out["frequent"] = _frequent(hist, cur)
    out["verdict"] = _verdict(cur, out, chain)
    out["advice"] = _advice(cur, out)
    return out


# ── 판정 ─────────────────────────────────────────────────────────────
def _verdict(cur, t, chain):
    """다음 비행이 더 심해질까. 모형이 있으면 모형(성장률·유의성)이 먼저, 없으면 변화율만."""
    fc, r, ps = t.get("forecast"), t.get("rate"), t.get("persist") or []
    why, score = [], 0
    if not r:
        return {"level": "unknown", "text": "판단 보류", "sub": "%d일 안 직전 비행이 없다" % rules.PREV_MAX_DAYS,
                "horizon": "다음 비행", "confidence": "none", "why": why}
    horizon = "다음 비행(+%d일)" % fc["step"] if fc else "다음 비행"
    # 점수의 주축은 **과거로 시험해 고른 모형**이 말하는 변화다. 예전에는 직전 두 비행의
    # 증가율로 점수를 매겼는데, 바로 그 방법이 백테스트에서 가장 많이 틀렸다(회남 실측:
    # 직전 증가율 연장 4.51 ha · 유지 2.70 ha). 가장 안 맞는 근거로 판정을 내리면
    # 카드의 문장과 아래 숫자·지도가 서로 다른 말을 하게 된다.
    if fc and fc.get("horizons"):
        # **문장이 말하는 지평으로 점수를 낸다** (2026-09-05). 머리글은 「다음 비행(+2일)」
        # 이라 적으면서 점수는 마지막 지평(+7일)으로 냈다. 그래서 같은 화면에서
        # `forecast.dir`(첫 지평 기준)은 「그대로」인데 판정은 「더 심해진다」가 됐다 —
        # 실측 20230907: +2일 40.1 ha(현재 39.6, +0.5) 인데 +7일 48.4 로 「worse2」.
        # 두 지평이 섞이면 카드의 문장과 바로 아래 숫자가 서로 다른 말을 한다.
        last = fc["horizons"][0]
        dmid = last["act"]["mid"] - cur["act"]
        why.append("과거로 시험해 고른 모형: %s%s" %
                   ({"flat": "변화 없음(유지)", "rate": "직전 증가율 연장",
                     "rate50": "직전 증가율의 절반", "rate25": "직전 증가율의 1/4",
                     "mean_rate": "시즌 평균 증가율", "linear": "직선 회귀",
                     "exp": "지수 성장"}.get(fc.get("model"), fc.get("model") or "—"),
                    (" · 평균 오차 %.1f ha" % fc["mae_ha"]) if fc.get("mae_ha") is not None else ""))
        why.append("그 모형의 +%d일 짙음이상 %+.1f ha" % (last["days"], dmid))
        if dmid > max(1.0, cur["act"] * 0.10):
            score += 2
        elif dmid > 0.5:
            score += 1
        elif dmid < -max(1.0, cur["act"] * 0.10):
            score -= 2
        elif dmid < -0.5:
            score -= 1
    # 관측된 변화율은 **근거로만** 적는다 (점수는 위 모형이 정한다)
    why.append("직전 %d일간 관측 %+.1f ha/일%s" %
               (r["days"], r["act"], " · 심각 %+.1f" % r["severe"] if r["severe"] else ""))
    # 구역의 변화 — **커진 것만 보지 않는다** (2026-09-05). 예전에는 `delta > 0` 인 구역이
    # 하나라도 있으면 +1 이었다. 실측 20230907: H3 가 **0.04 ha** 커진 것이 판정을 올렸는데,
    # 같은 날 H2 는 −42.2 ha · H5 는 −44.1 ha 로 줄고 있었다. 커진 쪽만 세면 판정이 늘
    # 「심해진다」로 기운다. 그리고 잡음 크기의 변화(0.04 ha)는 신호가 아니다.
    #   · 셀 값어치가 있는 변화 = 0.5 ha 이상이거나 그 구역의 10 % 이상
    #   · 커진 것과 줄어든 것을 **합쳐서** 본다
    def _big(x):
        d = x.get("delta")
        return d is not None and abs(d) >= max(0.5, 0.10 * (x.get("ha") or 0))
    moved = [x for x in ps if x["runs"] >= 2 and _big(x)]
    grow = [x for x in moved if x["delta"] > 0]
    drop = [x for x in moved if x["delta"] < 0]
    if grow or drop:
        net = sum(x["delta"] for x in moved)
        if net > 0:
            score += 1
            x = max(grow, key=lambda x: x["delta"])
            why.append("%s번 구역 %d비행째 커지는 중 · +%.1f ha (구역 합계 %+.1f ha)"
                       % (x["id"].lstrip("H"), x["runs"], x["delta"], net))
        elif net < 0:
            score -= 1
            x = min(drop, key=lambda x: x["delta"])
            why.append("%s번 구역이 줄어드는 중 · %.1f ha (구역 합계 %+.1f ha)"
                       % (x["id"].lstrip("H"), x["delta"], net))
    # 성수기는 **계절 사전지식**이지 이번 주에 대한 증거가 아니다 — 근거로 적되 점수는
    # 주지 않는다. 매년 7~9월에 자동으로 +1 이 붙으면 판정이 늘 「심해진다」로 기운다.
    month = int(cur["date"][4:6])
    if month in (7, 8, 9):
        why.append("%d월 — 해마다 녹조가 가장 짙은 철 (계절 참고 · 점수 없음)" % month)
    # 과거로 검증한 모형이 「면적은 그대로」라고, 그것도 **작은 오차로** 말하면 그 말이
    # 약한 신호(성수기·한 구역이 커지는 중)보다 무겁다. 그런 날 "더 심해진다"고 적으면
    # 아래 숫자·지도(둘 다 그대로)와 화면에서 어긋난다 — 상황실은 둘 다 안 믿게 된다.
    flat_model = bool(fc and fc.get("dir") == "flat" and fc.get("confidence") == "high")
    if flat_model and score < 3:
        score = min(score, 0)
    if score >= 3:
        level, text = "worse2", "더 심해질 가능성이 높다"
    elif score >= 1:
        level, text = "worse1", "조금 더 심해질 듯하다"
    elif score <= -2:
        level, text = "better", "나아질 듯하다"
    else:
        level, text = "same", "비슷할 듯하다"
    sub = None
    if flat_model:
        sub = "면적은 비슷할 것으로 봅니다 — 지난 비행으로 검증한 결과입니다"
    conf = fc["confidence"] if fc else "low"
    return {"level": level, "text": text, "sub": sub, "horizon": horizon, "confidence": conf,
            "conf_text": fc["conf_text"] if fc else "", "why": why}


def _advice(cur, t):
    adv = []
    ev = payload.alerts_of(cur["date"])
    rank = {l: i for i, l in enumerate(rules.LEVELS)}
    top = max(ev, key=lambda e: rank.get(e["level"], -1)) if ev else None
    ps = t.get("persist") or []
    big = max(ps, key=lambda x: x["ha"]) if ps else None
    # 좌표·방향은 **그 경보의 대상**을 따른다. big(최대 지속 덩어리)으로 채우면
    # "지금 출동" 문구는 취수탑 경보인데 「지도에서 보기」는 반대편 덩어리로 간다.
    tgt = (top or {}).get("target")
    where = "" if tgt else ((" — " + big["where"]["text"]) if big else "")
    hot = tgt or big
    if top and top["level"] == "3단계":
        adv.append({"kind": "go", "title": "지금 출동", "text": top["title"] + where, "level": "3단계", "hot": hot})
    elif top and top["level"] == "2단계":
        adv.append({"kind": "plan", "title": "오늘 안에 계획", "text": top["title"] + where, "level": "2단계", "hot": hot})
    elif top and top["level"] == "1단계":
        adv.append({"kind": "watch", "title": "지켜봄", "text": top["title"], "level": "1단계"})
    else:
        adv.append({"kind": "ok", "title": "대응 없음", "text": "경보 기준 아래"})

    r = t.get("rate")
    if r and r["act"] > 0:
        days = int(math.ceil(0.5 * cur["act"] / r["act"])) if cur["act"] > 0 else 3
        days = max(2, min(7, days))
        adv.append({"kind": "flight", "title": "다음 비행", "text": "%d일 안 권고 · 이 속도면 그 사이 +50 %%" % days})
    elif r:
        adv.append({"kind": "flight", "title": "다음 비행", "text": "7일 뒤 · 줄어드는 중"})
    else:
        adv.append({"kind": "flight", "title": "다음 비행", "text": "7일 뒤 · 기본 주기"})

    fq = [x for x in t.get("frequent") or [] if not x["covered"] and x["flights"] >= 2]
    if fq:
        adv.append({"kind": "zone", "title": "감시구역 추천",
                    "text": "%d곳 — " % len(fq) + " · ".join(x["where"]["text"].replace("기준점에서 ", "") for x in fq[:2]),
                    "sub": "등록하면 반경 안 심각·접근을 3단계로 미리 알린다"})
    sites = (t.get("reach") or {}).get("sites") or []
    if cur["sites"]:
        if any(x["state"] == "already" for x in sites):
            x = next(x for x in sites if x["state"] == "already")
            # severe_m ≤ SITE_NEAR_M 는 rules 의 **2단계**(site_near) 조건이다 — 여기서
            # 3단계로 적으면 같은 사실이 경보 화면(2단계 주황)과 권고 타일(3단계 빨강)에서
            # 다르게 보인다. 단계 라벨은 규칙과 같은 자를 쓴다.
            adv.append({"kind": "site", "title": "감시구역",
                        "text": "구역 경계까지 %d m · 접근 감시" % x["m"], "level": "2단계"})
        elif any(x["state"] == "days" for x in sites):
            x = min((x for x in sites if x["state"] == "days"), key=lambda x: x["days"])
            adv.append({"kind": "site", "title": "감시구역", "text": "%d일 뒤 %d m 안 접근 예상" % (x["days"], x["thr"])})
    allq = t.get("frequent") or []
    if allq:
        x = max(allq, key=lambda x: x["share"] * x["mean_ha"])      # 자주 × 넓게 — 사람을 미리 둘 곳
        adv.append({"kind": "crew", "title": "인원", "text": "%s에 먼저 — %d비행 중 %d회 · 평균 %.1f ha"
                    % (x["where"]["text"].replace(" · 기준점에서", ""), x["total"], x["flights"], x["mean_ha"]),
                    "lat": x["lat"], "lon": x["lon"]})
    return adv


# ── 확산 예측 곡선 — 임의 경과일의 면적 (예측 지도가 쓴다) ─────────────
# ── 기상을 쓰는 예측 후보 (2026-09-05) ───────────────────────────────
#
# 「기상까지 넣어 학습한 예측모델」을 얹되, **얹는 방식이 중요하다.** 지금 이 수역의
# 학습 표본은 비행 24 회 · 시험 가능한 사례 20 건이다. 기상 변수만 다섯(기온·강수·
# 풍속·일조·운량)이라 그대로 회귀에 넣으면 자유도가 표본을 잡아먹어 **지금보다 더
# 못 맞힌다**(과적합).
#
# 그래서 기상 모형을 「후보 중 하나」로 넣고, 기존 후보들과 **같은 백테스트로 겨루게**
# 한다. 이기면 쓰이고 지면 안 쓰인다 — 과적합 방지가 절차에 들어 있다. 촬영일이
# 늘수록 시험 사례가 늘어(13 → 20 건, 9/7 → 10/12) 선택이 저절로 날카로워진다.
#
# 후보는 **자유모수 1 개짜리**만 둔다. 원점을 지나는 기울기 하나씩이라 표본 20 건에서
# 견딜 수 있는 크기다. 변수는 녹조 생리에서 근거가 뚜렷한 셋으로 좁혔다:
#
#     기온   따뜻할수록 는다 (수온 대리값 — 기상청은 담수 수온을 안 준다)
#     바람   잔잔할수록 표면에 뜬다 (강풍은 흩는다)
#     일조   빛이 많을수록 는다
#
# 기상 자료가 없으면(서비스키 미설정) 이 후보들은 **아예 만들어지지 않는다** —
# 없는 값을 0 으로 채워 넣으면 「바람 0 m/s」가 잔잔한 날로 둔갑한다.
WX_FEATURES = (
    ("temp", "t_avg", "기온", 1.0),      # 높을수록 ↑
    ("calm", "ws_avg", "바람", -1.0),    # 낮을수록 ↑ (부호 반대)
    ("sun", "sun_hr", "일조", 1.0),      # 많을수록 ↑
)


_WX_CACHE = {"key": None, "at": 0.0, "rows": {}}
_WX_TTL = 600.0          # 10분 — 지난 비행일의 기상은 안 바뀐다 (오늘치만 늦게 채워진다)


def _weather_rows(dates):
    """{날짜: 일자료}. 서비스키가 없거나 실패하면 **빈 dict** — 부르는 쪽이 없는 대로 돈다.

    화면이 날짜를 옮길 때마다 `/api/trend` 가 불리는데, 그때마다 기상을 다시 물으면
    응답이 3 초로 늘어난다(실측 2026-09-05 · 키가 없어 실패하는 경우에도 그랬다).
    지난 비행일의 일자료는 변하지 않으므로 짧게 재운다.
    """
    import time
    key = tuple(sorted(dates))
    now = time.time()
    if _WX_CACHE["key"] == key and (now - _WX_CACHE["at"]) < _WX_TTL:
        return _WX_CACHE["rows"]
    try:
        from web.api import weather
        r = weather.flights(list(dates))
        rows = {} if r.get("error") else {d: v for d, v in (r.get("flights") or {}).items() if v}
    except Exception:
        rows = {}
    _WX_CACHE.update(key=key, at=now, rows=rows)
    return rows


def _add_weather_cands(out, ps, tt, wx):
    """관측 사이의 **하루 변화량**을 기상 한 변수로 설명해 본다 (모수 1 개).

        Δact/일 ≈ b × (x − x̄)        b = 최소제곱 기울기 (원점 통과)

    x̄ 를 빼는 것은 절편을 없애기 위해서다 — 모수를 하나로 유지한다. 구간이 둘 미만이면
    기울기를 정할 수 없어 만들지 않는다.
    """
    if not wx or len(ps) < 3:
        return
    segs = []
    for a, b in zip(ps, ps[1:]):
        wa, wb = wx.get(a["date"]), wx.get(b["date"])
        gap = _days(a["date"], b["date"])
        if not wa or not wb or gap <= 0:
            return                       # 한 구간이라도 비면 이 날짜 묶음은 기상 후보 없음
        segs.append((wa, wb, gap, (b["act"] - a["act"]) / gap, (b["severe"] - a["severe"]) / gap))
    if len(segs) < 2:
        return
    last, wlast = ps[-1], wx.get(ps[-1]["date"])
    if not wlast:
        return
    for name, key, label, sign in WX_FEATURES:
        xs = [(wa.get(key), wb.get(key)) for wa, wb, _, _, _ in segs]
        if any(a is None or b is None for a, b in xs):
            continue
        v = [(a + b) / 2.0 for a, b in xs]          # 구간의 평균 기상
        xbar = sum(v) / len(v)
        cx = [x - xbar for x in v]
        den = sum(x * x for x in cx)
        if den <= 1e-9:
            continue
        ba = sum(x * s[3] for x, s in zip(cx, segs)) / den
        bs = sum(x * s[4] for x, s in zip(cx, segs)) / den
        xl = wlast.get(key)
        if xl is None:
            continue
        da, ds = ba * (xl - xbar), bs * (xl - xbar)
        out["wx_" + name] = (lambda n, L=last, da=da, ds=ds:
                             (max(0.0, L["act"] + da * n), max(0.0, L["severe"] + ds * n)))


def curve(date=None):
    """`(cur, fn, meta)` — `fn(days)` 이 그 날로부터 +days 뒤 (act_ha, severe_ha) 를 준다.

    화면의 예측 카드는 걸음(step)이 정해진 세 지점만 쓰지만, 예측 **지도**는 슬라이더를
    끌 때마다 임의의 경과일을 물어본다. 같은 회귀를 두 번 짜면 카드와 지도가 갈리므로
    (`_forecast` 와 같은 fit) 여기서 한 번만 만들고 둘 다 이걸 부른다.

    비행이 3회 이상이면 로그-선형 회귀의 기울기를, 2회면 직전 구간의 단순 증가율을 쓴다.
    비행이 1회뿐이면 fn 은 늘 현재값을 준다 — **모르면 안 늘린다**(지어내지 않는다).
    """
    rows = _rows()
    if not rows:
        return None, None, {"why": "비행 없음"}
    wx = _weather_rows([r["date"] for r in rows])
    cur = rows[-1] if not date else next((r for r in rows if r["date"] == date), rows[-1])
    chain = [cur]
    for r in reversed(rows[:rows.index(cur)]):
        if _days(r["date"], chain[0]["date"]) <= rules.PREV_MAX_DAYS:
            chain.insert(0, r)
        else:
            break
    pts = chain[-WINDOW:]
    # 수면보다 넓어질 수는 없다 — 회귀는 그것을 모른다. 상한을 씌우지 않으면 112 ha 수역에
    # "대응 대상 271 ha" 가 나온다(실측 20230904 단순 연장). 심각도 대응 대상을 못 넘는다.
    cap = float(cur.get("water") or cur.get("judged") or 0) or None

    def _cap(a, sv):
        if cap:
            a = min(a, cap)
        return a, min(sv, a)

    if len(pts) < 2:
        return cur, (lambda n: _cap(cur["act"], cur["severe"])), {"model": "none", "why": "직전 비행 없음 — 늘리지 않는다", "cap_ha": cap}

    # ── 모형을 **과거로 시험해서 고른다** ─────────────────────────────
    # 예전에는 "비행 3회 이상이면 무조건 지수 성장"이었다. 그런데 어느 모형이 맞는지는
    # 수역과 시기가 정한다 — 초기에는 지수처럼, 포화기에는 평평하게 는다. 그래서 후보
    # 셋을 두고 **가진 비행으로 실제 예측을 시켜 본 뒤**(한 걸음씩 뒤로 물러나며 다음
    # 비행을 맞혀 본다) 오차가 가장 작은 것을 쓴다. 화면에는 그 오차를 같이 띄운다 —
    # 예측을 "얼마나 믿을지"는 근거 없이 말할 수 없다.
    def _cands(ps):
        """관측 목록 → {이름: fn(days)->(act,severe)}. days 는 마지막 관측 이후 경과일."""
        out = {}
        tt = [_days(ps[0]["date"], r["date"]) for r in ps]
        last = ps[-1]
        _add_weather_cands(out, ps, tt, wx)

        out["flat"] = lambda n, L=last: (L["act"], L["severe"])          # 안 변한다

        if len(ps) >= 2:
            gap = max(tt[-1] - tt[-2], 1)
            rate = {k: (ps[-1][k] - ps[-2][k]) / gap for k in ("act", "severe")}
            # 증가율을 **그대로** 잇는 것과 **깎아서** 잇는 것을 같이 겨루게 한다.
            # 관측이 드물면 직전 구간의 기울기에는 잡음이 크게 섞인다 — 그것을 그대로
            # 밀면 과녁을 크게 지나친다(백테스트: 그대로 4.51 ha · 유지 2.70 ha).
            # 그래서 "유지" 쪽으로 당긴 중간값들을 후보에 넣고, 어느 쪽이 실제로 덜
            # 틀렸는지 과거가 고르게 한다 (수축추정 · shrinkage).
            for w, nm in ((1.0, "rate"), (0.5, "rate50"), (0.25, "rate25")):
                out[nm] = (lambda n, r=rate, L=last, w=w:
                           tuple(max(0.0, L[k] + r[k] * w * n) for k in ("act", "severe")))
            if len(ps) >= 3:
                span = max(tt[-1] - tt[0], 1)
                mrate = {k: (ps[-1][k] - ps[0][k]) / span for k in ("act", "severe")}
                out["mean_rate"] = (lambda n, r=mrate, L=last:
                                    tuple(max(0.0, L[k] + r[k] * n) for k in ("act", "severe")))

        if len(ps) >= 3:
            lin = {k: _ols(tt, [r[k] for r in ps]) for k in ("act", "severe")}
            out["linear"] = lambda n, f=lin, t=tt[-1]: tuple(
                max(0.0, f[k]["a"] + f[k]["b"] * (t + n)) for k in ("act", "severe"))
            ex = {k: _ols(tt, [math.log(r[k] + 0.5) for r in ps]) for k in ("act", "severe")}
            out["exp"] = lambda n, f=ex, t=tt[-1]: tuple(
                max(0.0, math.exp(min(f[k]["a"] + f[k]["b"] * (t + n), 12.0)) - 0.5) for k in ("act", "severe"))
        return out

    # 시험 대상은 **이 수역의 지난 비행 전부**다. 지금 체인(30일 안 연속 비행)만 쓰면
    # 회남처럼 한 해에 두 번 뜬 시즌에서는 시험할 과거가 0 회다 — 작년 시즌이 같은 수역
    # 같은 계절의 가장 좋은 시험 자료인데 버릴 이유가 없다. 시즌을 끊어(30일 넘게 비면
    # 다른 시즌으로 본다) 각 시즌 안에서 「앞의 비행들로 다음 비행을 맞혀 보기」를 한다.
    # 시험도 **기준일까지만** 한다 (2026-09-05). 그 뒤 비행까지 넣으면 「미래를 보고
    # 고른 모형」이 되어, 과거 날짜를 열어 볼 때 그때는 알 수 없던 정보로 예측하게 된다.
    past = rows[:rows.index(cur) + 1]
    seasons, run = [], [past[0]]
    for r in past[1:]:
        if _days(run[-1]["date"], r["date"]) <= rules.PREV_MAX_DAYS:
            run.append(r)
        else:
            seasons.append(run); run = [r]
    seasons.append(run)

    err, tested = {}, 0
    for season in seasons:
        for j in range(2, len(season)):
            tr, tgt = season[max(0, j - WINDOW):j], season[j]
            ahead = _days(tr[-1]["date"], tgt["date"])
            if ahead <= 0 or ahead > rules.PREV_MAX_DAYS:
                continue
            tested += 1
            for name, f in _cands(tr).items():
                try:
                    pa, _ = f(ahead)
                except (ValueError, OverflowError):
                    continue
                err.setdefault(name, []).append(abs(pa - tgt["act"]))

    cands = _cands(pts)
    if err:
        scored = {k: sum(v) / len(v) for k, v in err.items() if k in cands}
        pick = min(scored, key=scored.get) if scored else ("exp" if "exp" in cands else "rate")
        mae = round(scored.get(pick, 0.0), 2)
    else:                                   # 시험할 과거가 없다 — 자료가 적을수록 보수적으로
        pick = "rate" if "rate" in cands else "flat"
        mae, scored = None, {}

    base_fn = cands[pick]

    def fn(n, f=base_fn):
        return _cap(*f(n))

    # 기상을 실제로 썼나 — 화면이 「무엇으로 예측했나」를 밝힐 수 있게 남긴다.
    wx_used = [k for k in scored if k.startswith("wx_")]
    meta = {"model": pick, "n": len(pts), "mae_ha": mae, "tested": tested,
            "weather": {"available": bool(wx),
                        "candidates": wx_used,
                        "picked": pick.startswith("wx_"),
                        "why": None if wx else "기상 서비스키가 없어 기상 후보를 만들지 못했다"},
            "scores": {k: round(v, 2) for k, v in scored.items()},
            "growth_pct_day": None, "r2": None}
    if pick == "exp" and len(pts) >= 3:
        f = _ols([_days(pts[0]["date"], r["date"]) for r in pts],
                 [math.log(r["act"] + 0.5) for r in pts])
        meta["growth_pct_day"] = round((math.exp(f["b"]) - 1) * 100, 1)
        meta["r2"] = round(f["r2"], 2)
    elif pick == "linear" and len(pts) >= 3:
        f = _ols([_days(pts[0]["date"], r["date"]) for r in pts], [r["act"] for r in pts])
        meta["r2"] = round(f["r2"], 2)
    meta["basis"] = [r["date"] for r in pts]
    meta["cap_ha"] = cap
    return cur, fn, meta
