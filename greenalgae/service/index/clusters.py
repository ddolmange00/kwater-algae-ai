# -*- coding: utf-8 -*-
"""붙어 있는 구역을 한 덩이로 — 경보와 출동 지시를 묶는다.

## 왜

봉우리 씨앗이 큰 덩어리를 잘게 쪼갠다(`zones.hotspots`). 배가 갈 **좌표**로는 그게
맞지만, 상황실이 읽는 **경보**로는 같은 자리를 여러 번 알리는 셈이 된다.

    20230904  구역 12곳 → 2단계 카드 6장 + 「그 외 6곳」

그래서 구역 목록은 그대로 두고, **가까운 것끼리 묶어** 경보와 출동 지시를 한 건으로
만든다. 좌표는 덩이 안에서 가장 진한 구역의 것을 쓴다 — 배가 먼저 댈 자리다.

## 얼마나 가까우면 한 덩이인가

두 구역의 **원이 겹치면** 묶는다. 원은 「같은 면적의 원」을 중심에 그린 것이라
실체가 아니므로, 여유 배수 `k` 를 둔다.

    거리 < k × (반경₁ + 반경₂)

실측 (2026-09-05 · 4일):

    k        20220831   20230831   20230904
    1.0      12덩이      6덩이      7덩이     ← 기본값 (원이 실제로 겹칠 때만 · 2026-09-05 되돌림)
    1.3      10덩이      5덩이      4덩이
    1.6       7덩이      4덩이      1덩이     ← 20230904 가 39.9 ha 한 덩이로 무너진다
    2.0       6덩이      4덩이      1덩이

`k` 가 커지면 큰 구역일수록 여유도 커져서, 반경이 80~126 m 이던 20230904 는 1.6 에서
전부 이어져 **쪼개기 전으로 되돌아간다.** 1.3 이 그 직전이다. 다만 날마다 성격이
달라 현장이 바꿀 수 있어야 하므로 설정에서 조절한다(`web/api/pipeline.py:settings`).
"""
from __future__ import annotations

from . import zones

DEFAULT_K = 1.0        # 원이 실제로 겹칠 때만 묶는다 (2026-09-05 · 아래 표에서 되돌림)
MIN_K, MAX_K = 0.0, 2.5    # 0 = 묶지 않음 (구역 하나가 곧 한 건)


def group(hots, k=DEFAULT_K):
    """[구역] → [[색인…]] — 붙어 있는 것끼리 묶은 덩이 목록 (합 면적 큰 순)."""
    n = len(hots)
    if n == 0:
        return []
    par = list(range(n))

    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    # 스컴과 스컴이 아닌 구역은 **섞지 않는다.** 뜬 것은 걷어내고 풀린 것은 지켜보므로
    # 배와 장비가 다르다 — 한 건으로 묶으면 어느 쪽 장비를 보낼지 정할 수가 없다.
    # 안 잰 날(None)은 서로 같은 값이라 예전처럼 묶인다.
    kind = [h.get("is_scum") for h in hots]
    for i in range(n):
        ui, ri = hots[i].get("utm"), hots[i].get("radius_m") or 0
        if not ui:
            continue
        for j in range(i + 1, n):
            if kind[i] != kind[j]:
                continue
            uj, rj = hots[j].get("utm"), hots[j].get("radius_m") or 0
            if not uj:
                continue
            dx, dy = ui[0] - uj[0], ui[1] - uj[1]
            if (dx * dx + dy * dy) ** 0.5 < k * (ri + rj):
                a, b = find(i), find(j)
                if a != b:
                    par[a] = b

    g = {}
    for i in range(n):
        g.setdefault(find(i), []).append(i)
    out = list(g.values())
    out.sort(key=lambda c: -sum(hots[i].get("ha") or 0 for i in c))
    return out


def merge(hots, k=DEFAULT_K):
    """[구역] → [덩이] — 경보·출동 지시가 먹는 목록.

    낱개(구역 하나짜리 덩이)는 **그 구역을 그대로** 돌려준다 (id·좌표가 안 바뀐다).
    둘 이상이면 새 항목을 만든다:

        id        C1, C2 … (합 면적 큰 순)
        lat·lon   덩이 안에서 **점수가 가장 높은** 구역의 좌표 — 먼저 댈 자리
                  (지도의 번호는 여기가 아니라 span 중앙에 놓는다)
        radius_m  구역들을 **감싸는** 반경 (면적에서 뽑지 않는다 — 아래)
        span_lat·span_lon  감싸는 원의 중심 · 그리는 쪽이 쓴다 (출동 좌표와 다르다)
        ha        합 · scum_ha 합 · grade 최댓값
        score     합 면적 × 짙기(면적 가중 평균) — zones.prioritize 와 같은 자
        members   묶인 구역 id 들
    """
    out = []
    for rank, c in enumerate(group(hots, k), 1):
        if len(c) == 1:
            h = dict(hots[c[0]])
            h["members"] = [h.get("id")]
            h["n_zone"] = 1
            out.append(h)
            continue
        ms = [hots[i] for i in c]
        lead = max(ms, key=lambda h: (h.get("score") or 0, h.get("ha") or 0))
        ha = sum(h.get("ha") or 0 for h in ms)
        # 덩이를 **감싸는** 원 — 합친 면적에서 반경을 뽑으면 퍼진 범위를 못 덮는다
        # (20230904 C1: 면적 반경 284 m 인데 여덟 구역이 1 km 넘게 늘어서 있다).
        # 그리는 원은 이것을 쓰고, 출동 좌표는 lead 를 그대로 쓴다.
        import math
        clat = sum(h["lat"] for h in ms) / len(ms)
        clon = sum(h["lon"] for h in ms) / len(ms)
        kx = 111320.0 * math.cos(math.radians(clat))
        span = 0.0
        for h in ms:
            dy = (h["lat"] - clat) * 110540.0
            dx = (h["lon"] - clon) * kx
            span = max(span, math.hypot(dx, dy) + (h.get("radius_m") or 0))
        inten = (sum((h.get("intensity") or 0) * (h.get("ha") or 0) for h in ms) / ha) if ha else 0.0
        sc = [h.get("scum_ha") for h in ms]
        scum_ha = None if all(v is None for v in sc) else sum(v or 0 for v in sc)
        out.append({
            "id": "C%d" % rank,
            "lat": lead["lat"], "lon": lead["lon"], "utm": lead.get("utm"),
            "ha": round(ha, 2),
            "inner_ha": round(sum(h.get("inner_ha") or 0 for h in ms), 2),
            "radius_m": int(round(span)) or int(round((ha * 10000.0 / 3.141592653589793) ** 0.5)),
            "area_radius_m": int(round((ha * 10000.0 / 3.141592653589793) ** 0.5)),
            "span_lat": round(clat, 6), "span_lon": round(clon, 6),
            "grade": max((h.get("grade") or 0) for h in ms),
            "intensity": round(inten, 3),
            "score": round(ha * (inten ** zones.INTENSITY_POW), 3),
            "value": lead.get("value"),
            "count_median": min((h.get("count_median") or 0) for h in ms),
            "shore_only": all(h.get("shore_only") for h in ms),
            "scum_ha": None if scum_ha is None else round(scum_ha, 2),
            "scum_share": None if (scum_ha is None or not ha) else round(scum_ha / ha, 3),
            "is_scum": None if scum_ha is None else bool(scum_ha / ha >= 0.40 if ha else False),
            "members": [h.get("id") for h in ms],
            "n_zone": len(ms),
            "lead": lead.get("id"),
        })
    # 스컴 먼저, 그 다음 점수 — 원본 구역과 같은 규칙이다 (zones.prioritize 머리말)
    out.sort(key=lambda h: (0 if h.get("is_scum") else 1, -(h.get("score") or 0)))
    for i, h in enumerate(out, 1):
        h["priority"] = i
    return out
