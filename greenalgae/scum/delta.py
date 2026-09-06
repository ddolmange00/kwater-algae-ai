# -*- coding: utf-8 -*-
"""검출 델타 — 마스크를 바꾸면 촬영일마다 스컴·매트가 얼마나 늘고 주나. **안전장치.**

    python greenalgae/scum/delta.py <이전.tif>                      지금 lake_mask.tif 와 견준다
    python greenalgae/scum/delta.py <이전.tif> <새.tif>             둘을 직접 준다
    python greenalgae/scum/delta.py <이전.tif> --dates 20220831     촬영일을 고른다

## 왜 이것이 있나

물 마스크는 스컴 후처리의 **관문**이다 — 마스크 밖은 아예 보지 않는다. 그래서 마스크를
바꾸면 검출이 바뀌는데, 그 변화는 조용하다. 2026-08-24 에 마스크가 2.88 ha 깎여
**조류 매트가 통째로 안 잡혔다.** 굽기도 판정도 멀쩡했고 마스크만 틀렸는데 어느 화면도
알려주지 않았다 — 가장 알아채기 어려운 고장이다.

그래서 마스크를 되받을 때(`mask.py --load`) 이것이 자동으로 돈다. 사람이 「오탐 하나
지웠을 뿐」이라 생각해도, 그 붓질이 어느 날의 매트를 얼마나 죽였는지 숫자로 본다.

## 무엇을 재나

실제 후처리(`apply.py`)와 **같은 입력, 같은 규칙**으로 잰다 — `apply.inputs` 와
`apply.find_all` 을 그대로 부른다. 다른 자로 재면 안전장치가 아니다.

    촬영일마다   흰 스컴 · 조류 매트 · 합계(날짜별 제외 뒤)   전 → 후

판정 기준 (넉넉한 쪽으로 틀린다 — `automask.py` 머리말):

    줄어든 날이 있다  → 경고. 그 날의 무엇이 왜 빠졌는지 보고 나서 쓴다
    매트 합계가 줄었다 → 경고. 물가 띠를 깎았을 가능성이 크다
    늘기만 했다       → 통과. 늘어난 것이 오탐이면 화면의 「오탐 가능성」이 짚어 준다
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from greenalgae import paths, raster                             # noqa: E402
from greenalgae.console import use_stdout_utf8                   # noqa: E402

TOL_HA = 0.02         # 이보다 작게 준 것은 「그대로」로 본다 (격자 재투영 잔차 · 200 m² · 스컴 화소 20개)


def dates_available(root=None):
    """검출 델타를 잴 수 있는 촬영일 — 굽기(map_rgb · score)가 있는 것."""
    root = root or paths.SRC_OUT
    out = []
    for d in paths.dates_in(root):
        if all(os.path.exists(os.path.join(paths.out_dir(d, root), f))
               for f in ("map_rgb.tif", "score.tif")):
            out.append(d)
    return out


def measure_one(date, old, new, white=None, exg=None):
    """한 촬영일 — 두 마스크로 각각 검출해 ha 로. → {"scum": (전, 후), "mat": …, "all": …}"""
    from greenalgae.scum import apply

    rgb, valid, water, ref, ndci = apply.inputs(date)
    px_ha = ref[0] * ref[0] / 1e4
    out = {}
    for tag, path in (("old", old), ("new", new)):
        lake = raster.read_mask(path, ref)
        f = apply.find_all(date, rgb, valid, water, lake, ref, white, exg, mat=True, ndci=ndci)
        out[tag] = {k: float(f[k].sum()) * px_ha for k in ("scum", "mat", "all")}
        out[tag]["lake"] = float(lake.sum()) * px_ha
    return {k: (out["old"][k], out["new"][k]) for k in ("lake", "scum", "mat", "all")}


def compare(old, new=None, dates=None, region=None, white=None, exg=None, log=print):
    """두 마스크의 검출 증감을 촬영일마다 낸다. → {"rows", "dropped", "mat_delta", "ok"}"""
    new = new or paths.mask_tif("lake", region)
    for p in (old, new):
        if not os.path.exists(p):
            raise SystemExit("없음: %s" % p)
    dates = dates or dates_available()
    if not dates:
        log("  검출 델타를 잴 굽기가 없습니다 (%s) — 마스크 대 마스크만 바뀐 셈입니다."
            % paths.SRC_OUT)
        log("  ⚠ 굽기가 있는 곳에서 반드시 재십시오:  python greenalgae/scum/delta.py %s" % old)
        return {"rows": [], "dropped": [], "mat_delta": 0.0, "ok": None}

    log("")
    log("  검출 델타 — %s → %s" % (os.path.basename(old), os.path.basename(new)))
    log("  %-10s %-19s %-19s %-19s %s" % ("촬영일", "흰 스컴 (ha)", "조류 매트 (ha)", "합계 (ha)", ""))
    rows, dropped, mat_d = [], [], 0.0
    for d in dates:
        try:
            r = measure_one(d, old, new, white, exg)
        except SystemExit as e:
            log("  %-10s (건너뜀 — %s)" % (d, str(e).splitlines()[0]))
            continue
        a0, a1 = r["all"]
        flag = ""
        if a1 < a0 - TOL_HA:
            flag = "▼ 줄었다"
            dropped.append(d)
        elif a1 > a0 + TOL_HA:
            flag = "▲"
        mat_d += r["mat"][1] - r["mat"][0]
        log("  %-10s %6.2f → %6.2f     %6.2f → %6.2f     %6.2f → %6.2f     %s"
            % (d, r["scum"][0], r["scum"][1], r["mat"][0], r["mat"][1], a0, a1, flag))
        rows.append({"date": d, **{k: list(v) for k, v in r.items()}, "dropped": bool(flag.startswith("▼"))})

    ok = not dropped and mat_d >= -TOL_HA
    log("")
    if dropped:
        log("  ⚠ 검출이 줄어든 날: %s — 그 날 무엇이 왜 빠졌는지 보고 나서 쓰십시오." % ", ".join(dropped))
        log("    (물가 띠를 깎았다면 매트가 먼저 죽는다. 되돌리기:  python greenalgae/scum/mask.py --restore last)")
    if mat_d < -TOL_HA:
        log("  ⚠ 매트 합계 %.2f ha 감소 — 물가 5~15 m 띠를 깎았을 가능성이 큽니다." % mat_d)
    if ok:
        log("  통과 — 줄어든 날 0일 · 매트 합계 %+.2f ha. 늘어난 것이 오탐이면 화면의 「오탐 가능성」이 짚어 줍니다."
            % mat_d)
    log("  적용:  python greenalgae/scum/apply.py --all      (판정에 다시 심고 색인을 굽는다)")
    return {"rows": rows, "dropped": dropped, "mat_delta": mat_d, "ok": ok}


def main():
    import argparse

    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="마스크를 바꾸면 검출이 얼마나 변하나")
    ap.add_argument("old", help="이전 마스크 GeoTIFF (history/ 의 스냅숏 등)")
    ap.add_argument("new", nargs="?", default=None, help="새 마스크 (기본 지금 lake_mask.tif)")
    ap.add_argument("--dates", nargs="*", default=None, help="촬영일 (기본 굽기가 있는 전부)")
    ap.add_argument("--region", default=None, help="수역 (기본 %s)" % paths.REGION)
    ap.add_argument("--white", type=float, default=None)
    ap.add_argument("--exg", type=float, default=None)
    a = ap.parse_args()
    r = compare(a.old, a.new, a.dates, a.region, a.white, a.exg)
    sys.exit(0 if r["ok"] in (True, None) else 1)


if __name__ == "__main__":
    main()
