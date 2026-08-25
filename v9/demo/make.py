# -*- coding: utf-8 -*-
"""표본 색인 — 굽기가 하나도 없을 때 화면이 무엇을 그리는지 보여 준다.

    python v9/demo/make.py          v9/demo/data/*.json 다섯 개를 만든다

## 왜 두는가

`v8/out/` 이 비어 있으면 색인도 비고, 화면은 빈 껍데기가 된다. 그러면 화면을 만든
사람조차 자기가 무엇을 만들었는지 볼 수 없다. 그래서 **촬영일 다섯 개 분량의 표본**을
둔다 — 굽기가 들어오는 순간 이 자료는 자동으로 밀려난다(`api/payload.py:source_of`).

## 지어낸 값이 진짜로 보이지 않게

- 모든 파일에 `"demo": true` 가 박혀 있고 화면 곳곳에 **표본** 배지가 뜬다.
- 판정 래스터(PNG)는 **만들지 않는다.** 지도에는 핫스팟 원과 감시지점만 뜬다 —
  없는 그림을 지어내면 "여기는 녹조가 없다" 로 읽히기 때문이다(`SERVICE.md` 와 같은 태도).
- 촬영일·좌표는 **실재하는 것**을 쓴다: `data/01_raw/` 에 원본이 있는 다섯 날과
  대청호 회남수역 실제 범위다. 지어낸 것은 면적·지수 값뿐이다.

## 값을 어떻게 골랐나

`v8/service/grade.py` 머리말의 실측 분포를 눈금 삼았다 — 기준선 −0.03·+0.03·+0.10·+0.20
에서 촬영일마다 물 화소의 50~59% / 16~51% / 5~40% / 1~20% 가 잡혔다는 기록이다.
표본도 그 폭 안에서 움직인다. 10월 촬영일이 8월보다 옅은 것은 수온이 내려간 뒤라
그렇게 두었다.
"""
from __future__ import annotations

import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from v9.paths import DEMO_DIR, KST, REGION_LABEL, ensure, use_stdout_utf8  # noqa: E402

use_stdout_utf8()

# 대청호 회남수역 — **실제로 촬영된 범위**. 진짜 색인(20220812)의 `bounds` 를 그대로 쓴다.
# 순서는 v8 색인과 같은 [서, 남, 동, 북] 이다 (`index/raster.py:_px_m`).
BOUNDS = [127.56884684, 36.42679389, 127.58975215, 36.44617590]
CENTER = [36.43648, 127.57930]

# 촬영일 — `data/01_raw/` 에 원본이 실제로 있는 날들
FLIGHTS = [
    # 날짜        이륙    착륙    프레임  물ha   등급별 ha (없음·옅음·보통·짙음·심각)
    ("20220812", "10:48", "11:19", 388, 118.6, [42.1, 38.4, 21.7, 12.3, 4.1]),
    ("20221011", "11:02", "11:34", 412, 133.4, [38.2, 42.6, 28.5, 18.0, 6.1]),
    ("20221013", "10:55", "11:28", 401, 131.8, [31.4, 39.9, 31.7, 22.6, 6.2]),
    ("20221021", "11:11", "11:41", 377, 127.2, [49.8, 41.3, 20.9, 12.4, 2.8]),
    ("20231012", "10:39", "11:12", 430, 129.5, [78.2, 34.1, 13.1, 3.6, 0.5]),
]

# 감시지점 — `v8/data/<판정>/config/sites.json` 의 표본 좌표를 그대로 가져왔다.
# 진짜 취수탑 좌표가 들어오면 그 파일만 바꾸면 되고 여기는 안 봐도 된다.
SITES = [
    {"id": "S1", "name": "회남 취수탑", "kind": "취수탑",
     "lat": 36.441018, "lon": 127.576220, "radius_m": 300},
    {"id": "S2", "name": "회남수역 상류 감시점", "kind": "감시점",
     "lat": 36.436664, "lon": 127.573210, "radius_m": 300},
    {"id": "S3", "name": "회남대교 하류 감시점", "kind": "감시점",
     "lat": 36.433083, "lon": 127.572282, "radius_m": 300},
]

# 핫스팟 자리 — 촬영 범위 안에서 고른 다섯 곳. 날마다 상위 몇 개가 살아남는지가 달라진다.
SPOTS = [
    (36.43402, 127.57488), (36.43870, 127.57961), (36.44215, 127.58402),
    (36.43108, 127.57190), (36.44018, 127.58730),
]


def _iso(date, hm):
    return "%s-%s-%sT%s:00%s" % (date[:4], date[4:6], date[6:], hm, KST)


def _value(act_ha, severe_ha, water_ha):
    """면적에서 지수 분포를 되짚는다 — 넓게 잡힌 날일수록 중앙·상위값이 위로 간다."""
    frac = act_ha / max(water_ha, 1e-6)
    p50 = round(-0.055 + 0.62 * frac, 4)
    p90 = round(0.052 + 0.95 * frac, 4)
    mx = round(0.185 + 1.30 * frac + 0.9 * (severe_ha / max(water_ha, 1e-6)), 4)
    return {"p50": p50, "p90": p90, "max": mx, "min": round(p50 - 0.11, 4)}


def _hotspots(ha, water_ha):
    """대응대상 면적을 상위 조각들로 쪼갠다. 큰 것부터 — 화면 목록 순서가 곧 출동 순서다."""
    act = ha[3] + ha[4]
    if act < 0.05:
        return []
    share = (0.34, 0.24, 0.17, 0.14, 0.11)
    out = []
    for i, (lat, lon) in enumerate(SPOTS):
        a = round(act * share[i], 2)
        if a < 0.30:                     # 30 a 미만은 배를 띄울 크기가 아니다
            break
        g = 4 if (i == 0 and ha[4] > 1.0) else 3
        v = _value(act, ha[4], water_ha)
        out.append({
            "id": "H%d" % (i + 1),
            "lat": lat, "lon": lon,
            "ha": a,
            "radius_m": int(round((a * 10000.0 / 3.14159) ** 0.5)),
            "grade": g,
            "value": {"p50": round(v["p50"] + 0.09 - 0.012 * i, 4),
                      "max": round(v["max"] - 0.015 * i, 4)},
            "count_median": 14 - i,
            "std_median": round(0.0221 + 0.0013 * i, 4),
        })
    return out


def _sites(ha, water_ha):
    """감시지점 블록 — **진짜 색인과 같은 모양**이라야 화면이 한 벌로 돈다.

    `service/index/zones.py:sites` 가 내는 필드를 그대로 채운다: value 는 스칼라가
    아니라 {p50,p90,max} 이고, 지점 반경 안에서 다시 센 면적이 따라붙는다.
    """
    v = _value(ha[3] + ha[4], ha[4], water_ha)
    act = ha[3] + ha[4]
    rows = []
    for i, s in enumerate(SITES):
        p50 = round(v["p50"] + 0.075 - 0.045 * i, 4)
        share = (0.11, 0.07, 0.03)[i]          # 지점 반경이 수역의 일부만 덮는다
        rows.append(dict(
            s,
            water_ha=round(water_ha * (0.16 - 0.03 * i), 2),
            value={"p50": p50,
                   "p90": round(p50 + 0.115, 4),
                   "max": round(v["max"] - 0.06 * i, 4)},
            grade=(4 if p50 >= 0.20 else 3 if p50 >= 0.10 else
                   2 if p50 >= 0.03 else 1 if p50 >= -0.03 else 0),
            act_ha=round(act * share, 2),
            severe_ha=round(ha[4] * share, 2),
            severe_m=int(180 + 240 * i),
            sample=True))
    return rows


def build(date, start, end, frames, water_ha, ha, prev=None):
    judged = round(sum(ha), 2)
    act = round(ha[3] + ha[4], 2)
    severe = round(ha[4], 2)
    # 물가 10 m 띠 안에 든 대응대상의 비율. 겹침이 많은 날일수록 경계가 깨끗하고,
    # 넓게 잡힌 날일수록 물가가 더 섞인다 — 20230831 실측 30% 가 이 폭의 한가운데다.
    shore_share = round(0.34 - 0.00022 * frames + 0.0018 * act, 3)
    inner = round(act * (1 - shore_share), 2)
    blk = {
        "id": "ndci", "label": "규칙식 (NDWI+NDCI)", "short": "규칙식", "unit": "",
        "kind": "1단계 NDWI · 2단계 NDCI",
        "note": "① NDWI 로 물만 남기고 ② 그 안에서 NDCI 로 녹조를 잰다.",
        "water_ha": water_ha, "judged_ha": judged,
        "grade_ha": [round(x, 2) for x in ha],
        "act_ha": act, "act_inner_ha": inner, "shore_share": shore_share,
        "severe_ha": severe,
        "value": _value(act, severe, water_ha),
        "hotspots": _hotspots(ha, water_ha),
        "sites": _sites(ha, water_ha),
        "png": {},                       # 표본에는 판정 래스터가 없다 (머리말)
    }
    idx = {
        "demo": True,
        "date": date,
        "region": REGION_LABEL,
        "flight": {"start": _iso(date, start), "end": _iso(date, end),
                   "frames": frames, "clock_skew": False},
        "scale": "fixed",
        "res_m": 1.58,
        "water_ha": water_ha,
        "quality": {
            # 한 수면 화소를 덮은 장수. 실측 폭이 12~18 장이다 (docs/SERVICE.md).
            "count_median": 12 + (frames - 377) // 15,
            "std_median": round(0.0264 - 0.000012 * frames, 4),
            "shore_ratio": round(1.0 + shore_share * 11.0, 2),
            "cov_frac": round(0.83 + 0.00026 * frames, 3),
            "frames_used": frames,
        },
        "source": "v1",
        "rgb_png": None, "rgb_bounds": None, "rgb_src": None,
        "skipped": {"chla": "v1 반사율에서 값이 죽는다 (물 화소 p99 = 0.00 µg/L)",
                    "ai": "이 촬영일은 아직 판정하지 않았다 (v8/detect/infer.py)"},
        "shore_m": 10.0,
        "primary": "ndci",
        "methods": {"ndci": blk},
        "bounds": BOUNDS,
        "center": CENTER,
    }
    if prev:
        pa, pb = prev["methods"]["ndci"], blk
        def _d(x):
            return datetime.date(int(x[:4]), int(x[4:6]), int(x[6:]))
        d = (_d(date) - _d(prev["date"])).days
        idx["delta"] = {
            "from": prev["date"], "days": d,
            "act_ha": round(pb["act_ha"] - pa["act_ha"], 2),
            "severe_ha": round(pb["severe_ha"] - pa["severe_ha"], 2),
            "act_pct": (None if pa["act_ha"] < 0.01 else
                        round((pb["act_ha"] - pa["act_ha"]) / pa["act_ha"] * 100, 1)),
        }
    return idx


def main():
    ensure(DEMO_DIR)
    prev = None
    made = []
    for date, start, end, frames, water, ha in FLIGHTS:      # 오래된 날부터
        idx = build(date, start, end, frames, water, ha, prev)
        with open(os.path.join(DEMO_DIR, date + ".json"), "w", encoding="utf-8") as f:
            json.dump(idx, f, ensure_ascii=False, indent=1)
        prev = idx
        made.append(date)
    print("  표본 색인 %d일 — %s" % (len(made), DEMO_DIR))
    for d in made:
        print("    %s" % d)


if __name__ == "__main__":
    main()
