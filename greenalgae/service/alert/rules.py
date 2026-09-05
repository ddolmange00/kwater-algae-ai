# -*- coding: utf-8 -*-
"""index/<날짜>.json → alerts/<날짜>.json

규칙은 전부 이 파일에 있다. 임계값을 바꾸려면 여기만 고치고 다시 굽는다
(`python greenalgae/index.py --all`). 화면은 규칙을 모르고 결과만 그린다.

## 단계를 넷으로 나눈 이유

    3단계  지금 사람이 움직여야 한다        감시구역 반경 안 심각 · 또는 심각이 매우 넓다
    2단계  오늘 안에 대응 계획이 필요하다   면적·증가율·지점 접근
    1단계  지켜본다                         넓게 퍼졌지만 옅다
    확인   판정을 믿기 전에 볼 것이 있다    물가 편중·겹침 부족·이전 비행 없음

이름은 숫자다 (2026-08-27) — 「경보」 화면 안에 「경보」 단계가 또 있으면 겹치고, 「위험」은
등급 「심각」과 나란히 서면 관계를 매번 생각하게 한다. 숫자는 클수록 급하다(재난 대응단계와 같은 방향).
제목에 지점 *이름*은 쓰지 않는다 — 어디인지는 지도·좌표가 말하고, 제목은 **얼마나**만 말한다.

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

from greenalgae.paths import ALERT_DIR, ensure, index_json
from greenalgae.service.index import clusters

LEVELS = ("확인", "1단계", "2단계", "3단계")

# ── 임계값 — 현직자 검토가 필요한 숫자들 ────────────────────────────
SITE_SEVERE_HA = 0.10      # 감시구역 반경 안 심각 면적
SITE_NEAR_M = 500          # 심각구역이 이만큼까지 접근하면
SEVERE_HA_3 = 15.0         # 3단계 — 감시구역이 없어도 이만큼 넓으면 「지금 움직여라」
SEVERE_PCT_3 = 15.0        # 또는 **물 전체**의 이 % (판정 면적이 아니다 — 아래 주석)
SEVERE_HA = 3.0            # 전체 심각 면적
SEVERE_PCT = 3.0           # 또는 판정된 물의 이 % — 촬영 범위가 반이면 합도 반이라, 비율로도 본다
ACT_HA = 20.0              # 전체 짙음+심각 면적
ACT_PCT = 10.0             # 또는 판정된 물의 이 %
HOT_SCORE_2 = 0.8          # 구역 하나의 점수(ha × 짙기^1.5 · zones.py:prioritize) — 2단계
SCUM_SEVERE_HA = 1.0       # 스컴 구역이 이만큼 걷어낼 양이 되면 3단계 (아래 근거)
HOT_SCORE_1 = 0.25         # 1단계. 합이 문턱을 못 넘어도 구역 하나가 짙고 크면 울린다
HOT_MAX = 6                # 구역 카드는 큰 순 이만큼까지 (넘치면 「그 외 N곳」으로 남긴다)


def _scum3(h):
    """이 구역이 **스컴 3단계**인가 — 뜬 것을 이만큼 걷어낼 수 있으면 지금 나간다.

    「모든 스컴 구역」으로 두면 20220831 에 3단계가 10건이 된다 — 열 곳을 동시에
    출동시킬 수는 없으므로 「지금 출동」이 뜻을 잃는다. 걷어낼 양으로 문턱을 둔다.

    실측 (스컴 면적 기준 · 3단계 건수):

        기준        20220812  20220831  20230831  20230904
        전부              5        10         0         3
        ≥ 0.5 ha          3         2         0         3
        ≥ 1.0 ha          2         0         0         3     ← 이것
        ≥ 2.0 ha          1         0         0         2

    20220831 은 스컴이 열 곳이지만 하나하나가 0.14~0.87 ha 로 잘아서 0건이 된다 —
    배를 낼 값이 아니라는 뜻이고, 그 날은 2단계로 남는다.
    """
    return bool(h.get("is_scum")) and (h.get("scum_ha") or 0) >= SCUM_SEVERE_HA


def cluster_k():
    """붙어 있는 구역을 묶는 여유 배수 — 현장이 설정에서 바꾼다 (기본 clusters.DEFAULT_K = 1.0).

    `config/prefs.json` 에 없으면 기본값. 값이 이상하면 기본값 (설정이 깨져도 경보는 돈다).
    """
    try:
        from greenalgae.service.ops import store
        for r in store.load("prefs") or []:
            if r.get("id") == "cluster_k":
                v = float(r.get("v"))
                if clusters.MIN_K <= v <= clusters.MAX_K:
                    return v
    except Exception:
        pass
    return clusters.DEFAULT_K
SURGE_PCT = 50.0           # 직전 비행 대비 증가율
SURGE_HA = 1.0             # 다만 절대 증가가 이 미만이면 안 울린다 (작은 값의 큰 비율)
PREV_MAX_DAYS = 30         # 직전 비행이 이보다 오래됐으면 증감을 견주지 않는다 (1년 전과 비교는 뜻이 없다)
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

    **주 판정 하나만 본다** (`greenalgae/service/methods.py:PRIMARY`). 두 판정이 갈릴 때 둘 다 울리면
    상황실이 어느 쪽을 따를지 정할 수 없다 — 대신 갈린다는 사실을 "확인" 으로 알린다.
    """
    out = []
    q = idx.get("quality") or {}
    p = idx["methods"][idx["primary"]]

    # ── 감시구역 ────────────────────────────────────────────────
    for s in p.get("sites") or []:
        at = {"lat": s["lat"], "lon": s["lon"], "id": s["id"], "name": s["name"]}
        r_m = s.get("radius_m", 300)
        if (s.get("severe_ha") or 0) >= SITE_SEVERE_HA:
            out.append(_ev("3단계", "site_severe", "심각 %.2f ha · 감시구역 %d m 안" % (s["severe_ha"], r_m),
                           "짙음이상 %.2f ha · 기준 %.2f ha" % (s.get("act_ha") or 0, SITE_SEVERE_HA),
                           at, site=s["id"]))
        elif s.get("severe_m") is not None and s["severe_m"] <= SITE_NEAR_M:
            out.append(_ev("2단계", "site_near", "심각 구역 · 감시구역까지 %d m" % s["severe_m"],
                           "기준 %d m" % SITE_NEAR_M, at, site=s["id"]))
        elif (s.get("act_ha") or 0) > 0:
            out.append(_ev("1단계", "site_act", "짙음이상 %.2f ha · 감시구역 %d m 안" % (s["act_ha"], r_m),
                           "심각 없음", at, site=s["id"]))

    # ── 덩어리 — 합이 문턱을 못 넘어도 짙고 큰 덩어리 하나면 울린다 ──
    # 점수는 zones.py:prioritize 의 ha × t (t = 덩어리 중앙값을 눈금 0~1 로). 팀원 우선순위와 한 자.
    # 옛 색인(score 없음)은 건너뛴다 — 다시 구우면 생긴다.
    # 붙어 있는 구역은 **한 건으로** 알린다 — 같은 자리를 여러 번 알리면 상황실이
    # 몇 곳인지 못 센다. 낱개는 그대로다 (clusters.merge 머리말).
    hots = [h for h in (p.get("hotspots") or []) if h.get("score") is not None]
    hots = clusters.merge(hots, cluster_k())
    # 카드를 고르는 순서는 **번호와 같아야** 한다. 점수순으로 자르면 스컴 3위가 잘리고
    # 비스컴 5·6위가 남아, 지도에는 3번이 있는데 경보에는 없는 일이 생긴다.
    hots.sort(key=lambda h: h.get("priority") or 999)
    # 스컴은 점수가 낮아도 들어온다 — 걷어낼 양이 있으면 그 자체로 출동이다.
    over = [h for h in hots if h["score"] >= HOT_SCORE_1 or _scum3(h)]
    for h in over[:HOT_MAX]:
        lv = "3단계" if _scum3(h) else ("2단계" if h["score"] >= HOT_SCORE_2 else "1단계")
        gname = "심각" if h.get("grade", 0) >= 4 else "짙음"
        n = h.get("n_zone") or 1
        # 번호는 **뱃지가 말한다** (`no`) — 제목에 또 쓰면 「1번 1번」이 된다.
        # 스컴이면 제목에서 먼저 말한다 (걷어내는 일이라 장비가 다르다).
        pr = h.get("priority")
        kind = "스컴 " if h.get("is_scum") else ""
        title = kind + (("%s 구역 %d곳 묶음 %.1f ha" % (gname, n, h["ha"])) if n > 1
                        else ("%s 구역 %.1f ha" % (gname, h["ha"])))
        out.append(_ev(lv, "hot_score", title,
                       "짙기 %.2f · 점수 %.1f · 기준 %s%s%s"
                       % (h.get("intensity", 0), h["score"],
                          ("걷어낼 %.0f ha" % SCUM_SEVERE_HA) if lv == "3단계"
                          else ("%.2f" % (HOT_SCORE_2 if lv == "2단계" else HOT_SCORE_1)),
                          (" · 수면 집적 %.1f ha" % h["scum_ha"]) if h.get("scum_ha") else "",
                          " · " + ", ".join(h["members"]) if n > 1 else ""),
                       {"lat": h["lat"], "lon": h["lon"], "id": h["id"]},
                       hotspot=h["id"], no=pr, scum=bool(h.get("is_scum")),
                       zones=n))

    # 잘린 구역은 **잘렸다고 말한다.** 화면에 흔적이 없으면 상황실은 목록이 전부인
    # 줄 안다 — 20220831 실측: 눈금을 넘은 구역 5곳 중 3곳만 카드였다.
    rest = over[HOT_MAX:]
    if rest:
        # 남은 것 중 **가장 높은 급**으로 매긴다. 1단계로 고정하면 2단계급 구역이
        # 섞여 있을 때 과소평가가 된다 (20230904 실측: 남은 6곳에 점수 2.3 짜리가 있다).
        lv = "2단계" if rest[0]["score"] >= HOT_SCORE_2 else "1단계"
        out.append(_ev(lv, "hot_rest", "그 외 %d곳" % len(rest),
                       "합 %.1f ha · 가장 큰 것 %.1f ha(점수 %.1f) · 카드는 큰 순 %d개까지"
                       % (sum(h["ha"] for h in rest), rest[0]["ha"], rest[0]["score"], HOT_MAX),
                       {"lat": rest[0]["lat"], "lon": rest[0]["lon"], "id": rest[0]["id"]},
                       hotspot=rest[0]["id"]))

    # ── 면적 — 절대값 또는 판정된 물의 비율 (촬영 범위 보정) ──────────
    judged = float(p.get("judged_ha") or idx.get("water_ha") or 0) or 1e-6
    sev, act = p.get("severe_ha", 0), p.get("act_ha", 0)
    # 3단계 — 감시구역이 아직 없어도 「이 정도면 지금 움직여야 한다」를 낼 수 있어야 한다.
    #
    # ⚠ 분모가 **물 전체**다. 위의 2단계는 판정된 물(judged)로 나누는데, 판정 범위가
    #   좁은 날은 그 분모가 작아 비율이 튄다 — 20220812 실측: 판정 7.6 ha 중 심각 4.9 ha
    #   라 64 % 가 되어, judged 로 재면 3단계가 잘못 울린다. 물 전체(70.4 ha)로 재면
    #   7.0 % 로 제자리다.
    #
    # 4일 실측 (2026-09-04) — 20230904 만 넘는다:
    #   20230904  심각 24.9 ha · 물의 21.9 %      ← 3단계
    #   20220812   4.9 ha ·  7.0 %   20220831  4.3 ha · 5.5 %   20230831  0.9 ha · 0.8 %
    water = float(idx.get("water_ha") or 0) or 1e-6
    if sev >= SEVERE_HA_3 or sev / water * 100 >= SEVERE_PCT_3:
        # 「지금 출동」이라면 **어디로** 가는지 같이 줘야 한다. 이 규칙은 물 전체를
        # 재는 것이라 제 자리가 없으므로, 그날 가장 진한 구역을 목적지로 빌린다
        # (심각 등급 우선, 없으면 점수 1위). 화면의 「지도」 단추가 그리로 간다.
        go = next((h for h in hots if h.get("grade", 0) >= 4), None) or (hots[0] if hots else None)
        gno = go.get("priority") if go else None
        # 카드가 두 줄에서 잘리므로 **갈 곳이 먼저**다. 기준은 맨 뒤 — 잘려도 된다.
        head = ("가장 진한 곳 %s%.1f ha · " % (("%d번 " % gno) if gno else "", go["ha"])) if go else ""
        kw = {"hotspot": go["id"], "no": gno} if go else {}
        out.append(_ev("3단계", "severe_wide", "심각 %.1f ha" % sev,
                       "%s물 전체의 %.1f %% · 기준 %.0f ha 또는 %.0f %%"
                       % (head, sev / water * 100, SEVERE_HA_3, SEVERE_PCT_3),
                       {"lat": go["lat"], "lon": go["lon"], "id": go["id"]} if go else None,
                       **kw))
    if sev >= SEVERE_HA or sev / judged * 100 >= SEVERE_PCT:
        out.append(_ev("2단계", "severe_area", "심각 %.1f ha" % sev,
                       "판정된 물의 %.1f %% · 기준 %.0f ha 또는 %.0f %%"
                       % (sev / judged * 100, SEVERE_HA, SEVERE_PCT)))
    if act >= ACT_HA or act / judged * 100 >= ACT_PCT:
        out.append(_ev("1단계", "act_area", "짙음이상 %.1f ha" % act,
                       "판정된 물의 %.1f %% · 기준 %.0f ha 또는 %.0f %%"
                       % (act / judged * 100, ACT_HA, ACT_PCT)))

    # ── 증감 ────────────────────────────────────────────────────
    dl = idx.get("delta")
    if dl and dl.get("days") is not None and dl["days"] > PREV_MAX_DAYS:
        out.append(_ev("확인", "old_prev", "직전 비행 %d일 전" % dl["days"],
                       "%s · %d일 넘어 증감을 견주지 않음" % (idx.get("prev"), PREV_MAX_DAYS)))
    elif dl and dl.get("act_ha") is not None and dl["act_ha"] >= SURGE_HA \
            and (dl.get("act_pct") is None or dl["act_pct"] >= SURGE_PCT):
        # act_pct 가 None 이면 직전이 사실상 0 — 0 에서 시작한 급증도 급증이다
        out.append(_ev("2단계", "surge",
                       ("%d일 만에 %+.0f %%" % (dl["days"], dl["act_pct"])) if dl.get("act_pct") is not None
                       else "%d일 만에 0 → %.1f ha" % (dl["days"], p.get("act_ha", 0)),
                       "짙음이상 %+.1f ha · 직전 비행 %s · 기준 +%.0f %% 및 +%.0f ha"
                       % (dl["act_ha"], idx["prev"], SURGE_PCT, SURGE_HA)))
    elif not idx.get("prev"):
        out.append(_ev("확인", "no_prev", "이전 비행 없음",
                       "비교할 직전 비행 없음 · 추세 판단은 다음 비행부터"))

    # ── 판정을 믿기 전에 ────────────────────────────────────────
    sr = q.get("shore_ratio")
    if sr is not None and sr >= SHORE_RATIO:
        out.append(_ev("확인", "shore_bias", "물가 편중 %.1f배" % sr,
                       "상위 10%% 판정의 물가 %dm 이내 편중 %.1f배 · 혼합화소 오탐 가능 · "
                       "출동 전 현장 확인 권장 (대응 좌표는 물가 %dm 제외 기준)"
                       % (10, sr, 10)))
    if q.get("count_median") is not None and q["count_median"] < COUNT_MIN:
        out.append(_ev("확인", "low_overlap", "겹침 %d장" % q["count_median"],
                       "화소당 중첩 프레임 부족 · 판정 산포 큼"))
    c = idx.get("compare")
    if c and (c.get("act") or {}).get("iou") is not None and c["act"]["iou"] < CROSS_IOU:
        A = idx["methods"][c["a"]]["short"]
        B = idx["methods"][c["b"]]["short"]
        out.append(_ev("확인", "cross_method", "판정 방법 간 불일치 (겹침 %.0f%%)"
                       % (c["act"]["iou"] * 100),
                       "%s·%s 판정 면적 %.1f·%.1f ha, 중첩 %.1f ha · "
                       "중첩 구역 우선 대응 · 단독 판정 구역은 현장 확인"
                       % (A, B, c["act"]["a_ha"], c["act"]["b_ha"], c["act"]["both_ha"])))
    if q.get("cov_frac") is not None and q["cov_frac"] < COV_MIN:
        out.append(_ev("확인", "low_cov", "촬영 범위 %.0f%%" % (q["cov_frac"] * 100),
                       "판정 범위 협소 · 미촬영 구역은 녹조 없음이 아님"))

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
