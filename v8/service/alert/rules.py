# -*- coding: utf-8 -*-
"""index/<날짜>.json → alerts/<날짜>.json

규칙은 전부 이 파일에 있다. 임계값을 바꾸려면 여기만 고치고 다시 굽는다
(`python v8/index.py --all`). 화면은 규칙을 모르고 결과만 그린다.

## 등급을 넷으로 나눈 이유

    위험  지금 사람이 움직여야 한다        취수탑 반경 안 심각
    경보  오늘 안에 대응 계획이 필요하다   면적·증가율
    주의  지켜본다                         넓게 퍼졌지만 옅다
    확인  판정을 믿기 전에 볼 것이 있다    물가 편중·겹침 부족·이전 비행 없음

**넷째가 중요하다.** 드론 판정에는 구조적으로 못 믿는 구간이 있다(docs/MAPPING.md 한계).
그것을 경보와 같은 화면에 같은 무게로 띄우지 않으면, 상황실이 오탐 한 번에 전체를
안 믿게 된다. 그래서 "이 판정을 얼마나 믿을지" 도 사건으로 만든다.

## 조류경보제와의 관계

여기서 만드는 것은 **드론 분포 기반 내부 경보**다. 법정 조류경보(관심·경계·조류대발생)는
채수 지점 남조류 세포수 2회 연속 기준이라 이 규칙으로 발령할 수 없다. 실측값 연계가
붙기 전까지 화면은 두 축을 나란히만 두고 섞지 않는다.
"""
from __future__ import annotations

import json
import os

from v8.paths import ALERT_DIR, ensure, index_json

LEVELS = ("확인", "주의", "경보", "위험")

# ── 임계값 — 현직자 검토가 필요한 숫자들 ────────────────────────────
SITE_SEVERE_HA = 0.10      # 감시지점 반경 안 심각 면적
SITE_NEAR_M = 500          # 심각구역이 이만큼까지 접근하면
SEVERE_HA = 3.0            # 전체 심각 면적
ACT_HA = 20.0              # 전체 짙음+심각 면적
SURGE_PCT = 50.0           # 직전 비행 대비 증가율
SURGE_HA = 1.0             # 다만 절대 증가가 이 미만이면 안 울린다 (작은 값의 큰 비율)
SHORE_RATIO = 3.0          # 상위 10% 판정의 물가 편중 배수
COUNT_MIN = 3              # 화소당 겹친 프레임 수 중앙값
COV_MIN = 0.30             # 격자 중 판정이 있는 비율
CROSS_IOU = 0.60           # 두 판정이 짚은 자리가 이보다 덜 겹치면 알린다


def _ev(level, rule, title, detail, target=None, **kw):
    e = {"level": level, "rule": rule, "title": title, "detail": detail}
    if target:
        e["target"] = target
    e.update(kw)
    return e


def evaluate(idx):
    """색인 하나 → 사건 목록 (심각한 것 먼저).

    **주 판정 하나만 본다** (`v8/service/methods.py:PRIMARY`). 두 판정이 갈릴 때 둘 다 울리면
    상황실이 어느 쪽을 따를지 정할 수 없다 — 대신 갈린다는 사실을 "확인" 으로 알린다.
    """
    out = []
    q = idx.get("quality") or {}
    p = idx["methods"][idx["primary"]]

    # ── 감시지점 ────────────────────────────────────────────────
    for s in p.get("sites") or []:
        at = {"lat": s["lat"], "lon": s["lon"], "id": s["id"], "name": s["name"]}
        if (s.get("severe_ha") or 0) >= SITE_SEVERE_HA:
            out.append(_ev("위험", "site_severe", "%s 반경 안 심각구역" % s["name"],
                           "반경 %dm 안에 심각 %.2f ha · 짙음이상 %.2f ha"
                           % (s.get("radius_m", 300), s["severe_ha"], s.get("act_ha") or 0),
                           at, site=s["id"]))
        elif s.get("severe_m") is not None and s["severe_m"] <= SITE_NEAR_M:
            out.append(_ev("경보", "site_near", "%s 앞 %dm 까지 접근" % (s["name"], s["severe_m"]),
                           "심각구역이 감시지점 %dm 거리까지 왔습니다." % s["severe_m"],
                           at, site=s["id"]))
        elif (s.get("act_ha") or 0) > 0:
            out.append(_ev("주의", "site_act", "%s 반경 안 짙음" % s["name"],
                           "반경 %dm 안 짙음이상 %.2f ha (심각 없음)"
                           % (s.get("radius_m", 300), s["act_ha"]), at, site=s["id"]))

    # ── 면적 ────────────────────────────────────────────────────
    if p.get("severe_ha", 0) >= SEVERE_HA:
        out.append(_ev("경보", "severe_area", "심각 %.1f ha" % p["severe_ha"],
                       "수면 %.1f ha 중 심각 %.1f ha (%.1f%%)"
                       % (idx["water_ha"], p["severe_ha"],
                          p["severe_ha"] / max(idx["water_ha"], 1e-6) * 100)))
    if p.get("act_ha", 0) >= ACT_HA:
        out.append(_ev("주의", "act_area", "짙음이상 %.1f ha" % p["act_ha"],
                       "대응 대상 면적이 %.1f ha 입니다 (임계 %.0f ha)." % (p["act_ha"], ACT_HA)))

    # ── 증감 ────────────────────────────────────────────────────
    dl = idx.get("delta")
    if dl and dl.get("act_pct") is not None and dl["act_pct"] >= SURGE_PCT \
            and dl["act_ha"] >= SURGE_HA:
        out.append(_ev("경보", "surge", "%d일 만에 %+.0f%% 증가" % (dl["days"], dl["act_pct"]),
                       "짙음이상 면적 %+.2f ha (직전 비행 %s 대비)" % (dl["act_ha"], idx["prev"])))
    elif not idx.get("prev"):
        out.append(_ev("확인", "no_prev", "이전 비행 없음",
                       "증감을 비교할 직전 비행이 없습니다. 추세 판단은 다음 비행부터."))

    # ── 판정을 믿기 전에 ────────────────────────────────────────
    sr = q.get("shore_ratio")
    if sr is not None and sr >= SHORE_RATIO:
        out.append(_ev("확인", "shore_bias", "물가 편중 %.1f배" % sr,
                       "상위 10%% 판정이 물가 %dm 띠에 %.1f배 몰려 있습니다. 혼합화소 오탐일 수 "
                       "있으니 출동 전 현장 확인을 권합니다. (대응 좌표는 물가 %dm 를 깎고 뽑았습니다)"
                       % (10, sr, 10)))
    if q.get("count_median") is not None and q["count_median"] < COUNT_MIN:
        out.append(_ev("확인", "low_overlap", "겹침 %d장" % q["count_median"],
                       "화소당 겹친 프레임이 적어 판정 산포가 큽니다."))
    c = idx.get("compare")
    if c and (c.get("act") or {}).get("iou") is not None and c["act"]["iou"] < CROSS_IOU:
        A = idx["methods"][c["a"]]["short"]
        B = idx["methods"][c["b"]]["short"]
        out.append(_ev("확인", "cross_method", "두 판정이 갈립니다 (겹침 %.0f%%)"
                       % (c["act"]["iou"] * 100),
                       "%s 와 %s 가 같은 넓이(%.1f·%.1f ha)를 잡았지만 겹치는 곳은 %.1f ha "
                       "뿐입니다. 겹치는 구역부터 나가고, 한쪽만 잡은 곳은 현장에서 "
                       "확인하십시오."
                       % (A, B, c["act"]["a_ha"], c["act"]["b_ha"], c["act"]["both_ha"])))
    if q.get("cov_frac") is not None and q["cov_frac"] < COV_MIN:
        out.append(_ev("확인", "low_cov", "촬영 범위 %.0f%%" % (q["cov_frac"] * 100),
                       "격자 중 판정이 있는 부분이 좁습니다 — 안 찍은 곳은 '없음'이 아닙니다."))

    rank = {l: i for i, l in enumerate(LEVELS)}
    out.sort(key=lambda e: -rank[e["level"]])
    for i, e in enumerate(out, 1):
        e["id"] = "%s-%02d" % (idx["date"], i)
    return out


def top(events):
    rank = {l: i for i, l in enumerate(LEVELS)}
    return max(events, key=lambda e: rank[e["level"]]) if events else None


def run(dates, log=print):
    ensure(ALERT_DIR)
    for d in dates:
        with open(index_json(d), encoding="utf-8") as f:
            idx = json.load(f)
        ev = evaluate(idx)
        with open(os.path.join(ALERT_DIR, d + ".json"), "w", encoding="utf-8") as f:
            json.dump({"date": d, "events": ev}, f, ensure_ascii=False, indent=1)
        t = top(ev)
        log("  %s  사건 %d건%s" % (d, len(ev), (" · 최고 %s: %s" % (t["level"], t["title"])) if t else ""))
