# -*- coding: utf-8 -*-
"""통계·예측 — 비행 이력에서 추세를 뽑는다.

날씨·수온·유입량이 없으므로 **추세 연장**까지만 한다. 그래서 이름도 「예측」이 아니라
「예상」이고, 값은 범위로 낸다. 비행이 30일(rules.PREV_MAX_DAYS) 안에 3회 미만이면
예상을 내지 않는다 — 1년 전 비행과 이은 직선은 뜻이 없다.

    변화율   직전 비행 대비 하루당 증감 (ha/일)
    예상     최근 3회 최소제곱 직선 · 마지막 2회 기울기 → 둘 사이를 범위로
    도달     심각 SEVERE_HA · 감시구역 SITE_NEAR_M 까지 며칠
    지속     같은 자리 구역이 몇 비행 연속인지 (좌표가 반경 안에 겹치면 같은 구역)
    작년     전년 같은 시기(±20일) 비행과 견줌
"""
from __future__ import annotations

import datetime
import math

from v8.service.alert import rules
from v9.api import payload


def _d(s):
    return datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def _days(a, b):
    return (_d(b) - _d(a)).days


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


def _fit(ts, ys):
    """최소제곱 직선 → (하루당 기울기, 절편)."""
    n = len(ts)
    mt, my = sum(ts) / n, sum(ys) / n
    sxx = sum((t - mt) ** 2 for t in ts)
    if sxx == 0:
        return 0.0, my
    b = sum((t - mt) * (y - my) for t, y in zip(ts, ys)) / sxx
    return b, my - b * mt


def _near(h, g):
    dy = (h["lat"] - g["lat"]) * 111000.0
    dx = (h["lon"] - g["lon"]) * 111000.0 * math.cos(math.radians(h["lat"]))
    return math.hypot(dx, dy) <= max(300.0, float(h.get("radius_m") or 0) + float(g.get("radius_m") or 0))


def compute():
    rows = _rows()
    out = {"n": len(rows), "latest": rows[-1]["date"] if rows else None, "max_days": rules.PREV_MAX_DAYS,
           "rate": None, "forecast": None, "reach": None, "persist": [], "yoy": None}
    if not rows:
        return out
    cur = rows[-1]
    out["cur"] = {"date": cur["date"], "act": cur["act"], "severe": cur["severe"]}
    out["series"] = [{"date": r["date"], "act": r["act"], "severe": r["severe"], "grade_max": r["grade_max"],
                      "alert": r["alert"], "alert_n": r["alert_n"]} for r in rows[-8:]]

    # 최근 연속 비행 — 뒤에서부터 간격이 max_days 이하인 것만
    chain = [cur]
    for r in reversed(rows[:-1]):
        if _days(r["date"], chain[0]["date"]) <= rules.PREV_MAX_DAYS:
            chain.insert(0, r)
        else:
            break

    # ── 변화율 ──────────────────────────────────────────────────
    if len(chain) >= 2:
        prev = chain[-2]
        dd = _days(prev["date"], cur["date"]) or 1
        out["rate"] = {"days": dd, "from": prev["date"],
                       "act": round((cur["act"] - prev["act"]) / dd, 2),
                       "severe": round((cur["severe"] - prev["severe"]) / dd, 2)}
    else:
        out["rate_why"] = "%d일 안 직전 비행 없음" % rules.PREV_MAX_DAYS if len(rows) >= 2 else "비행 1회"

    # ── 예상 — 30일 안 2회면 단순 연장(폭 넓게), 3회부터 추세 ─────────
    if len(chain) >= 2:
        pts = chain[-3:]
        ts = [_days(pts[0]["date"], r["date"]) for r in pts]
        gaps = [ts[i + 1] - ts[i] for i in range(len(ts) - 1)]
        horizon = max(3, min(14, int(round(sorted(gaps)[len(gaps) // 2]))))
        fc = {"days": horizon, "basis": [r["date"] for r in pts],
              "confidence": "mid" if len(pts) >= 3 else "low"}
        for k in ("act", "severe"):
            ys = [r[k] for r in pts]
            if len(pts) >= 3:
                b, a = _fit(ts, ys)
                lin = a + b * (ts[-1] + horizon)
                last = ys[-1] + (ys[-1] - ys[-2]) / max(gaps[-1], 1) * horizon
                lo, hi = sorted([max(0.0, lin), max(0.0, last)])
            else:
                b = (ys[-1] - ys[-2]) / max(gaps[-1], 1)
                d = b * horizon
                lo, hi = sorted([max(0.0, ys[-1] + d * 0.5), max(0.0, ys[-1] + d * 1.5)])
            fc[k] = {"lo": round(lo, 1), "hi": round(hi, 1), "slope": round(b, 2)}
        mid = (fc["act"]["lo"] + fc["act"]["hi"]) / 2 - cur["act"]
        fc["dir"] = "up" if mid > max(0.5, cur["act"] * 0.05) else "down" if mid < -max(0.5, cur["act"] * 0.05) else "flat"
        out["forecast"] = fc
    else:
        out["forecast_why"] = "%d일 안 비행 %d회 · 2회부터" % (rules.PREV_MAX_DAYS, len(chain))

    # ── 도달 ────────────────────────────────────────────────────
    slope = (out["forecast"]["severe"]["slope"] if out["forecast"]
             else out["rate"]["severe"] if out["rate"] else None)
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
                row["rate"] = round(rate, 1)
                row["state"] = "days"
                row["days"] = int(math.ceil((m - rules.SITE_NEAR_M) / rate))
            else:
                row["state"] = "none"
            reach["sites"].append(row)
    out["reach"] = reach

    # ── 덩어리 지속 — 최신 비행의 덩어리를 뒤로 따라간다 ────────────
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
                               "lat": h["lat"], "lon": h["lon"]})

    # ── 작년 이맘때 — 전년 이전 비행 중 같은 시기(±20일)에서 가장 가까운 것 ──
    cd = _d(cur["date"])
    best = None
    for r in rows[:-1]:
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

    out["frequent"] = _frequent(rows, cur)
    out["advice"] = _advice(cur, out)
    out["verdict"] = _verdict(cur, out, chain)
    out["flights"] = [{"date": r["date"], "water": r["water"], "judged": r["judged"], "grade_ha": r["grade_ha"],
                       "act": r["act"], "severe": r["severe"], "alert": r["alert"], "alert_n": r["alert_n"],
                       "d_act": (r["delta"] or {}).get("act_ha"), "days": (r["delta"] or {}).get("days"),
                       "count_median": r["count_median"], "cov_frac": r["cov_frac"],
                       "spots": len(r["hotspots"]), "spot_max": max([float(h.get("ha") or 0) for h in r["hotspots"]] or [0])}
                      for r in rows]
    return out


def _verdict(cur, t, chain):
    """다음 비행이 더 심해질까 — 신호를 더해 넷 중 하나로. 근거는 숫자와 함께 돌려준다."""
    score, why = 0, []
    r, fc, ps = t.get("rate"), t.get("forecast"), t.get("persist") or []
    if r:
        if r["act"] > 0:
            strong = r["act"] * r["days"] >= max(1.0, cur["act"] * 0.25)
            score += 2 if strong else 1
            why.append("%d일간 짙음이상 +%.1f ha/일" % (r["days"], r["act"]))
        elif r["act"] < 0:
            score -= 2 if -r["act"] * r["days"] >= max(1.0, cur["act"] * 0.25) else 1
            why.append("%d일간 짙음이상 %.1f ha/일" % (r["days"], r["act"]))
        if r["severe"] > 0:
            score += 1
            why.append("심각 +%.1f ha/일" % r["severe"])
    grow = [x for x in ps if x["runs"] >= 2 and (x.get("delta") or 0) > 0]
    if grow:
        x = max(grow, key=lambda x: x["delta"])
        score += 1
        why.append("%s번 구역 %d비행째 커지는 중 (+%.1f ha)" % (x["id"].lstrip("H"), x["runs"], x["delta"]))
    month = int(cur["date"][4:6])
    if month in (7, 8, 9):
        why.append("%d월 — 해마다 녹조가 가장 짙은 철" % month)
    if fc:
        horizon = "내일" if fc["days"] <= 1 else "다음 비행(+%d일)" % fc["days"]
    else:
        horizon = "다음 비행"
    if not r:
        return {"level": "unknown", "text": "판단 보류 — %d일 안 직전 비행이 없다" % rules.PREV_MAX_DAYS,
                "horizon": horizon, "confidence": "none", "why": why}
    if score >= 3:
        level, text = "worse2", "더 심해질 가능성이 높다"
    elif score >= 1:
        level, text = "worse1", "조금 더 심해질 듯하다"
    elif score <= -2:
        level, text = "better", "나아질 듯하다"
    else:
        level, text = "same", "비슷할 듯하다"
    conf = "mid" if len(chain) >= 3 and r["days"] <= 7 else "low"
    return {"level": level, "text": text, "horizon": horizon, "confidence": conf,
            "conf_text": ("비행 %d회 · 간격 %d일" % (len(chain), r["days"])), "why": why}


def _frequent(rows, cur, link_m=300.0):
    """자주 생기는 자리 — 모든 비행의 구역을 자리(300 m)로 묶어 몇 비행에 나왔나 센다.
    감시구역이 없는 자리는 감시구역 후보다 — 사람을 미리 둘 곳은 통계가 가리킨다."""
    clusters = []
    spots = [(r["date"], h) for r in rows for h in r["hotspots"]]
    spots.sort(key=lambda x: -float(x[1].get("ha") or 0))
    for d, h in spots:
        c = next((c for c in clusters if _dist(h, c) <= link_m), None)
        if c is None:
            c = {"lat": h["lat"], "lon": h["lon"], "dates": {}, "ha": []}
            clusters.append(c)
        if d not in c["dates"] or float(h.get("ha") or 0) > c["dates"][d]:
            c["dates"][d] = float(h.get("ha") or 0)
    total = len(rows)
    out = []
    for c in clusters:
        n = len(c["dates"])
        if total >= 2 and n < 2:
            continue
        has = [v for v in c["dates"].values()]
        site = next((s for s in cur["sites"] if _dist(c, s) <= float(s.get("radius_m") or 300)), None)
        out.append({"lat": round(c["lat"], 6), "lon": round(c["lon"], 6), "flights": n, "total": total,
                    "share": round(n / total, 2) if total else 0,
                    "mean_ha": round(sum(has) / len(has), 2), "max_ha": round(max(has), 2),
                    "last": max(c["dates"]), "covered": site.get("name") if site else None})
    out.sort(key=lambda x: (-x["flights"], -x["mean_ha"]))
    return out[:6]


def _dist(a, b):
    dy = (a["lat"] - b["lat"]) * 111000.0
    dx = (a["lon"] - b["lon"]) * 111000.0 * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, dy)


def _advice(cur, t):
    """권고 — 날씨누리 생활지수 자리. 판단은 경보 규칙과 추세가 이미 했고, 여기서는 말로 옮긴다."""
    adv = []
    ev = payload.alerts_of(cur["date"])
    rank = {l: i for i, l in enumerate(rules.LEVELS)}
    top = max(ev, key=lambda e: rank.get(e["level"], -1)) if ev else None
    if top and top["level"] == "3단계":
        adv.append({"kind": "go", "title": "지금 출동", "text": top["title"], "level": "3단계"})
    elif top and top["level"] == "2단계":
        adv.append({"kind": "plan", "title": "오늘 안에 계획", "text": top["title"], "level": "2단계"})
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

    sites = (t.get("reach") or {}).get("sites") or []
    if not cur["sites"]:
        adv.append({"kind": "site", "title": "감시구역", "text": "미등록 · 등록하면 접근을 미리 알린다"})
    elif any(x["state"] == "already" for x in sites):
        x = next(x for x in sites if x["state"] == "already")
        adv.append({"kind": "site", "title": "감시구역", "text": "%d m 안 · 취수 확인" % x["m"], "level": "3단계"})
    elif any(x["state"] == "days" for x in sites):
        x = min((x for x in sites if x["state"] == "days"), key=lambda x: x["days"])
        adv.append({"kind": "site", "title": "감시구역", "text": "%d일 뒤 %d m 안 접근 예상" % (x["days"], x["thr"])})
    else:
        adv.append({"kind": "site", "title": "감시구역", "text": "접근 없음"})

    ps = [x for x in t.get("persist") or [] if x["runs"] >= 2]
    if ps:
        x = max(ps, key=lambda x: (x["runs"], x["ha"]))
        d = x["delta"]
        adv.append({"kind": "spot", "title": "같은 자리",
                    "text": "%s번 · %d비행째 · %s" % (x["id"].lstrip("H"), x["runs"],
                                                   ("커지는 중 +%.1f ha" % d) if d and d > 0 else ("줄어드는 중 %.1f ha" % d) if d and d < 0 else "그대로")})
    fq = [x for x in t.get("frequent") or [] if not x["covered"] and x["flights"] >= 2]
    if fq:
        x = fq[0]
        adv.append({"kind": "zone", "title": "감시구역 추천",
                    "text": "%d곳 · 첫째는 %d비행 중 %d회 (평균 %.1f ha)" % (len(fq), x["total"], x["flights"], x["mean_ha"]),
                    "lat": x["lat"], "lon": x["lon"]})
    y = t.get("yoy")
    if y:
        adv.append({"kind": "yoy", "title": "작년 이맘때",
                    "text": ("%+.1f ha " % y["d_act"]) + ("많음" if y["d_act"] > 0 else "적음") + " · " + y["date"][:4] + "." + y["date"][4:6] + "." + y["date"][6:]})
    return adv
