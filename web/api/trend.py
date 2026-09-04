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
LEVEL = 80            # 예측구간 (%)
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


def _rows():
    """비행마다 한 줄 — 화면 카드가 쓰는 등급·경보는 payload.series 와 같은 값이다."""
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


def _forecast(chain, cur):
    pts = chain[-WINDOW:]
    if len(pts) < 2:
        return None
    ts = [_days(pts[0]["date"], r["date"]) for r in pts]
    gaps = [ts[i + 1] - ts[i] for i in range(len(ts) - 1)]
    h = max(3, min(14, int(round(sorted(gaps)[len(gaps) // 2]))))
    t_last = ts[-1]
    fc = {"model": "exp" if len(pts) >= 3 else "simple", "n": len(pts), "level": LEVEL, "step": h,
          "basis": [r["date"] for r in pts], "horizons": [], "stats": {}}
    fits = {}
    for k in ("act", "severe"):
        ys = [math.log(r[k] + 0.5) for r in pts]
        fits[k] = _ols(ts, ys)
        f = fits[k]
        growth = (math.exp(f["b"]) - 1) * 100          # 하루 성장률 %
        fc["stats"][k] = {"growth_pct_day": round(growth, 1), "r2": round(f["r2"], 2),
                          "significant": bool(f["n"] >= 3 and abs(f["t_b"]) >= _t90(f["n"] - 2))}
    for m in (1, 2, 3):
        t = t_last + h * m
        row = {"days": h * m, "date": _add(cur["date"], h * m)}
        ok = True
        for k in ("act", "severe"):
            f = fits[k]
            if len(pts) >= 3:
                lo, mid, hi = _predict(f, t)
                lo, mid, hi = (max(0.0, math.exp(v) - 0.5) for v in (lo, mid, hi))
            else:
                d = (pts[-1][k] - pts[-2][k]) / max(gaps[-1], 1) * h * m
                mid = max(0.0, pts[-1][k] + d)
                lo, hi = sorted([max(0.0, pts[-1][k] + d * 0.5), max(0.0, pts[-1][k] + d * 1.5)])
            row[k] = {"lo": round(lo, 1), "mid": round(mid, 1), "hi": round(hi, 1)}
            if k == "act" and ((hi - lo) > 3 * max(mid, 1.0) or m * h > 3 * max(gaps)):
                ok = False
        if len(pts) < 3 and m > 1:
            ok = False                                   # 단순 연장은 한 걸음만 — 그 너머는 지어내는 것
        row["usable"] = ok
        fc["horizons"].append(row)
    first = fc["horizons"][0]
    dmid = first["act"]["mid"] - cur["act"]
    fc["dir"] = "up" if dmid > max(0.5, cur["act"] * 0.05) else "down" if dmid < -max(0.5, cur["act"] * 0.05) else "flat"
    n, r2 = len(pts), fc["stats"]["act"]["r2"]
    fc["confidence"] = "high" if n >= 5 and r2 >= 0.8 else "mid" if n >= 3 and r2 >= 0.6 else "low"
    fc["conf_text"] = ("비행 %d회 · R² %.2f" % (n, r2)) if n >= 3 else "비행 2회 · 단순 연장"
    return fc


# ── 자리 ─────────────────────────────────────────────────────────────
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
    있지도 않아 「예측이 고장났다」로 보였다. 조용히 틀린 값을 보여 주던 부류다.

    고른 날짜 **뒤의 촬영일은 쓰지 않는다**(`hist`). 8월 12일을 보면서 9월 자료로
    예측하면 「미래를 보고 예측」이 되어 숫자가 뜻을 잃는다.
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

    out["forecast"] = _forecast(chain, cur)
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
    if fc and fc["model"] == "exp":
        g = fc["stats"]["act"]
        sig = g["significant"]
        why.append("짙음이상 하루 %+.1f %% 성장%s" % (g["growth_pct_day"], " · 유의" if sig else ""))
        if g["growth_pct_day"] > 2:
            score += 2 if sig else 1
        elif g["growth_pct_day"] < -2:
            score -= 2 if sig else 1
        gs = fc["stats"]["severe"]
        if gs["growth_pct_day"] > 2:
            score += 1
            why.append("심각 하루 %+.1f %%" % gs["growth_pct_day"])
    else:
        if r["act"] > 0:
            strong = r["act"] * r["days"] >= max(1.0, cur["act"] * 0.25)
            score += 2 if strong else 1
        elif r["act"] < 0:
            score -= 2 if -r["act"] * r["days"] >= max(1.0, cur["act"] * 0.25) else 1
        why.append("%d일간 짙음이상 %+.1f ha/일" % (r["days"], r["act"]))
        if r["severe"] > 0:
            score += 1
            why.append("심각 %+.1f ha/일" % r["severe"])
    grow = [x for x in ps if x["runs"] >= 2 and (x.get("delta") or 0) > 0]
    if grow:
        x = max(grow, key=lambda x: x["delta"])
        score += 1
        why.append("%s번 구역 %d비행째 커지는 중 · +%.1f ha" % (x["id"].lstrip("H"), x["runs"], x["delta"]))
    month = int(cur["date"][4:6])
    if month in (7, 8, 9):
        why.append("%d월 — 해마다 녹조가 가장 짙은 철" % month)
    if score >= 3:
        level, text = "worse2", "더 심해질 가능성이 높다"
    elif score >= 1:
        level, text = "worse1", "조금 더 심해질 듯하다"
    elif score <= -2:
        level, text = "better", "나아질 듯하다"
    else:
        level, text = "same", "비슷할 듯하다"
    conf = fc["confidence"] if fc else "low"
    return {"level": level, "text": text, "horizon": horizon, "confidence": conf,
            "conf_text": fc["conf_text"] if fc else "", "why": why}


def _advice(cur, t):
    adv = []
    ev = payload.alerts_of(cur["date"])
    rank = {l: i for i, l in enumerate(rules.LEVELS)}
    top = max(ev, key=lambda e: rank.get(e["level"], -1)) if ev else None
    ps = t.get("persist") or []
    big = max(ps, key=lambda x: x["ha"]) if ps else None
    where = (" — " + big["where"]["text"]) if big else ""
    if top and top["level"] == "3단계":
        adv.append({"kind": "go", "title": "지금 출동", "text": top["title"] + where, "level": "3단계", "hot": big})
    elif top and top["level"] == "2단계":
        adv.append({"kind": "plan", "title": "오늘 안에 계획", "text": top["title"] + where, "level": "2단계", "hot": big})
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
            adv.append({"kind": "site", "title": "감시구역", "text": "%d m 안 · 취수 확인" % x["m"], "level": "3단계"})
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
