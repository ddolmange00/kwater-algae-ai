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
LEVEL = 80            # 폭을 부르는 이름 — 지금 폭은 과거 평균오차다 (_forecast)
FORECAST_MAX_DAYS = 7    # 예측 지평 — 비행 간격이 불규칙해 그 너머는 창작이다
FORECAST_STEPS = (2, 4, 7)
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


_ROWS_CACHE = {"key": None, "rows": None}


def _fingerprint():
    """색인 폴더의 파일 수·최근 수정시각 — 산출을 새로 돌리면 저절로 달라진다."""
    import os
    from web.paths import INDEX_DIR
    try:
        fs = [os.path.join(INDEX_DIR, f) for f in os.listdir(INDEX_DIR) if f.endswith(".json")]
        return (len(fs), max((os.path.getmtime(f) for f in fs), default=0))
    except OSError:
        return None


def _rows():
    """비행마다 한 줄 — 화면 카드가 쓰는 등급·경보는 payload.series 와 같은 값이다.

    한 요청에 두 번 도는 것을 막는다 — compute() 가 한 번, 그 안의 curve() 가 또 한 번
    돌아 색인을 두 번 읽었다. 지문이 같으면 앞의 결과를 그대로 쓴다.
    """
    key = _fingerprint()
    if key is not None and _ROWS_CACHE["key"] == key and _ROWS_CACHE["rows"] is not None:
        return _ROWS_CACHE["rows"]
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
    _ROWS_CACHE["key"], _ROWS_CACHE["rows"] = key, rows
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


# ── 예측 후보들 ───────────────────────────────────────────────────────
#
# 후보를 여럿 두고 **지난 비행으로 실제 맞혀 보게** 한 뒤 가장 덜 틀린 것을 쓴다.
# 예전에는 비행 3 회 이상이면 무조건 지수 성장이었는데, 백테스트로 재 보면
# 그것이 가장 나쁜 축이었다 — 직전 증가율을 그대로 미는 것도 마찬가지다.
#
# 후보는 **자유모수 1 개짜리**만 둔다. 이 수역의 표본은 비행 24 회 뿐이라,
# 모수를 늘리면 자유도가 표본을 잡아먹어 지금보다 더 못 맞힌다.


def _cand_flat(hist):
    """그대로 — 마지막 값이 이어진다."""
    y = hist[-1]
    return lambda dt: y


def _cand_linear(hist, ts):
    """직선 — 최근 값들에 최소제곱."""
    f = _ols(ts, hist)
    return lambda dt: f["a"] + f["b"] * (ts[-1] + dt)


def _cand_exp(hist, ts):
    """지수 — 로그 눈금에서 직선 (옛 기본값)."""
    ys = [math.log(v + 0.5) for v in hist]
    f = _ols(ts, ys)
    return lambda dt: math.exp(f["a"] + f["b"] * (ts[-1] + dt)) - 0.5


def _cand_lastrate(hist, ts):
    """직전 증가율을 그대로 민다 (예전 방식 — 백테스트에서 가장 나빴다)."""
    if len(hist) < 2:
        return None
    dd = max(ts[-1] - ts[-2], 1)
    r = (hist[-1] - hist[-2]) / dd
    return lambda dt: hist[-1] + r * dt


def _cand_meanrate(hist, ts):
    """전체 평균 증가율."""
    if len(hist) < 2:
        return None
    dd = max(ts[-1] - ts[0], 1)
    r = (hist[-1] - hist[0]) / dd
    return lambda dt: hist[-1] + r * dt


CANDS = (("flat", lambda h, t: _cand_flat(h)),
         ("linear", _cand_linear),
         ("exp", _cand_exp),
         ("rate", _cand_lastrate),
         ("mean_rate", _cand_meanrate))


def _backtest(vals, ts):
    """한 걸음씩 뒤로 물러나며 **다음 비행**을 맞혀 본다 → {이름: (평균절대오차, 시험 수)}.

    시험 사례가 2 건 미만이면 못 고른다 — 그때는 빈 dict 를 낸다.

    수면 면적으로 자르지 않는다 (2026-09-06). 예측을 물 넓이로 깎던 것을 뺐다 —
    지평이 이레로 짧아져 회귀가 수면 밖으로 튈 일이 없고, 자르면 「이 모형이 실제로
    얼마나 틀렸나」가 흐려진다. 폭의 근거가 관측이라는 점이 이 방식의 전부다.
    """
    out = {}
    for name, make in CANDS:
        errs = []
        for k in range(2, len(vals)):
            try:
                fn = make(vals[:k], ts[:k])
            except Exception:
                fn = None
            if fn is None:
                continue
            p = max(0.0, fn(ts[k] - ts[k - 1]))
            errs.append(abs(p - vals[k]))
        if len(errs) >= 2:
            out[name] = (sum(errs) / len(errs), len(errs))
    return out


# ── 기상 후보 ─────────────────────────────────────────────────────────
#
# 「기상까지 넣은 예측」을 얹되 **얹는 방식이 중요하다.** 이 수역의 표본은 비행
# 스물몇 회뿐이고 기상 변수는 다섯(기온·강수·풍속·일조·운량)이라, 그대로 회귀에
# 넣으면 자유도가 표본을 잡아먹어 **지금보다 더 못 맞힌다.**
#
# 그래서 기상 모형을 **후보 중 하나**로 넣고 기존 후보들과 같은 백테스트로 겨루게
# 한다. 이기면 쓰이고 지면 안 쓰인다 — 과적합 방지가 절차에 들어 있다. 촬영일이
# 늘수록 시험 사례가 늘어 선택이 저절로 날카로워진다.
#
# 후보는 **자유모수 1 개짜리**만 둔다. 변수는 녹조 생리에서 근거가 뚜렷한 셋:
#
#     기온 t_avg    높을수록 ↑   수온 대리값 — 기상청은 담수 수온을 안 준다
#     바람 ws_avg   잔잔할수록 ↑ 강풍은 표면 집적을 흩는다
#     일조 sun_hr   많을수록 ↑
#
# **자료가 없으면 후보를 아예 안 만든다** — 빠진 값을 0 으로 채우면 「바람 0 m/s」가
# 잔잔한 날로 둔갑한다. 지금은 서비스키가 없어 후보 0 개이고, 화면이 그 사실을
# 밝힐 수 있게 사유까지 같이 낸다.
WX_VARS = (("t_avg", +1.0), ("ws_avg", -1.0), ("sun_hr", +1.0))


def _weather_of(dates):
    """{날짜: {t_avg, ws_avg, sun_hr}} — 못 받으면 (None, 사유)."""
    try:
        from web.api import weather as wx
    except Exception as e:
        return None, "기상 모듈 없음 (%s)" % e
    try:
        got = wx.flights(list(dates))
    except Exception as e:
        return None, "기상 조회 실패 (%s)" % e
    if got.get("error"):
        return None, got["error"]
    out = {}
    for d, st in (got.get("flights") or {}).items():
        if not st:
            continue
        v = {k: st.get(k) for k, _ in WX_VARS}
        if all(v[k] is not None for k, _ in WX_VARS):
            out[d] = v
    return (out, None) if len(out) >= 4 else (None, "기상 자료가 있는 비행이 %d회뿐" % len(out))


def _weather_scores(vals, ts, wx):
    """기상 후보를 같은 백테스트에 태운다 → {이름: (평균절대오차, 시험 수)}.

    **고르는 데는 안 쓴다** (2026-09-06). 이 후보는 「다음 비행의 기상」을 알아야
    예측할 수 있는데, 앞날의 기상은 관측이 아니라 또 하나의 예보다. 과거를 맞히는
    시합에는 태우되 앞을 내다보는 데는 안 쓰고, 점수만 화면에 밝힌다 — 「기상을
    넣으면 얼마나 나아지나」를 눈으로 보되 숫자를 그것으로 바꾸지는 않는다.
    """
    out = {}
    for var, sign in WX_VARS:
        xs = [(w or {}).get(var) for w in wx["by_i"]]
        if any(x is None for x in xs) or len(xs) != len(vals):
            continue
        name = "wx_" + var
        errs = []
        for k in range(3, len(vals)):
            # 자유모수 1 개 — 「그 변수 한 단위가 면적을 얼마나 움직였나」
            dv = [vals[i] - vals[i - 1] for i in range(1, k)]
            dx = [xs[i] - xs[i - 1] for i in range(1, k)]
            den = sum(x * x for x in dx)
            if den <= 1e-9:
                continue
            beta = sum(a * b for a, b in zip(dv, dx)) / den
            if beta * sign < 0:
                beta = 0.0                      # 생리와 반대 방향이면 안 쓴다
            p = max(0.0, vals[k - 1] + beta * (xs[k] - xs[k - 1]))
            errs.append(abs(p - vals[k]))
        if len(errs) >= 2:
            out[name] = (sum(errs) / len(errs), len(errs))
    return out


def _forecast(chain, cur, weather=None):
    """다음 이레의 짙음이상·심각 — 후보 중 **과거를 가장 덜 틀린 것** 하나로.

    ## 지평은 이레까지 (2026-09-06)

    예전에는 관측 간격의 중앙값 h 를 재서 h·2h·3h 를 냈다. 비행이 두 주에 한 번인
    구간에서는 **6주 뒤**까지 숫자가 나왔다 — 그 너머는 자료가 아니라 창작이다.
    이제 이틀·나흘·이레 셋으로 고정한다.

    ## 폭은 신뢰구간이 아니라 「실제로 틀렸던 폭」이다

    회귀의 예측구간을 쓰던 시절 표본 5 개에서 상단이 604 ha 까지 벌어졌다 (이 수역
    수면이 123 ha 다). 지금 폭은 그 모형이 백테스트에서 낸 **평균절대오차**다 —
    「이 모형은 지금까지 평균 N ha 틀렸다」가 그대로 폭이 된다. 지평이 멀다고 폭을
    부풀리지도 않는다: 부풀리는 배수에는 근거가 없었다.

    ## 모형은 하나다

    짙음이상과 심각에 각각 다른 모형을 고르면, 같은 화면에서 두 줄이 서로 다른
    이야기를 한다 (심각이 늘어나는데 짙음이상은 준다는 식). 짙음이상으로 고른 모형
    하나를 둘 다에 쓴다.
    """
    pts = chain[-WINDOW:]
    if len(pts) < 2:
        return None
    ts = [_days(pts[0]["date"], r["date"]) for r in pts]
    vals = {k: [float(r[k]) for r in pts] for k in ("act", "severe")}

    sc = _backtest(vals["act"], ts)
    # 기상 후보는 겨루기만 하고 고르는 데는 안 쓴다 (_weather_scores 머리말)
    wsc = _weather_scores(vals["act"], ts, weather) if weather else {}
    if sc:
        name = min(sc, key=lambda n: sc[n][0])
        mae, tested = sc[name]
    else:
        name, mae, tested = ("linear" if len(pts) >= 3 else "flat"), None, 0

    mk = dict(CANDS)[name]
    fns = {k: (mk(vals[k], ts) or _cand_flat(vals[k])) for k in ("act", "severe")}

    both = dict(sc)
    both.update(wsc)
    fc = {"model": name, "n": len(pts), "level": LEVEL, "step": FORECAST_STEPS[0],
          "tested": tested, "mae_ha": None if mae is None else round(mae, 2),
          "scores": {n: round(v[0], 2) for n, v in sorted(both.items(), key=lambda x: x[1][0])},
          "basis": [r["date"] for r in pts], "horizons": [], "stats": {}}

    for k in ("act", "severe"):
        f = _ols(ts, [math.log(v + 0.5) for v in vals[k]])
        fc["stats"][k] = {"growth_pct_day": round((math.exp(f["b"]) - 1) * 100, 1),
                          "r2": round(f["r2"], 2),
                          # 「믿을 만한가」는 회귀의 t 검정이 아니라 **실제로 틀린 폭**으로 본다
                          "significant": bool(mae is not None and mae < max(cur[k] * 0.3, 1.0))}

    # 수면 면적은 남긴다 — 회귀는 「물보다 넓어질 수 없다」를 모른다. 실측: 닷새마다
    # 곱절로 늘던 자료에서 이레 뒤가 206.9 ha 로 나왔다 (이 수역 수면은 123 ha 다).
    # 상한을 재는 것은 예측이 아니라 사실이라, 이것만은 자른다.
    cap = float(cur.get("water") or 0) or None
    for h in FORECAST_STEPS:
        if h > FORECAST_MAX_DAYS:
            continue
        row = {"days": h, "date": _add(cur["date"], h), "usable": True}
        for k in ("act", "severe"):
            mid = max(0.0, fns[k](h))
            w = mae if mae is not None else max(mid * 0.3, 0.5)
            lo, hi = max(0.0, mid - w), mid + w
            if cap is not None:                 # 아래끝도 같이 자른다 — 안 자르면 lo > hi 가 된다
                lo, mid, hi = min(lo, cap), min(mid, cap), min(hi, cap)
            row[k] = {"lo": round(lo, 1), "mid": round(mid, 1), "hi": round(hi, 1)}
        fc["horizons"].append(row)

    first = fc["horizons"][0]
    dmid = first["act"]["mid"] - cur["act"]
    fc["dir"] = ("up" if dmid > max(0.5, cur["act"] * 0.05)
                 else "down" if dmid < -max(0.5, cur["act"] * 0.05) else "flat")
    rel = (mae / cur["act"]) if (mae is not None and cur["act"] > 0) else None
    fc["confidence"] = ("high" if (tested >= 5 and rel is not None and rel <= 0.1)
                        else "mid" if (tested >= 3 and rel is not None and rel <= 0.3)
                        else "low")
    fc["conf_text"] = (("지난 비행 %d회 시험 · %s · 평균 오차 %.1f ha" % (tested, name, mae))
                       if (tested and mae is not None)
                       else "비행 %d회 · 시험할 과거 없음" % len(pts))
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
    """`date` 를 주면 **그 날까지만** 보고 낸다. 안 주면 최신.

    뒤 날짜는 쓰지 않는다 — 8 월을 보면서 9 월 자료로 예측하면 「미래를 보고 예측」이
    되어 숫자가 뜻을 잃는다. 무엇을 기준으로 낸 값인지 `asof` 로 같이 낸다.
    """
    rows = _rows()
    if date:
        keep = [r for r in rows if r["date"] <= date]
        if keep:
            rows = keep
    out = {"n": len(rows), "latest": rows[-1]["date"] if rows else None,
           "asof": rows[-1]["date"] if rows else None, "max_days": rules.PREV_MAX_DAYS,
           "rate": None, "forecast": None, "reach": None, "persist": [], "frequent": [], "yoy": None,
           "advice": [], "verdict": None, "flights": []}
    if not rows:
        return out
    cur = rows[-1]
    out["cur"] = {"date": cur["date"], "act": cur["act"], "severe": cur["severe"]}
    out["series"] = [{"date": r["date"], "act": r["act"], "severe": r["severe"], "grade_max": r["grade_max"],
                      "alert": r["alert"], "alert_n": r["alert_n"]} for r in rows[-8:]]
    out["flights"] = [{"date": r["date"], "water": r["water"], "judged": r["judged"], "grade_ha": r["grade_ha"],
                       "act": r["act"], "severe": r["severe"], "alert": r["alert"], "alert_n": r["alert_n"],
                       "grade_max": r["grade_max"],
                       "d_act": (r["delta"] or {}).get("act_ha"), "days": (r["delta"] or {}).get("days"),
                       "count_median": r["count_median"], "cov_frac": r["cov_frac"],
                       "spots": len(r["hotspots"]), "spot_max": max([float(h.get("ha") or 0) for h in r["hotspots"]] or [0])}
                      for r in rows]

    chain = [cur]
    for r in reversed(rows[:-1]):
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
        out["rate_why"] = "%d일 안 직전 비행 없음" % rules.PREV_MAX_DAYS if len(rows) >= 2 else "비행 1회"

    # 기상 후보 — 자료가 있을 때만 만들어지고 백테스트로 겨룬다 (_weather_scores 머리말).
    # 없으면 사유를 화면에 그대로 낸다: 「넣었더니 좋아졌다」를 말하지 않기 위해서다.
    pts_d = [r["date"] for r in chain[-WINDOW:]]
    wx_by, wx_why = _weather_of(pts_d)
    # 자료 없는 비행은 None 으로 — _weather_scores 가 그 변수를 건너뛴다 (KeyError 로 죽지 않게)
    wx = {"by_i": [wx_by.get(d) for d in pts_d]} if wx_by else None

    out["forecast"] = _forecast(chain, cur, wx)
    if out["forecast"]:
        out["forecast"]["weather"] = {"used": bool(wx), "why": wx_why,
                                      "vars": [v for v, _ in WX_VARS] if wx else []}
    else:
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
