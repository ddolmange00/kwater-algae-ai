# -*- coding: utf-8 -*-
"""어디로 사람을 보낼 것인가 — 핫스팟과 감시구역.

구역을 미리 그어 두지 않았다. 대청호 회남수역의 공식 구역 경계를 아직 못 받았고,
없는 경계를 지어내면 그 위에 쌓는 면적·경보가 전부 지어낸 값이 된다.
대신 **판정에서 직접 뽑는다.**

    핫스팟   짙음(등급 3) 이상을 **봉우리별로** 나눈 구역 → 하나가 출동 지시 하나
    감시구역 취수탑처럼 "여기 오면 안 되는 곳" → 거리와 반경 안 상태

구역 경계 자료가 들어오면 여기에 `zone_stats()` 를 더하면 된다 — 부르는 쪽(build.py)은
목록만 받아 쓴다.
"""
from __future__ import annotations

import numpy as np

from .. import grade
from . import raster

MIN_HA = 0.05          # 이보다 작은 덩어리는 지시로 안 만든다 (배 한 척 나갈 값이 아니다)
SHORE_MIN_HA = 0.30    # 물가를 깎으면 사라지지만 이만큼 크면 받는다 (hotspots 머리말)
TOP_N = 12
SEED_SEP_M = 120.0    # 봉우리 씨앗 최소 간격 (hotspots 머리말) — 넓히면 덩어리가 커진다
SCUM_HOT_SHARE = 0.40  # 구역 면적의 이만큼이 수면 집적이면 「스컴 구역」 (hotspots 머리말)
INTENSITY_POW = 1.5    # 점수 = ha × 짙기^이것 (prioritize 머리말 · 1.0 이면 옛 식)
NEAR_M = 800.0         # 감시구역에서 이 안쪽의 심각구역까지는 거리를 재서 알린다


def _stat(v):
    return {"p50": round(float(np.median(v)), 4),
            "p90": round(float(np.percentile(v, 90)), 4),
            "max": round(float(v.max()), 4)}


# ── 핫스팟 ───────────────────────────────────────────────────────────
def _split_by_peaks(d, g, sep_m):
    """짙음 영역을 **봉우리별로** 나눈다. 씨앗이 없으면 (0, 연결 성분) 으로 물러선다.

    반환 (씨앗수, 라벨). 라벨 0 은 배경.
    """
    from scipy import ndimage

    ok = d["water"] & np.isfinite(d["val"])
    act = (g >= grade.ACT) & ok
    if not act.any():
        return 0, np.zeros(act.shape, np.int32)
    cc, n_cc = ndimage.label(act, structure=np.ones((3, 3), np.uint8))
    if n_cc == 0:
        return 0, cc.astype(np.int32)

    sev = (g >= grade.SEVERE) & ok
    if not sev.any():
        return 0, cc.astype(np.int32)          # 심각이 없는 날은 나눌 봉우리가 없다

    res = d["res"]
    v = np.where(ok, np.nan_to_num(d["val"], nan=-9.0), -9.0)
    sm = ndimage.gaussian_filter(v, sigma=max(2.0, 5.0 / res))
    k = max(3, int(round(sep_m / res)) | 1)               # 홀수 창
    peak = (sm >= ndimage.maximum_filter(sm, size=k) - 1e-9) & sev
    seed, n_seed = ndimage.label(peak, structure=np.ones((3, 3), np.uint8))
    if n_seed == 0:
        return 0, cc.astype(np.int32)

    # 가장 가까운 씨앗에 나눠 준다. 다만 **연결 성분을 넘어 합치지는 않는다** —
    # 호수 반대편의 티끌이 먼 씨앗에 붙어 면적과 좌표를 끌고 가면 안 된다.
    idx = ndimage.distance_transform_edt(seed == 0, return_distances=False,
                                         return_indices=True)
    part = seed[tuple(idx)]
    pair = np.where(act, cc.astype(np.int64) * (n_seed + 1) + part, 0)
    uniq, lab = np.unique(pair, return_inverse=True)
    lab = lab.reshape(pair.shape).astype(np.int32)
    if uniq[0] == 0:
        lab[pair == 0] = 0                                # 배경은 0 을 지킨다
    else:
        lab += 1
        lab[pair == 0] = 0
    return int(n_seed), lab


def hotspots(d, g, water_op, min_ha=MIN_HA, shore_min_ha=SHORE_MIN_HA, sep_m=SEED_SEP_M,
             scum=None, scum_share=SCUM_HOT_SHARE):
    """짙음 이상을 **봉우리별로** 나눈 구역 → 점수 큰 순 상위 TOP_N.

    ## 왜 연결 성분이 아닌가

    2026-09-05 이전에는 「짙음 이상이 붙어 있으면 한 덩어리」(8-이웃 연결 성분)였다.
    그러면 넓게 퍼진 날과 물가에 길게 붙은 날이 **통째로 한 곳**이 된다:

        20230904  8곳 · 최대 46.1 ha   ← 46 ha 원 하나가 빨강 지대를 다 먹는다
        20220831  9곳 · 최대  4.1 ha   ← 긴 물가 띠가 원 하나

    출동 지시로는 못 쓴다. 「46 ha 에 가라」는 좌표가 아니다. 사람이 배를 대는 것은
    덩어리의 무게중심이 아니라 **가장 진한 자리**다. 그래서 봉우리를 씨앗으로 잡는다.

        ① 지수를 살짝 흐리고 국소 최대를 찾되 최소 간격 `sep_m`(기본 120 m)
        ② 씨앗은 **심각 이상**인 곳에서만 인정한다 (짙음 봉우리까지 세면 잘게 부서진다)
        ③ 짙음 영역을 가장 가까운 씨앗에 나눠 준다 — 단 연결 성분은 넘지 않는다

    심각이 하나도 없는 날은 ②에서 씨앗이 안 나오므로 예전처럼 연결 성분으로 물러선다.

        20230904  12곳 · 최대  5.1 ha
        20220831  10곳 · 최대  1.7 ha
        20230831   4곳 · 최대  2.7 ha   (자잘한 것이 오히려 정리된다)

    간격을 200 m 로 넓히면 20220831 이 10곳 → 7곳으로 줄어든다. 넓힐수록 덩어리가
    커지므로, 「배 한 척이 한 번에 훑는 폭」이 바뀌면 `SEED_SEP_M` 을 고친다.

    ## 물가를 깎되, 큰 것은 버리지 않는다

    출동 좌표는 물가를 깎은 마스크(`water_op`)에서 뽑는다 — 물가 혼합화소 오탐으로
    헛출동시키는 비용이 크기 때문이다(`grade.SHORE_M`). 그런데 **깎고 나서 아무것도
    안 남는 덩어리를 통째로 버리면** 문제가 생긴다:

        20220812  대응 대상 4.79 ha 인데 핫스팟 0곳

    스컴이 물가를 따라 길게 붙은 날이 그렇다. 화면에는 빨갛게 4.79 ha 가 떠 있는데
    「어디부터 갈까」 목록은 비어 있다 — 상황실이 가장 못 믿는 그림이다.

    그래서 두 갈래로 받는다:

        깎고도 min_ha 남는다        → 보통 대응 대상. 좌표는 **깎은 안쪽**에서
        깎으면 사라지지만 크다      → shore_min_ha 이상이면 받되 `shore_only` 로 표시
                                       (물가 띠에 걸쳐 있다는 뜻 — 나가기 전에 눈으로 본다)

    작고 물가에만 있는 것은 여전히 버린다. 그것이 오탐일 확률이 가장 높고, 배 한 척
    나갈 값도 아니다 — 대신 그런 것은 `suspects()` 가 따로 짚는다.

    ## 스컴 구역 — 같은 ha 라도 대응이 다르다

    `scum` (수면 집적 마스크 · `greenalgae/scum/detect.find`)을 주면 구역마다 겹침을
    재서 `scum_ha` · `scum_share` · `is_scum` 을 단다. **뜬 것과 풀린 것은 같은 면적
    이어도 대응이 다르다** — 뜬 것은 걷어내고, 풀린 것은 지켜본다.

    문턱 0.40 은 실측으로 잡았다 (5일 · 구역 37곳). 겹침 분포가 p25 24 % · p50 43 % ·
    p75 89 % 로 넓게 퍼져 있고, 날짜 성격이 갈린다:

        20220812   7곳 모두 90~99 %     녹조가 곧 스컴이던 날
        20220831  1.3 % ~ 99.4 %        섞인 날 — 여기서 문턱이 일한다
        20230831  3 % ~ 39 %            뜨지 않은 날
        20230904  6 % ~ 88 %            대부분 20~50 % 구간

    10 % 로 낮추면 37곳 중 31곳(84 %)이 스컴이 되어 표시가 뜻을 잃는다. 40 % 면
    20곳(54 %)이라 반쯤 갈린다. 20230904 는 문턱에 특히 민감하다 (30 % → 9곳 ·
    40 % → 4곳 · 50 % → 2곳).

    `scum` 을 안 주면 세 필드는 **None** 이다 — 안 잰 날에 `false` 를 적으면
    「스컴이 아니었다」로 읽힌다.
    """
    n_seed, lab = _split_by_peaks(d, g, sep_m)
    if not lab.any():
        return []

    px_ha = d["res"] ** 2 / 10000.0
    min_px = int(round(min_ha / px_ha))
    shore_min_px = int(round(shore_min_ha / px_ha))
    sizes = np.bincount(lab.ravel())

    cand = []
    for i in np.argsort(sizes)[::-1]:
        if i == 0 or sizes[i] < min(min_px, shore_min_px):
            continue
        sel = lab == i
        inner = sel & water_op
        inner_px = int(inner.sum())
        if inner_px >= min_px:
            cand.append((i, sel, inner, False))
        elif sizes[i] >= shore_min_px:
            cand.append((i, sel, inner, True))   # 물가에 걸쳤지만 크다

    out = []
    for rank, (i, sel, inner, shore_only) in enumerate(cand, 1):
        pick = inner if inner.any() else sel
        rows, cols = np.nonzero(pick)
        r0, c0 = _core_point(d, pick)
        e, nn = raster.to_utm(d, [c0, cols.mean()], [r0, rows.mean()])
        lon, lat = raster.to_lonlat(d, e, nn)
        ha = raster.px_area_ha(d, int(sel.sum()))
        out.append({
            "id": "H%d" % rank,
            "lat": round(float(lat[0]), 6), "lon": round(float(lon[0]), 6),
            "ha": round(ha, 2),
            "inner_ha": round(raster.px_area_ha(d, int(inner.sum())), 2),
            "shore_only": bool(shore_only),
            "seeded": bool(n_seed),
            "scum_ha": None, "scum_share": None, "is_scum": None,
            "radius_m": int(round((ha * 10000.0 / np.pi) ** 0.5)),
            "grade": int(g[sel].max()),
            "value": _stat(d["val"][sel]),
            "count_median": int(np.median(d["count"][sel])),
            "std_median": round(float(np.median(d["std"][sel])), 4),
            "utm": [round(float(e[0]), 1), round(float(nn[0]), 1)],
        })
        if scum is not None:
            npx = int(sel.sum())
            sh = float((sel & scum).sum()) / max(npx, 1)
            out[-1].update({"scum_ha": round(raster.px_area_ha(d, int((sel & scum).sum())), 2),
                            "scum_share": round(sh, 3),
                            "is_scum": bool(sh >= scum_share)})

    # **점수로** 자른다 (2026-09-06). 예전에는 면적 큰 순 TOP_N 에서 훑기를 멈춘 뒤
    # 점수를 매겼다 — 20230904 실측: 후보 19곳 중 7곳(7.0 ha)이 빠졌고 그중 2곳은 남은
    # 것보다 점수가 높았다. 잘린 것은 어디에도 안 남았다(suspects 는 0.30 ha 미만 물가만
    # 본다). 이제 후보 전부에 점수를 매기고 상위 TOP_N 을 남기며, 나머지는 합계로 남긴다.
    for s in out:
        score(s, d["method"])
    # **자르는 기준을 순위 기준과 같게** 둔다 (2026-09-06). 점수만으로 자르면 점수가 낮은
    # 스컴 구역이 밖으로 밀리는데, prioritize 는 스컴을 맨 앞 층에 둔다 — 목록에 넣었으면
    # 1~2 순위가 됐을 구역이 아예 없던 일이 된다. 실측: 20230904 H18(0.56 ha) · H20(0.27) ·
    # 20220831 H13(0.21) 이 그렇게 사라졌다. 층을 먼저, 층 안에서 점수로.
    out.sort(key=lambda s: (0 if s.get("is_scum") else 1, -s["score"]))
    rest = out[TOP_N:]
    more = {"n": len(rest), "ha": round(sum(s["ha"] for s in rest), 2),
            "score_max": (max(s["score"] for s in rest) if rest else 0.0)}
    return out[:TOP_N], more


# ── 감시구역 ─────────────────────────────────────────────────────────
def sites(d, g, rows):
    """지점별 반경 안 상태 + 심각구역까지의 거리."""
    if not rows:
        return []
    se, sn = raster.from_lonlat(d, [r["lon"] for r in rows], [r["lat"] for r in rows])

    sev = (g >= grade.SEVERE) & d["water"]
    sr, sc = np.nonzero(sev)
    if sr.size > 60000:                       # 거리 최소값만 필요하므로 솎아도 된다
        k = np.linspace(0, sr.size - 1, 60000).astype(int)
        sr, sc = sr[k], sc[k]
    if sr.size:
        se2, sn2 = raster.to_utm(d, sc, sr)

    ys, xs = np.mgrid[0:d["shape"][0], 0:d["shape"][1]]
    pe, pn = raster.to_utm(d, xs, ys)

    out = []
    for r, e0, n0 in zip(rows, se, sn):
        rad = float(r.get("radius_m", 300))
        near = ((pe - e0) ** 2 + (pn - n0) ** 2) <= rad * rad
        m = near & d["water"]
        item = dict(r)
        # 반경 안 **수면**은 물 밴드가 정한다. 판정 영역(`water`)으로 세면 AI 처럼
        # 녹조가 아닌 물에 값을 안 주는 판정에서 "반경 안 수면"이 녹조 면적이 된다.
        item["water_ha"] = round(raster.px_area_ha(d, (near & d["wet"]).sum()), 2)
        if m.sum() >= 50:
            v = d["val"][m]
            item["value"] = _stat(v)
            item["grade"] = int(grade.classify(np.percentile(v, 90), d["method"]))
            item["act_ha"] = round(raster.px_area_ha(d, (m & (g >= grade.ACT)).sum()), 2)
            item["severe_ha"] = round(raster.px_area_ha(d, (m & (g >= grade.SEVERE)).sum()), 2)
        else:
            item["grade"] = None                # 반경 안에 물이 없다 = 판정할 것이 없다
            item["act_ha"] = item["severe_ha"] = 0.0
        if sr.size:
            dist = float(np.sqrt(((se2 - e0) ** 2 + (sn2 - n0) ** 2).min()))
            item["severe_m"] = int(round(dist)) if dist <= NEAR_M else None
        else:
            item["severe_m"] = None
        out.append(item)
    return out


def _core_point(d, sel):
    """덩어리의 **한복판** 화소 (row, col).

    예전에는 「가장 짙은 화소」를 썼는데, 후처리가 심는 값이 상수(0.40)라 스컴
    덩어리는 전체가 최댓값으로 평평하다. `argmax` 는 그런 평지에서 **처음 만난
    화소**를 집으므로 말풍선이 늘 덩어리의 왼쪽 위 가장자리에 붙었다.

    그래서 두 단계로 고른다:

        ① 짙은 속살   그 덩어리 상위 20% 값만 남긴다 (옅은 꼬리를 떨어낸다)
        ② 가장 깊은 곳 거리변환의 최댓값 — 그 속살에서 **테두리에서 가장 먼** 화소

    ②가 핵심이다. 무게중심은 덩어리가 초승달이나 도넛이면 **바깥으로 나간다** —
    배를 댈 곳이 아니게 된다. 거리변환의 최댓값은 언제나 덩어리 **안**이면서
    한복판이라, 눈으로 봐도 가운데에 붙고 좌표로도 안전하다.
    """
    from scipy import ndimage

    v = d["val"]
    vals = v[sel]
    core = sel
    if vals.size >= 20:
        thr = float(np.percentile(vals[np.isfinite(vals)], 80))
        hi = sel & np.isfinite(v) & (v >= thr)
        # 속살이 흩어져 몇 점만 남으면 원래 덩어리로 물러선다 (한복판이 뜻을 잃는다)
        if hi.sum() >= max(9, int(sel.sum() * 0.05)):
            core = hi
    dt = ndimage.distance_transform_edt(core)
    k = int(np.argmax(dt))
    return int(k // core.shape[1]), int(k % core.shape[1])


# ── 인원 투입 우선순위 ───────────────────────────────────────────────
def score(s, method):
    """구역 하나의 짙기 t 와 점수 ha × t^INTENSITY_POW 를 매긴다 (prioritize 머리말). 점수를 돌려준다."""
    sc = grade.SCALES.get(method) or {}
    lo, hi = sc.get("range", (0.0, 1.0))
    span = float(hi - lo) or 1.0
    med = (s.get("value") or {}).get("p50")
    t = 0.5 if med is None else min(1.0, max(0.0, (float(med) - lo) / span))
    s["intensity"] = round(t, 3)
    s["score"] = round(float(s.get("ha") or 0.0) * (t ** INTENSITY_POW), 3)
    return s["score"]


def prioritize(spots, method):
    """핫스팟에 **우선순위**를 매긴다 — 짙음 정도와 면적을 같이 본다.

    둘 중 하나만 보면 갈린다. 면적만 보면 넓고 옅은 물이 1순위가 되어 배가 헛나가고,
    짙기만 보면 **한 뼘짜리 짙은 점이 1순위**가 되어 인원을 못 채운다. 상황실이 정하는
    것은 「어디에 사람을 먼저 넣나」이므로 걷어낼 양(면적)에 짙기를 가중한다.

        짙기 t   그 덩어리 **중앙값(p50)** 을 고정 눈금 구간에서 0~1 로
        점수     ha × t^1.5      — 짙기로 가중한 면적 (INTENSITY_POW)
        정렬     **스컴 먼저**, 그 다음 점수

    ## 왜 짙기에 1.5 승을 씌우나 (2026-09-05)

    t 가 0.5~1.0 좁은 구간에 몰려 있어, 선형(t^1)이면 짙기가 순위를 최대 2배밖에
    못 흔든다. 면적은 그 날 2.5~9.3 ha 로 3.7배가 벌어지므로 **사실상 면적이 정한다.**
    1.5 승이면 지렛대가 2.8배가 되어 면적과 엇비슷해진다.

    실측 (5일 · 같은 층 80쌍 중 「작은데 진한 것」이 이기는 비율):

        t^1.0   5 %      t^1.5   8 %      t^2.0  10 %      t^3.0  12 %

    3 승까지 키워도 12 % 뿐이다 — 면적 차가 큰 쌍은 어떤 지수로도 안 뒤집힌다.
    1.5 가 가성비 지점이라 거기서 멈춘다. 점수가 깎이는 만큼 경보 눈금도 같이
    내렸다 (`alert/rules.py:HOT_SCORE_2`).

    ## 왜 p90 이 아니라 p50 인가

    처음에는 p90(상위 10%)으로 쟀는데 **거의 모든 덩어리가 t=1.00 으로 포화**됐다.
    후처리가 심는 스컴 값이 상수 0.40(눈금 최상단 밖)이라, 덩어리의 top 10% 만
    스컴이면 p90 이 0.40 이 되기 때문이다. 그러면 짙기 항이 죽고 점수가 사실상
    면적 하나가 된다. 20220831 H2 가 그랬다 — 중앙값은 0.151(보통 언저리)인데
    p90 이 0.40 이라 짙기 만점을 받았다.

    중앙값은 **덩어리 전체가 얼마나 짙은가**를 잰다. 가장자리 한 조각이 짙다고
    덩어리 전체가 짙어지지 않는다. 실제로 20220831 에서 H2(0.60)와 H3(0.97)의
    순위가 뒤집힌다 — H3 은 속까지 고르게 짙고 H2 는 일부만 짙다.

    ## 작은 것은 애초에 안 들어온다

    「짙지만 아주 작은 것」이 위로 올라오는 일은 점수 이전에 막혀 있다 —
    `hotspots()` 가 0.05 ha(물가에 걸친 것은 0.30 ha) 미만을 아예 안 뽑는다.
    배 한 척 나갈 값이 아니기 때문이다.

    대응 대상(짙음 0.10)이 t≈0.5, 심각(0.20)이 t≈0.7, 스컴 깃발(0.40)이 t=1.0 이라
    **짙기가 순위를 최대 두 배까지 흔들고 나머지는 면적이 정한다.** 그 정도가 맞다 —
    짙기는 순서만 믿을 수 있는 값이고(상대반사율 · docs/REFLECT.md), 인원은 면적을 따른다.
    """
    for s in spots:
        score(s, method)
    # 스컴이 **먼저**다. 뜬 것은 걷어내면 없어지고 풀린 것은 걷어낼 수가 없다 —
    # 배도 장비도 달라서 한 줄로 견줄 값이 아니다. 층을 나누고, 층 안에서만 점수로 센다.
    for rank, s in enumerate(sorted(spots, key=lambda x: (0 if x.get("is_scum") else 1,
                                                          -x["score"])), 1):
        s["priority"] = rank
    return spots

# ── 다시 볼 곳 ───────────────────────────────────────────────────────
SUSPECT_JUMP = 0.05        # 둘레와 지수 차이가 이만큼이면 "불연속" — 순위에만 쓴다
SUSPECT_SHORE = 0.50       # 화소의 이만큼이 물가 띠 밖이면 "물가"
SUSPECT_MAX = 20


def suspects(d, g, ndci, water_op, min_ha=MIN_HA, max_ha=SHORE_MIN_HA,
             jump_t=SUSPECT_JUMP, shore_t=SUSPECT_SHORE):
    """`hotspots()` 가 **버린** 짙음이상 덩어리 — 버렸다는 것을 남긴다.

    ## 왜 다시 만들었나

    원래 이 함수는 스컴 후처리가 채운 자리를 되짚었다. 4-클래스 모델이 물·육지를
    직접 가르면서 후처리를 걷어냈고(2026-09-04), 그러자 이 목록이 통째로 비었다 —
    그런데 **버려지는 덩어리는 그대로 있었다.**

        20230831  짙음이상 0.05 ha 이상 14개 → 화면에 남은 구역 4곳
                  나머지 10개는 아무 데도 안 나온다

    `hotspots()` 가 그것들을 버리는 이유는 맞다. 물가 10 m 를 깎으면 아무것도 안
    남고 0.30 ha 도 안 되는 것은 물가 혼합화소 오탐일 확률이 가장 높고, 배 한 척
    나갈 값도 아니다. 하지만 **없던 일로 하는 것**과 **작아서 안 보낸다고 말하는 것**은
    다르다. 화면이 조용하면 상황실은 판정을 안 믿게 된다.

    ## 무엇을 짚나

        물가    화소의 절반 이상이 물가 띠 밖 (`water_op` 은 물가를 깎은 마스크)
        작음    min_ha 이상 max_ha 미만 — 화소 몇 개짜리 티끌은 세지 않는다
        불연속  덩어리 안 지수 중앙값이 **둘레**와 얼마나 끊기나 → `jump`

    앞의 둘은 거르는 조건이고 `jump` 는 **거르지 않는다** — 순위를 매기는 데만 쓴다.
    셋째까지 조건으로 걸면 원래 목적(버린 것을 남긴다)이 다시 사라진다. 물 위에 뜬
    진짜 연안 스컴은 둘레도 짙어 `jump` 가 작고, 육지 조각은 뚝 끊겨 크다.

    지수는 규칙식 NDCI(`ndci`)로 잰다 — 안팎을 같은 자로 견주기 위해서다.

    이 목록은 **판정이 아니라 표시**다. 출동 대상이 아니고, 「여기도 짙게 나왔지만
    물가라 안 보냈다」를 말한다. 큰 것부터 세므로 id 는 큰 순이다.
    """
    from scipy import ndimage

    m = (g >= grade.ACT) & d["water"]
    if not m.any():
        return []
    lab, n = ndimage.label(m, structure=np.ones((3, 3), np.uint8))
    if n == 0:
        return []

    px_ha = d["res"] ** 2 / 10000.0
    min_px = int(round(min_ha / px_ha))
    max_px = int(round(max_ha / px_ha))
    sizes = np.bincount(lab.ravel())

    out = []
    for i in np.argsort(sizes)[::-1]:
        if i == 0 or sizes[i] < min_px or sizes[i] >= max_px:
            continue
        sel = lab == i
        npx = int(sizes[i])
        shore_frac = float((sel & ~water_op).sum()) / npx
        if shore_frac < shore_t:
            continue                                   # 개활수 한가운데면 여기 것이 아니다

        ring = ndimage.binary_dilation(sel, iterations=5) & ~sel & d["valid"] & d["wet"]
        if ring.sum() >= 20:
            vin = float(np.median(ndci[sel]))
            vout = float(np.median(ndci[ring]))
            jump = abs(vin - vout)
        else:
            vin = vout = jump = None                   # 둘레를 못 재면 비워 둔다

        rows, cols = np.nonzero(sel)
        e, nn = raster.to_utm(d, [cols.mean()], [rows.mean()])
        lon, lat = raster.to_lonlat(d, e, nn)
        ha = npx * px_ha
        out.append({
            "id": "S%d" % (len(out) + 1),
            "lat": round(float(lat[0]), 6), "lon": round(float(lon[0]), 6),
            "ha": round(ha, 3),
            "shore_frac": round(shore_frac, 2),
            "jump": None if jump is None else round(jump, 4),
            "inside": None if vin is None else round(vin, 4),
            "around": None if vout is None else round(vout, 4),
            "radius_m": max(int(round((ha * 10000.0 / np.pi) ** 0.5)), 8),
        })
        if len(out) >= SUSPECT_MAX:
            break
    return out
