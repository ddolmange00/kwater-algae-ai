# -*- coding: utf-8 -*-
"""국립환경과학원 환경위성센터(NESC) GEMS Open-API 클라이언트.

GEMS 는 천리안2B 탑재 **대기질** 관측기지 수질 센서가 아니다.
녹조 화소를 보는 용도가 아니라, **촬영일의 구름·에어로졸 조건을 기록**하는 용도다.
(근거·한계 = 문서/분석/위성API_GEMS_실측조사_20260824.md)

키는 코드에 넣지 않는다. 환경변수로 준다:
    set GEMS_API_KEY=api-xxxxxxxx        (cmd)
    $env:GEMS_API_KEY="api-xxxxxxxx"     (PowerShell)

사용:
    uv run python src/analysis/gems_api.py catalog          # 산출물 전수 목록
    uv run python src/analysis/gems_api.py keyinfo          # 키 유효기간 확인
    uv run python src/analysis/gems_api.py slots 20230904   # 그날 관측 슬롯
    uv run python src/analysis/gems_api.py flights          # 촬영 24일 대기조건표
"""

import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request

import numpy as np
import rasterio

from _paths import DERIVED

KEY = os.environ.get("GEMS_API_KEY", "")
API = "https://nesc.nier.go.kr:38032"          # createURL.do 가 알려주는 실제 API 호스트
WEB = "https://nesc.nier.go.kr"                # 카탈로그 조회용 웹 엔드포인트
CACHE = os.path.join(DERIVED, "gems")

# 대청호 일대 bbox (좌상단 / 우하단)
BBOX = dict(lt_lon=127.40, lt_lat=36.55, rb_lon=127.70, rb_lat=36.30)

# 촬영일 · KST 시작~종료 (출처: 문서/기획/01_문제상황/과거보고서/2019보고서/01-04-06_*.md §5-2)
FLIGHTS = [
    ("20220812", "16:31", "17:03"), ("20220819", "10:48", "11:07"),
    ("20220831", "16:29", "16:54"), ("20220916", "08:36", "09:00"),
    ("20220920", "08:06", "08:30"), ("20221005", "08:55", "09:18"),
    ("20221011", "08:33", "08:55"), ("20221013", "09:03", "09:28"),
    ("20221015", "08:38", "09:03"), ("20221017", "08:43", "09:12"),
    ("20221019", "09:39", "10:00"), ("20221021", "09:42", "10:05"),
    ("20230814", "09:12", "09:44"), ("20230816", "09:23", "09:43"),
    ("20230831", "16:22", "16:46"), ("20230904", "15:13", "15:43"),
    ("20230907", "15:47", "16:12"), ("20230910", "15:36", "16:08"),
    ("20230914", "15:24", "15:48"), ("20230919", "14:44", "15:12"),
    ("20230922", "15:05", "15:29"), ("20231006", "14:01", "14:24"),
    ("20231009", "13:31", "13:55"), ("20231012", "13:56", "14:20"),
]


def _need_key():
    if not KEY:
        sys.exit("환경변수 GEMS_API_KEY 가 없습니다. 발급키를 넣고 다시 실행하세요.")


def _get(url, timeout=180):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=timeout).read()


def _post(path, **form):
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(
        WEB + path, data=data,
        headers={"X-Requested-With": "XMLHttpRequest",
                 "Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": "Mozilla/5.0"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read().decode("utf-8"))


# ---------------------------------------------------------------- 카탈로그

def catalog():
    """제공 산출물 전수. frmatSe 01=이미지 02=데이터."""
    out = {}
    for frmat, label in [("01", "IMAGE"), ("02", "DATA")]:
        sats = [d for d in _post("/ko/data/openapi/openApi/selectSatellite.do",
                                 svcSe="04", frmatSe=frmat)["data"] if d["ATRB_SE"] == "01"]
        for s in sats:
            lvls = [d for d in _post("/ko/data/openapi/openApi/selectOption.do",
                                     svcSe="04", beforeOption=s["CODE"], frmatSe=frmat)["data"]
                    if d["ATRB_SE"] == "03"]
            for l in lvls:
                types = [d for d in _post("/ko/data/openapi/openApi/selectOption.do",
                                          svcSe="04", beforeOption=l["CODE"], frmatSe=frmat)["data"]
                         if d["ATRB_SE"] == "04"]
                key = f"{label} {s['CODE']}/{l['CODE']}"
                out[key] = [(t["CODE"], t["KNAME"]) for t in types]
    return out


def keyinfo():
    _need_key()
    return json.loads(_get(f"{API}/api/getKeyInfo.do?format=json&key={KEY}"))


def slots(day, lvl="L2", typ="AERAOD"):
    """그날(UTC 기준) 관측 슬롯 목록."""
    _need_key()
    u = (f"{API}/api/GK2/{lvl}/{typ}/data/getFileDateList.do"
         f"?sDate={day}0000&eDate={day}2359&format=json&key={KEY}")
    return sorted(x["item"] for x in json.loads(_get(u))["list"])


# ---------------------------------------------------------------- 자료 추출

def extract(typ, when, lvl="L2"):
    """대청호 bbox 만 잘라 받는다. 전량(65MB) 대신 ~90KB. 경로를 돌려준다."""
    _need_key()
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{typ}_{when}.nc")
    if not os.path.exists(path):
        q = urllib.parse.urlencode({**BBOX, "date": when, "key": KEY})
        body = _get(f"{API}/api/GK2/{lvl}/{typ}/data/getExtractFileItem.do?{q}")
        if body[:1] == b"{":                      # 오류는 JSON 으로 온다
            raise RuntimeError(body[:200].decode("utf-8", "replace"))
        with open(path, "wb") as f:
            f.write(body)
    return path


def field(path, name):
    """netCDF 변수 하나를 배열로. 결측(-1e30)은 NaN 으로 바꾼다."""
    with rasterio.open(f"netcdf:{path}:{name}") as ds:
        a = ds.read(1).astype("f8")
    a[a < -1e29] = np.nan
    return a


def nearest_slot(day, start, end):
    """촬영 중간시각에 가장 가까운 GEMS 슬롯(KST 매시 45분) → (KST시각, UTC파일키)."""
    base = dt.datetime.strptime(day, "%Y%m%d")
    h1, m1 = map(int, start.split(":"))
    h2, m2 = map(int, end.split(":"))
    mid = base + dt.timedelta(minutes=(h1 * 60 + m1 + h2 * 60 + m2) // 2)
    cands = [base.replace(hour=h, minute=45) for h in range(7, 17)]
    best = min(cands, key=lambda c: abs((c - mid).total_seconds()))
    return best, (best - dt.timedelta(hours=9)).strftime("%Y%m%d%H%M") + "00"


def flights():
    """촬영 24일 × 구름·에어로졸 조건표."""
    rows = []
    hdr = (f"{'촬영일':<10}{'촬영(KST)':<14}{'슬롯':<7}"
           f"{'유효운량':>9}{'구름복사비':>11}{'AOD443':>9}{'UVAI':>7}{'태양천정°':>9}")
    print(hdr)
    for day, s, e in FLIGHTS:
        slot, when = nearest_slot(day, s, e)
        cloud = extract("CLOUD", when)
        aero = extract("AERAOD", when)
        r = dict(
            촬영일=day, 슬롯=slot.strftime("%H:%M"),
            ecf=float(np.nanmean(field(cloud, "/Data Fields/EffectiveCloudFraction"))),
            crf=float(np.nanmean(field(cloud, "/Data Fields/CloudRadianceFraction"))),
            aod=float(np.nanmean(field(aero, "/Data Fields/FinalAerosolOpticalDepth"))),
            uvai=float(np.nanmean(field(aero, "/Data Fields/UVAerosolIndex"))),
            sza=float(np.nanmean(field(cloud, "/Geolocation Fields/SolarZenithAngle"))),
        )
        rows.append(r)
        fmt = lambda v: "nan" if np.isnan(v) else f"{v:.3f}"
        print(f"{day:<10}{s + '~' + e:<14}{r['슬롯']:<7}"
              f"{fmt(r['ecf']):>9}{fmt(r['crf']):>11}{fmt(r['aod']):>9}"
              f"{r['uvai']:7.2f}{r['sza']:9.1f}")
    os.makedirs(CACHE, exist_ok=True)
    out = os.path.join(CACHE, "촬영일_대기조건.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print(f"\n저장: {out}")
    return rows


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "keyinfo"
    if cmd == "catalog":
        for k, v in catalog().items():
            print(f"[{k}] {len(v)}종")
            for code, name in v:
                print(f"   {code:<24}{name}")
    elif cmd == "keyinfo":
        print(json.dumps(keyinfo(), ensure_ascii=False, indent=1))
    elif cmd == "slots":
        print("\n".join(slots(sys.argv[2])))
    elif cmd == "flights":
        flights()
    else:
        sys.exit(__doc__)
