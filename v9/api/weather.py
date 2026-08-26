# -*- coding: utf-8 -*-
"""기상청 — 실황 · 단기예보 · 비행일 기상 (공공데이터포털 서비스키 하나).

## 왜 붙이나 (2026-08-27)

녹조는 날씨가 키운다 — 고온·일조가 이어지면 늘고, 바람이 없으면 표면에 뜨고
풍하측 연안에 몰리며, 큰 비는 당장은 흐트러뜨리고 며칠 뒤 영양염으로 되돌아온다.
드론도 날씨를 탄다 — 바람 · 비 · 구름은 비행 가능 여부와 반사율 품질을 정하고,
**비 직후(탁수) · 강풍 직후(스컴 가라앉음)** 는 판정을 왜곡한다.

여기서 하는 것은 셋이다. 셋 다 **화면에 곁들이는 정보** 이고 v8 경보·판정은 건드리지 않는다.

    now / hours / days   실황 · 72시간 · 3일 — 「전망」 카드 줄 옆에
    windows              **비행 적기 창** — 바람 ≤ WIND_OK · 비 없음 · 하늘 · 낮 시간대
    signal               녹조 쪽 신호 — 고온·무풍(↑) · 강우·강풍(↓) — 예측 판정 옆 한 줄
    flights(dates)       지난 비행일의 기상(ASOS 일자료) — 비행별 표 한 줄 + 판정 꼬리표

## 자료

    getUltraSrtNcst   초단기실황  기온 T1H · 1h강수 RN1 · 습도 REH · 강수형태 PTY · 풍향 VEC · 풍속 WSD   매시 :10
    getUltraSrtFcst   초단기예보  6시간 · 위 + 하늘 SKY                                                    매시 :45
    getVilageFcst     단기예보    3일 · TMP POP PCP SKY PTY WSD VEC REH TMN TMX                            02·05·…·23시 +10분
    AsosDalyInfoService/getWthrDataList   지상관측 일자료 — 평균·최고기온 · 강수 · 평균·최대풍속 · 일조 · 전운량

기상청은 **담수 수온을 주지 않는다**. 기온은 대리값이다 — 화면에도 그렇게 적는다.
격자(5 km) 는 호수 국지풍을 못 잡는다 — 풍향은 경향으로만 쓴다.

## 키 · 캐시

    config/weather.json    {"key": "...", "asos_stn": 226}   (추적 안 함 — .gitignore)
    KMA_SERVICE_KEY        환경변수가 있으면 그것이 먼저
    v9/_cache/weather/     실황 10분 · 초단기 30분 · 단기 60분 · ASOS 하루치는 영구

키가 없거나 인터넷이 없으면 `status()["ok"]` 가 False 이고 화면은 「기상 없음」 으로 남는다 —
있는 척 그리지 않는다 (payload.py 머리말과 같은 원칙).
"""
from __future__ import annotations

import datetime
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from v9.paths import REGION_CENTER, REGION_NAME, ROOT

KST = datetime.timezone(datetime.timedelta(hours=9), "KST")

CONFIG = os.path.join(ROOT, "config", "weather.json")
CACHE_DIR = os.path.join(ROOT, "v9", "_cache", "weather")
BASE = "http://apis.data.go.kr/1360000"
TIMEOUT = 8

# ── 비행 적기 기준 (m/s · % · 시) ───────────────────────────────────
# 10 m 높이 풍속이다. 기체 한계(M3M 12 m/s)가 아니라 **물 위 다중분광** 기준 — 잔물결·반짝임이
# 반사율을 흐리고, 6 m/s 를 넘으면 스컴이 흩어져 그날 판정이 과소가 된다.
WIND_GOOD = 4.0       # 이하 → 「좋음」
WIND_OK = 6.0         # 이하 → 「가능」
POP_MAX = 40          # 강수확률 초과 → 제외
HOUR_FROM, HOUR_TO = 9, 16    # 태양고도 — 반사판 보정이 통하는 낮 (KST)
WINDOW_MIN_H = 2      # 창은 2시간부터

# ── 녹조 신호 기준 (3일 예보) ─────────────────────────────────────────
HOT_TMAX = 30.0       # 최고기온 이상 → 고온
HOT_TMEAN = 27.0      # 낮 평균기온 이상 → 고온
CALM_WS = 2.5         # 낮 평균풍속 이하 → 무풍 (표면 집적)
RAIN_BIG = 20.0       # 3일 강수 합 이상 → 강우 (희석·혼합 · 며칠 뒤 유입)
WIND_MIX = 7.0        # 최대풍속 이상 → 강풍 (혼합 · 스컴 흩어짐)

# ── 비행일 꼬리표 기준 (ASOS 일자료) ─────────────────────────────────
STAMP_RAIN_DAY = 5.0      # 당일 강수 mm 이상 → 탁수
STAMP_RAIN_PREV = 10.0    # 전일 강수 mm 이상 → 탁수
STAMP_WIND_MAX = 7.0      # 당일·전일 최대풍속 m/s 이상 → 과소평가 가능
STAMP_CLOUD = 8.0         # 평균 전운량(10분위) 이상 → 흐림
STAMP_CALM = 2.0          # 평균풍속 이하 → 잔잔 (스컴 잘 뜬 날)

SKY = {1: "맑음", 3: "구름많음", 4: "흐림"}
PTY = {0: "", 1: "비", 2: "비/눈", 3: "눈", 4: "소나기", 5: "빗방울", 6: "빗방울눈날림", 7: "눈날림"}
DIRS16 = ("북", "북북동", "북동", "동북동", "동", "동남동", "남동", "남남동",
          "남", "남남서", "남서", "서남서", "서", "서북서", "북서", "북북서")

# ASOS 종관 지점 — 가까운 곳을 고른다 (좌표는 대략 · config 로 바꿀 수 있다)
ASOS = {
    226: ("보은", 36.4875, 127.7341), 133: ("대전", 36.3720, 127.3721), 131: ("청주", 36.6392, 127.4407),
    135: ("추풍령", 36.2202, 127.9946), 238: ("금산", 36.1056, 127.4817), 232: ("천안", 36.7794, 127.1211),
    236: ("부여", 36.2724, 126.9208), 127: ("충주", 36.9704, 127.9527), 221: ("제천", 37.1593, 128.1943),
    137: ("상주", 36.4085, 128.1574), 136: ("안동", 36.5730, 128.7073), 146: ("전주", 35.8214, 127.1546),
    140: ("군산", 36.0053, 126.7614), 114: ("원주", 37.3376, 127.9466), 108: ("서울", 37.5714, 126.9658),
    143: ("대구", 35.8779, 128.6531), 156: ("광주", 35.1729, 126.8916), 159: ("부산", 35.1047, 129.0320),
    138: ("포항", 36.0327, 129.3800), 105: ("강릉", 37.7515, 128.8910), 101: ("춘천", 37.9026, 127.7357),
    119: ("수원", 37.2575, 126.9830), 112: ("인천", 37.4777, 126.6249), 184: ("제주", 33.5141, 126.5297),
}

_lock = threading.Lock()
_mem = {}          # 이름 → (만료 epoch, 값)


# ── 설정 ─────────────────────────────────────────────────────────────
def _cfg():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


def save_cfg(b):
    """{key, asos_stn?} — 키는 공공데이터포털 **Decoding** 키. Encoding 키(%2B…)를 붙여 넣어도 풀어서 둔다."""
    cfg = _cfg()
    key = str(b.get("key") or "").strip()
    if key:                                   # 비워 보내면 있던 키 그대로
        if "%" in key:
            key = urllib.parse.unquote(key)
        cfg["key"] = key
    stn = b.get("asos_stn")
    try:
        cfg["asos_stn"] = int(stn) if stn not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        cfg["asos_stn"] = None
    if cfg["asos_stn"] is not None and cfg["asos_stn"] not in ASOS:
        return {"error": "모르는 ASOS 지점 번호 · 목록에서 고르기"}
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    with _lock:
        _mem.clear()
    return {"ok": True}


def key():
    return os.environ.get("KMA_SERVICE_KEY") or _cfg().get("key") or ""


def masked_key():
    k = key()
    return (k[:4] + "…" + k[-4:]) if len(k) > 12 else ("설정됨" if k else "")


# ── 격자 · 지점 ───────────────────────────────────────────────────────
def grid(lat, lon):
    """위경도 → 기상청 DFS 격자 (nx, ny). 기상청이 배포한 Lambert 정각원추 변환 그대로."""
    RE, GRID, SLAT1, SLAT2, OLON, OLAT, XO, YO = 6371.00877, 5.0, 30.0, 60.0, 126.0, 38.0, 43, 136
    D = math.pi / 180.0
    re, slat1, slat2, olon, olat = RE / GRID, SLAT1 * D, SLAT2 * D, OLON * D, OLAT * D
    sn = math.tan(math.pi * 0.25 + slat2 * 0.5) / math.tan(math.pi * 0.25 + slat1 * 0.5)
    sn = math.log(math.cos(slat1) / math.cos(slat2)) / math.log(sn)
    sf = math.tan(math.pi * 0.25 + slat1 * 0.5) ** sn * math.cos(slat1) / sn
    ro = re * sf / math.tan(math.pi * 0.25 + olat * 0.5) ** sn
    ra = re * sf / math.tan(math.pi * 0.25 + lat * D * 0.5) ** sn
    theta = lon * D - olon
    if theta > math.pi:
        theta -= 2 * math.pi
    if theta < -math.pi:
        theta += 2 * math.pi
    theta *= sn
    return int(math.floor(ra * math.sin(theta) + XO + 0.5)), int(math.floor(ro - ra * math.cos(theta) + YO + 0.5))


def _km(a, b, c, d):
    p = math.pi / 180
    x = math.sin((c - a) * p / 2) ** 2 + math.cos(a * p) * math.cos(c * p) * math.sin((d - b) * p / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(x))


def station():
    """ASOS 지점 — 설정이 있으면 그것, 없으면 지역 중심에서 가장 가까운 곳."""
    lat, lon = REGION_CENTER
    sid = _cfg().get("asos_stn")
    if sid not in ASOS:
        sid = min(ASOS, key=lambda s: _km(lat, lon, ASOS[s][1], ASOS[s][2]))
    nm, slat, slon = ASOS[sid]
    return {"id": sid, "name": nm, "km": round(_km(lat, lon, slat, slon), 1),
            "auto": _cfg().get("asos_stn") not in ASOS}


def stations():
    lat, lon = REGION_CENTER
    rows = [{"id": s, "name": v[0], "km": round(_km(lat, lon, v[1], v[2]), 1)} for s, v in ASOS.items()]
    return sorted(rows, key=lambda r: r["km"])


# ── 호출 · 캐시 ──────────────────────────────────────────────────────
class KmaError(Exception):
    pass


def _call(service, op, params, rows=1000):
    k = key()
    if not k:
        raise KmaError("서비스키 없음 · 설정 › 기상청 API")
    q = dict(params, serviceKey=k, pageNo=1, numOfRows=rows, dataType="JSON")
    url = "%s/%s/%s?%s" % (BASE, service, op, urllib.parse.urlencode(q))
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:              # 키 오류는 403 + 본문 {"OpenAPI_ServiceResponse": …}
        raw = e.read().decode("utf-8", "replace") if e.fp else ""
        raise KmaError(_auth_msg(raw) or "HTTP %d" % e.code)
    except urllib.error.URLError as e:
        raise KmaError("연결 실패 · %s" % (getattr(e, "reason", None) or e))
    except OSError as e:
        raise KmaError("연결 실패 · %s" % e)
    try:
        j = json.loads(raw)
    except ValueError:
        raise KmaError(_auth_msg(raw) or "응답 오류 · " + raw[:120].strip())
    if "OpenAPI_ServiceResponse" in j:
        raise KmaError(_auth_msg(raw) or "응답 오류")
    h = (j.get("response") or {}).get("header") or {}
    if h.get("resultCode") not in ("00", "0"):
        code = h.get("resultCode")
        if code == "03":                      # NO_DATA — 자료 없음은 오류가 아니다 (ASOS 어제치 등)
            return []
        raise KmaError("%s · %s" % (code, h.get("resultMsg", "")))
    items = (((j.get("response") or {}).get("body") or {}).get("items") or {}).get("item") or []
    return items if isinstance(items, list) else [items]


def _auth_msg(raw):
    """공공데이터포털 공통 오류 — JSON 이든 XML 이든 「등록되지 않은 서비스키」 같은 한 줄만."""
    try:
        h = json.loads(raw)["OpenAPI_ServiceResponse"]["cmmMsgHeader"]
        return "%s (%s)" % (h.get("returnAuthMsg") or h.get("errMsg"), h.get("returnReasonCode", ""))
    except (ValueError, KeyError, TypeError):
        pass
    m = re.search(r"<returnAuthMsg>([^<]+)|<errMsg>([^<]+)|<resultMsg>([^<]+)", raw or "")
    return (m.group(1) or m.group(2) or m.group(3)) if m else ""


def _disk(name):
    return os.path.join(CACHE_DIR, name + ".json")


def _cached(name, ttl, fn):
    """메모리 → 디스크 → 호출. ttl 초 안이면 다시 안 부른다. 호출이 실패하면 **오래된 것이라도** 돌려준다 (stale)."""
    now = time.time()
    with _lock:
        hit = _mem.get(name)
    if hit and hit[0] > now:
        return hit[1], None
    p = _disk(name)
    old = None
    try:
        with open(p, encoding="utf-8") as f:
            old = json.load(f)
        if old.get("at", 0) + ttl > now:
            with _lock:
                _mem[name] = (old["at"] + ttl, old["v"])
            return old["v"], None
    except (OSError, ValueError):
        old = None
    try:
        v = fn()
    except KmaError as e:
        if old:
            return old["v"], "기상청 응답 없음 · %s 전 자료" % _ago(now - old["at"])
        raise
    os.makedirs(CACHE_DIR, exist_ok=True)
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"at": now, "v": v}, f, ensure_ascii=False)
    except OSError:
        pass
    with _lock:
        _mem[name] = (now + ttl, v)
    return v, None


def _ago(sec):
    return "%d분" % (sec // 60) if sec < 3600 else "%d시간" % (sec // 3600)


def _now():
    return datetime.datetime.now(KST)


# ── 발표 시각 ─────────────────────────────────────────────────────────
def _base_ncst(t):
    t = t - datetime.timedelta(minutes=10)
    return t.strftime("%Y%m%d"), t.strftime("%H00")


def _base_ufcst(t):
    t = t - datetime.timedelta(minutes=45)
    return t.strftime("%Y%m%d"), t.strftime("%H30")


def _base_vfcst(t):
    t = t - datetime.timedelta(minutes=10)
    hs = [2, 5, 8, 11, 14, 17, 20, 23]
    h = max([x for x in hs if x <= t.hour] or [None]) if t.hour >= 2 else None
    if h is None:
        t = t - datetime.timedelta(days=1)
        h = 23
    return t.strftime("%Y%m%d"), "%02d00" % h


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _pcp(s):
    """PCP · RN1 문자열 → mm. 「강수없음」0 · 「1mm 미만」0.5 · 「30.0~50.0mm」30 · 「50.0mm 이상」50."""
    if s is None:
        return 0.0
    s = str(s)
    if "없음" in s:
        return 0.0
    if "미만" in s:
        return 0.5
    m = re.search(r"[\d.]+", s)
    return float(m.group()) if m else 0.0


def wd16(deg):
    if deg is None:
        return ""
    return DIRS16[int((deg + 11.25) // 22.5) % 16]


# ── 실황 · 예보 ─────────────────────────────────────────────────────
def _fetch_ncst(nx, ny):
    d, t = _base_ncst(_now())
    items = _call("VilageFcstInfoService_2.0", "getUltraSrtNcst",
                  {"base_date": d, "base_time": t, "nx": nx, "ny": ny}, rows=50)
    v = {i["category"]: _num(i.get("obsrValue")) for i in items}
    return {"base": d + t, "t": v.get("T1H"), "rn1": v.get("RN1"), "reh": v.get("REH"),
            "pty": int(v.get("PTY") or 0), "wd": v.get("VEC"), "ws": v.get("WSD")}


def _fetch_ufcst(nx, ny):
    d, t = _base_ufcst(_now())
    items = _call("VilageFcstInfoService_2.0", "getUltraSrtFcst",
                  {"base_date": d, "base_time": t, "nx": nx, "ny": ny}, rows=200)
    return {"base": d + t, "items": [(i["category"], i["fcstDate"], i["fcstTime"], i.get("fcstValue")) for i in items]}


def _fetch_vfcst(nx, ny):
    d, t = _base_vfcst(_now())
    items = _call("VilageFcstInfoService_2.0", "getVilageFcst",
                  {"base_date": d, "base_time": t, "nx": nx, "ny": ny}, rows=1200)
    return {"base": d + t, "items": [(i["category"], i["fcstDate"], i["fcstTime"], i.get("fcstValue")) for i in items]}


def _hours(uf, vf):
    """시간별 한 줄 — 단기예보 위에 초단기예보(6시간)를 덮는다. 초단기가 더 최근 발표다."""
    H = {}

    def put(cat, d, t, val):
        k = d + t[:2]
        row = H.setdefault(k, {"at": "%s-%s-%sT%s:00" % (d[:4], d[4:6], d[6:], t[:2]), "date": d, "h": int(t[:2])})
        if cat in ("TMP", "T1H"):
            row["t"] = _num(val)
        elif cat == "SKY":
            row["sky"] = int(_num(val) or 1)
        elif cat == "PTY":
            row["pty"] = int(_num(val) or 0)
        elif cat == "POP":
            row["pop"] = int(_num(val) or 0)
        elif cat in ("PCP", "RN1"):
            row["pcp"] = _pcp(val)
        elif cat == "WSD":
            row["ws"] = _num(val)
        elif cat == "VEC":
            row["wd"] = _num(val)
        elif cat == "REH":
            row["reh"] = _num(val)
        elif cat == "TMN":
            row["tmn"] = _num(val)
        elif cat == "TMX":
            row["tmx"] = _num(val)

    for c, d, t, v in (vf or {}).get("items") or []:
        put(c, d, t, v)
    for c, d, t, v in (uf or {}).get("items") or []:
        put(c, d, t, v)
    now = _now()
    cut = now.strftime("%Y%m%d%H")
    rows = [H[k] for k in sorted(H) if k >= cut and "t" in H[k]]
    return rows[:72]


def _days(hours):
    """하루 한 줄 — 최고·최저 · 강수확률 최대 · 강수 합 · 낮 평균풍속 · 최대풍속 · 낮 하늘(가장 흐린 쪽)."""
    D = {}
    for h in hours:
        r = D.setdefault(h["date"], {"date": h["date"], "t": [], "ws": [], "ws_day": [], "t_day": [], "pop": 0, "pcp": 0.0, "sky": [], "wd": [], "tmn": None, "tmx": None})
        if h.get("t") is not None:
            r["t"].append(h["t"])
        if h.get("ws") is not None:
            r["ws"].append(h["ws"])
        r["pop"] = max(r["pop"], h.get("pop") or 0)
        r["pcp"] += h.get("pcp") or 0
        if h.get("tmn") is not None:
            r["tmn"] = h["tmn"]
        if h.get("tmx") is not None:
            r["tmx"] = h["tmx"]
        if HOUR_FROM <= h["h"] <= HOUR_TO:
            if h.get("ws") is not None:
                r["ws_day"].append(h["ws"])
            if h.get("t") is not None:
                r["t_day"].append(h["t"])
            if h.get("sky"):
                r["sky"].append(h["sky"])
            if h.get("wd") is not None and (h.get("ws") or 0) >= 1.0:
                r["wd"].append(h["wd"])
    out = []
    for d in sorted(D):
        r = D[d]
        mean = lambda xs: (round(sum(xs) / len(xs), 1) if xs else None)   # noqa: E731
        wd = None
        if r["wd"]:
            x = sum(math.cos(math.radians(a)) for a in r["wd"]); y = sum(math.sin(math.radians(a)) for a in r["wd"])
            wd = (math.degrees(math.atan2(y, x)) + 360) % 360
        out.append({"date": d, "tmax": r["tmx"] if r["tmx"] is not None else (max(r["t"]) if r["t"] else None),
                    "tmin": r["tmn"] if r["tmn"] is not None else (min(r["t"]) if r["t"] else None),
                    "t_day": mean(r["t_day"]), "pop": r["pop"], "pcp": round(r["pcp"], 1),
                    "ws_day": mean(r["ws_day"]), "ws_max": max(r["ws"]) if r["ws"] else None,
                    "sky": max(r["sky"]) if r["sky"] else None, "wd": wd, "wd_txt": wd16(wd),
                    "partial": len(r["t_day"]) < (HOUR_TO - HOUR_FROM + 1)})
    return out[:4]


def _quality(h):
    """시간 하나의 촬영 품질 — good · ok · None."""
    if not (HOUR_FROM <= h["h"] <= HOUR_TO):
        return None
    ws, pty, pop, sky = h.get("ws") or 0, h.get("pty") or 0, h.get("pop") or 0, h.get("sky") or 1
    if pty or pop > POP_MAX or ws > WIND_OK:
        return None
    if ws <= WIND_GOOD and sky in (1, 3) and pop <= 30:
        return "good"
    return "ok"


def _windows(hours):
    """날마다 가장 좋은 창 하나 — 이어진 good 이 길면 그것, 없으면 ok 포함."""
    by = {}
    for h in hours:
        by.setdefault(h["date"], []).append(h)
    out = []
    for d in sorted(by):
        best = None
        for level in (("good",), ("good", "ok")):
            run, runs = [], []
            for h in by[d]:
                q = _quality(h)
                if q in level:
                    run.append(h)
                else:
                    if run:
                        runs.append(run)
                    run = []
            if run:
                runs.append(run)
            runs = [r for r in runs if len(r) >= WINDOW_MIN_H]
            if runs:
                r = max(runs, key=len)
                best = {"date": d, "from": r[0]["h"], "to": r[-1]["h"] + 1, "hours": len(r),
                        "quality": "good" if level == ("good",) else "ok",
                        "ws_max": max(x.get("ws") or 0 for x in r), "sky": max(x.get("sky") or 1 for x in r),
                        "wd_txt": wd16(r[len(r) // 2].get("wd"))}
                break
        if best is None:
            day = [h for h in by[d] if HOUR_FROM <= h["h"] <= HOUR_TO]
            why = []
            if any(h.get("pty") for h in day):
                why.append("비")
            elif any((h.get("pop") or 0) > POP_MAX for h in day):
                why.append("강수확률 %d %%" % max(h.get("pop") or 0 for h in day))
            if any((h.get("ws") or 0) > WIND_OK for h in day):
                why.append("바람 %.0f m/s" % max(h.get("ws") or 0 for h in day))
            best = {"date": d, "quality": "no", "why": " · ".join(why) if why else ("낮 시간 지남" if not day else "창 없음"),
                    "partial": not day}
        out.append(best)
    return out[:4]


def _signal(days):
    """3일 예보 → 녹조 쪽 방향. 숫자를 바꾸지 않는다 — 판정 옆 한 줄과 화살표뿐."""
    ds = [d for d in days[:3] if d.get("t_day") is not None or d.get("tmax") is not None]
    if not ds:
        return None
    tmax = max((d["tmax"] for d in ds if d.get("tmax") is not None), default=None)
    tday = [d["t_day"] for d in ds if d.get("t_day") is not None]
    wsday = [d["ws_day"] for d in ds if d.get("ws_day") is not None]
    rain = sum(d.get("pcp") or 0 for d in ds)
    wmax = max((d["ws_max"] for d in ds if d.get("ws_max") is not None), default=0)
    hot = (tmax is not None and tmax >= HOT_TMAX) or (tday and sum(tday) / len(tday) >= HOT_TMEAN)
    calm = bool(wsday) and sum(wsday) / len(wsday) <= CALM_WS
    why = []
    if hot:
        why.append("고온 · 최고 %.0f ℃" % tmax if tmax is not None else "고온")
    if calm:
        why.append("무풍 · 낮 평균 %.1f m/s → 표면 집적" % (sum(wsday) / len(wsday)))
    if rain >= RAIN_BIG:
        why.append("강우 %.0f mm 예보 → 희석·혼합 · 며칠 뒤 유입 증가 가능" % rain)
    if wmax >= WIND_MIX:
        why.append("강풍 %.0f m/s → 혼합 · 스컴 흩어짐" % wmax)
    if rain >= RAIN_BIG or wmax >= WIND_MIX:
        d, txt = "down", "일시 감소 쪽"
    elif hot and calm:
        d, txt = "up", "증식·집적 쪽"
    elif hot or calm:
        d, txt = "up1", "다소 증가 쪽"
    else:
        d, txt = "flat", "날씨 변수 없음"
    return {"dir": d, "text": txt, "why": why, "days": len(ds),
            "note": "기온은 수온의 대리값 · 격자 5 km 예보"}


def status(refresh=False):
    """실황 · 시간별 · 일별 · 비행 적기 창 · 녹조 신호. 키가 없으면 ok=False 와 사유."""
    lat, lon = REGION_CENTER
    nx, ny = grid(lat, lon)
    out = {"ok": False, "region": REGION_NAME, "grid": {"nx": nx, "ny": ny, "lat": lat, "lon": lon},
           "station": station(), "key": bool(key()), "key_masked": masked_key(),
           "limits": {"wind_good": WIND_GOOD, "wind_ok": WIND_OK, "pop_max": POP_MAX, "hour_from": HOUR_FROM, "hour_to": HOUR_TO},
           "now": None, "hours": [], "days": [], "windows": [], "signal": None, "error": None, "stale": None,
           "at": _now().isoformat(timespec="minutes")}
    if not key():
        out["error"] = "서비스키 없음"
        return out
    if refresh:
        with _lock:
            _mem.clear()
        for nm in ("ncst", "ufcst", "vfcst"):
            try:
                os.remove(_disk("%s_%d_%d" % (nm, nx, ny)))
            except OSError:
                pass
    jobs = {"ncst": (600, lambda: _fetch_ncst(nx, ny)),
            "ufcst": (1800, lambda: _fetch_ufcst(nx, ny)),
            "vfcst": (3600, lambda: _fetch_vfcst(nx, ny))}

    def run(nm):
        ttl, fn = jobs[nm]
        try:
            return _cached("%s_%d_%d" % (nm, nx, ny), ttl, fn)
        except KmaError as e:
            return None, str(e)

    with ThreadPoolExecutor(max_workers=3) as ex:
        res = dict(zip(jobs, ex.map(run, jobs)))
    errs = sorted(set(e for v, e in res.values() if e and v is None))     # 셋이 같은 키 오류면 한 번만
    stale = [e for v, e in res.values() if e and v is not None]
    nc, uf, vf = res["ncst"][0], res["ufcst"][0], res["vfcst"][0]
    if nc:
        sky0 = None
        for c, d, t, v in (uf or {}).get("items") or []:
            if c == "SKY":
                sky0 = int(_num(v) or 0)
                break
        nc = dict(nc, sky=sky0, sky_txt=SKY.get(sky0, ""), pty_txt=PTY.get(nc.get("pty") or 0, ""), wd_txt=wd16(nc.get("wd")))
    out["now"] = nc
    hours = _hours(uf, vf)
    for h in hours:
        h["q"] = _quality(h) or ("off" if not (HOUR_FROM <= h["h"] <= HOUR_TO) else "no")
    out["hours"] = hours
    out["days"] = _days(hours)
    out["windows"] = _windows(hours)
    out["signal"] = _signal(out["days"])
    out["ok"] = bool(nc or hours)
    out["error"] = " · ".join(errs) if errs else None
    out["stale"] = stale[0] if stale else None
    out["base"] = {"ncst": (nc or {}).get("base"), "vfcst": (vf or {}).get("base")}
    return out


# ── 지난 비행일 — ASOS 일자료 ─────────────────────────────────────────
def _asos_range(stn, d0, d1):
    items = _call("AsosDalyInfoService", "getWthrDataList",
                  {"dataCd": "ASOS", "dateCd": "DAY", "startDt": d0, "endDt": d1, "stnIds": stn}, rows=31)
    out = {}
    for i in items:
        d = str(i.get("tm", "")).replace("-", "")
        out[d] = {"t_avg": _num(i.get("avgTa")), "t_max": _num(i.get("maxTa")), "t_min": _num(i.get("minTa")),
                  "rain": _num(i.get("sumRn")) or 0.0, "ws_avg": _num(i.get("avgWs")), "ws_max": _num(i.get("maxWs")),
                  "ws_max_wd": _num(i.get("maxWsWd")), "gust": _num(i.get("maxInsWs")),
                  "sun_hr": _num(i.get("sumSsHr")), "cloud": _num(i.get("avgTca")), "reh": _num(i.get("avgRhm"))}
    return out


def _asos_day(stn, d):
    """하루치 — 디스크에 영구. 없는 날(아직 안 나온 어제치)은 None 을 캐시하지 않는다."""
    p = _disk("asos_%d_%s" % (stn, d))
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)["v"]
    except (OSError, ValueError, KeyError):
        return None


def _asos_fill(stn, dates):
    """비행일마다 [d-3, d] 를 한 번에 받아 하루치로 나눠 둔다. 이미 있는 날은 건너뛴다."""
    want = sorted({dd for d in dates for dd in _back(d, 3)})
    need = [d for d in want if not _asos_day(stn, d)]
    if not need:
        return None
    err = None
    # 이어진 날짜를 한 구간으로
    spans, cur = [], [need[0], need[0]]
    for d in need[1:]:
        if _days_between(cur[1], d) <= 1:
            cur[1] = d
        else:
            spans.append(cur); cur = [d, d]
    spans.append(cur)
    os.makedirs(CACHE_DIR, exist_ok=True)
    for a, b in spans:
        try:
            got = _asos_range(stn, a, b)
        except KmaError as e:
            err = str(e)
            continue
        for d, v in got.items():
            try:
                with open(_disk("asos_%d_%s" % (stn, d)), "w", encoding="utf-8") as f:
                    json.dump({"at": time.time(), "v": v}, f, ensure_ascii=False)
            except OSError:
                pass
    return err


def _back(d, n):
    base = datetime.date(int(d[:4]), int(d[4:6]), int(d[6:]))
    return [(base - datetime.timedelta(days=i)).strftime("%Y%m%d") for i in range(n, -1, -1)]


def _days_between(a, b):
    return (datetime.date(int(b[:4]), int(b[4:6]), int(b[6:])) - datetime.date(int(a[:4]), int(a[4:6]), int(a[6:]))).days


def _stamp(day, prev, prev3):
    """비행일 하나의 기상 + 판정 꼬리표. day 없으면 None."""
    if not day:
        return None
    flags = []
    rain_prev = (prev or {}).get("rain") or 0
    rain3 = sum((p or {}).get("rain") or 0 for p in prev3)
    if (day.get("rain") or 0) >= STAMP_RAIN_DAY or rain_prev >= STAMP_RAIN_PREV:
        flags.append({"k": "rain", "t": "비 · 탁수 영향 가능", "d": "당일 %.0f · 전일 %.0f mm" % (day.get("rain") or 0, rain_prev)})
    wmax = max(day.get("ws_max") or 0, (prev or {}).get("ws_max") or 0)
    if wmax >= STAMP_WIND_MAX:
        flags.append({"k": "wind", "t": "강풍 · 스컴 흩어짐 → 과소평가 가능", "d": "최대 %.1f m/s" % wmax})
    if (day.get("cloud") or 0) >= STAMP_CLOUD:
        flags.append({"k": "cloud", "t": "흐림 · 반사율 품질 낮음", "d": "전운량 %.0f/10" % day["cloud"]})
    if day.get("ws_avg") is not None and day["ws_avg"] <= STAMP_CALM and not flags:
        flags.append({"k": "calm", "t": "잔잔 · 스컴이 잘 뜬 날", "d": "평균 %.1f m/s" % day["ws_avg"]})
    return dict(day, rain_prev=rain_prev, rain_3d=round(rain3, 1), flags=flags,
                wd_txt=wd16(day.get("ws_max_wd")),
                summary=" · ".join(x for x in [
                    ("기온 %.0f ℃" % day["t_avg"]) if day.get("t_avg") is not None else "",
                    ("바람 %.1f m/s" % day["ws_avg"]) if day.get("ws_avg") is not None else "",
                    ("비 %.0f mm" % day["rain"]) if (day.get("rain") or 0) >= 1.0 else "",
                    ("전일 비 %.0f mm" % rain_prev) if rain_prev >= 1.0 else "",
                    ("구름 %.0f/10" % day["cloud"]) if day.get("cloud") is not None else "",
                ] if x))


def flights(dates):
    """{날짜: 스탬프|None} · 지점 · 오류. 비행 전 3일치도 같이 받는다 (전일 비 · 3일 강수)."""
    st = station()
    out = {"station": st, "flights": {}, "error": None,
           "limits": {"rain_day": STAMP_RAIN_DAY, "rain_prev": STAMP_RAIN_PREV, "wind_max": STAMP_WIND_MAX, "cloud": STAMP_CLOUD, "calm": STAMP_CALM}}
    dates = [d for d in dates if re.match(r"^\d{8}$", d)]
    if not dates:
        return out
    if not key():
        out["error"] = "서비스키 없음"
        return out
    today = _now().strftime("%Y%m%d")
    out["error"] = _asos_fill(st["id"], [d for d in dates if d < today])
    for d in dates:
        back = _back(d, 3)
        rows = [_asos_day(st["id"], x) for x in back]
        out["flights"][d] = _stamp(rows[-1], rows[-2], rows[:-1])
    return out


def test():
    """설정 화면 「연결 시험」 — 실황 한 번. 키·격자·지점을 함께 돌려준다."""
    s = status(refresh=True)
    return {"ok": s["ok"], "error": s["error"], "now": s["now"], "grid": s["grid"], "station": s["station"],
            "key_masked": s["key_masked"], "at": s["at"]}
