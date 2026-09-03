# -*- coding: utf-8 -*-
"""초안을 기준 마스크와 견준다 — **마스크를 바꾸기 전에 반드시 통과할 자리.**

    python greenalgae/scum/evaluate.py                    초안을 만들어 지금 lake_mask.tif 와 견준다
    python greenalgae/scum/evaluate.py --ref <다른.tif>    기준을 직접 준다
    python greenalgae/scum/evaluate.py --png out.png      그림으로도 낸다

여기는 **마스크 대 마스크**다. 마스크를 바꿨을 때 검출이 어떻게 변하나는 `delta.py` 가
잰다 — 둘 다 안전장치이고 보는 것이 다르다.

## 왜 이 도구가 안전장치인가

2026-08-24 에 물 마스크가 2.88 ha 깎여 **조류 매트가 통째로 안 잡혔다.** 굽기도
판정도 멀쩡했다. 마스크만 틀렸는데 **어느 화면도 알려주지 않았다** — 가장 알아채기
어려운 고장이다.

마스크를 사람이 손으로 그릴 때도 그랬는데 자동으로 만들면 더 자주, 더 조용히 난다.
그래서 초안을 쓰기 전에 「무엇이 어떻게 달라지나」를 숫자로 내는 자리가 필요하다.

## 무엇을 보나 — 덮음이 IoU 보다 중요하다

IoU 는 **양방향** 지표라 여기서는 오해를 부른다. 초안은 일부러 넉넉하게 뽑으므로
IoU 가 낮게 나오는데, 그 낮음의 대부분은 「비행범위 밖 물을 더 잡았다」는 뜻이라
해롭지 않다. 실제로 회남에서 IoU 0.687 인데 덮음은 99.0 % 였다.

    덮음 (coverage)   기준 마스크를 초안이 얼마나 덮나   ← **이것이 안전 지표**
    놓침 (miss)       기준에 있는데 초안에 없는 면적     ← 여기서 매트가 죽는다
    군더더기          초안에만 있는 면적                 ← 오탐. 화면이 짚어 준다

## 물가선 거리 — 비행범위 절단선을 빼야 한다

기준 마스크는 **드론 비행 범위로 잘려** 있다. 그 절단선은 물가선이 아니라 직선이므로
그대로 거리를 재면 값이 엉킨다 (회남에서 절단선이 경계 화소의 52 % 였다).

가르는 방법: 기준 마스크의 경계 화소 중 **합집합의 경계 위에 있는 것**만 진짜 물가선이다.
절단선에서는 초안이 밖으로 더 뻗어 있어 기준 경계가 합집합 안쪽에 잠긴다.
"""
from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from greenalgae import paths                                     # noqa: E402
from greenalgae.console import use_stdout_utf8                   # noqa: E402
from greenalgae.scum import automask, basemap                    # noqa: E402


def compare(auto, ref, res=1.0):
    """초안 vs 기준 → 숫자 한 벌."""
    from scipy.ndimage import (binary_dilation, binary_erosion,
                               distance_transform_edt, label, sum as ndsum)

    px2ha = res * res / 1e4
    ha = lambda m: float(m.sum()) * px2ha
    bnd = lambda m: m ^ binary_erosion(m)

    miss, extra = ref & ~auto, auto & ~ref
    out = {
        "ref_ha": ha(ref), "auto_ha": ha(auto),
        "coverage": float((ref & auto).sum()) / max(int(ref.sum()), 1),
        "miss_ha": ha(miss), "extra_ha": ha(extra),
        "iou": float((ref & auto).sum()) / max(int((ref | auto).sum()), 1),
    }

    # 진짜 물가선만 골라 거리를 잰다 (머리말 참고)
    rb, ab, ub = bnd(ref), bnd(auto), bnd(ref | auto)
    real = rb & binary_dilation(ub, np.ones((5, 5), bool))
    out["shore_px"] = int(real.sum())
    out["cut_px"] = int((rb & ~real).sum())
    if real.any() and ab.any():
        d = distance_transform_edt(~ab) * res
        dv = d[real]
        out["shore"] = {
            "p50": float(np.percentile(dv, 50)), "p75": float(np.percentile(dv, 75)),
            "p90": float(np.percentile(dv, 90)), "p95": float(np.percentile(dv, 95)),
            "mean": float(dv.mean()), "max": float(dv.max()),
            "within": {int(t): float((dv <= t).mean()) for t in (1, 2, 3, 5, 10, 15)},
        }

    # 놓친 곳을 덩어리로 — 한두 곳이면 사람이 2분이면 고친다. 흩어져 있으면 문제다
    lab, n = label(miss, np.ones((3, 3), bool))
    if n:
        sz = np.sort(ndsum(miss, lab, range(1, n + 1)) * px2ha)[::-1]
        out["miss_parts"] = int(n)
        out["miss_top"] = [round(float(v), 3) for v in sz[:5]]
        out["miss_top3_share"] = float(sz[:3].sum() / sz.sum())
        out["miss_small_ha"] = float(sz[sz < 0.05].sum())
    return out


def show(r, log=print):
    log("")
    log("  기준 %.2f ha · 초안 %.2f ha" % (r["ref_ha"], r["auto_ha"]))
    log("  ── 안전 지표 ──────────────────────────────")
    log("   덮음      %6.2f %%      ← 기준 마스크를 초안이 덮은 비율" % (100 * r["coverage"]))
    log("   놓침      %6.2f ha     ← 사람이 더 그려야 할 몫" % r["miss_ha"])
    log("   군더더기  %6.2f ha     ← 오탐. 화면이 짚어 준다" % r["extra_ha"])
    log("   IoU       %6.3f        (넉넉하게 뽑으므로 낮게 나온다 — 머리말 참고)" % r["iou"])
    if "shore" in r:
        s = r["shore"]
        log("  ── 물가선 어긋남 (절단선 %d px 제외 · 진짜 물가선 %d px) ──"
            % (r["cut_px"], r["shore_px"]))
        log("   p50 %.1f m · p75 %.1f m · p90 %.1f m · p95 %.1f m"
            % (s["p50"], s["p75"], s["p90"], s["p95"]))
        log("   " + " · ".join("%dm 안 %.0f%%" % (t, 100 * v) for t, v in s["within"].items()))
    if "miss_parts" in r:
        log("  ── 놓친 곳 %d 덩어리 ──────────────────────" % r["miss_parts"])
        log("   상위 %s ha  (상위 3개가 %.0f%%)"
            % (" · ".join("%.3f" % v for v in r["miss_top"]), 100 * r["miss_top3_share"]))
        log("   0.05 ha 미만 잔조각 합 %.2f ha" % r["miss_small_ha"])
    log("")
    _verdict(r, log)


def _verdict(r, log):
    """읽는 사람이 「그래서 써도 되나」를 바로 알게 한다."""
    cov, miss = 100 * r["coverage"], r["miss_ha"]
    if cov >= 99.0 and miss <= 1.0:
        log("  판정: 초안으로 충분합니다. 사람은 다듬기만 하면 됩니다.")
    elif cov >= 97.0:
        log("  판정: 쓸 만하나 %.2f ha 를 사람이 더 그려야 합니다." % miss)
    else:
        log("  판정: 덮음 %.1f %% 는 낮습니다. 임계를 낮춰 넉넉하게 뽑으십시오" % cov)
        log("        (--color-t 를 내리거나 --regrow 를 키운다).")
    log("")
    log("  ⚠ 여기까지는 **마스크 대 마스크**입니다. 정작 중요한 것은 이 마스크로")
    log("    촬영일을 다시 구웠을 때 **스컴·매트 검출 면적이 어떻게 변하나** 입니다.")
    log("    그것을 재기 전에는 이 마스크를 운영에 넣지 마십시오.")


def draw(rgb, auto, ref, out):
    """빨강 = 기준 · 하늘 = 초안. 눈으로 봐야 아는 것이 있다."""
    from PIL import Image
    from scipy.ndimage import binary_dilation, binary_erosion

    img = np.array(rgb, np.uint8).copy()
    line = lambda m: binary_dilation(m ^ binary_erosion(m), np.ones((3, 3), bool))
    if ref is not None:
        img[line(ref)] = (255, 70, 70)
    img[line(auto)] = (0, 255, 255)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    Image.fromarray(img).save(out)
    return out


def main():
    import argparse

    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="자동 초안을 기준 마스크와 견준다")
    ap.add_argument("date", nargs="?", help="기준 격자로 쓸 촬영일 (배경이 없으면 이걸로 굽는다)")
    ap.add_argument("--region", default=None, help="수역 (기본 %s)" % paths.REGION)
    ap.add_argument("--ref", default=None, help="기준 마스크 (기본 지금 lake_mask.tif)")
    ap.add_argument("--source", default=basemap.DEFAULT_SOURCE)
    ap.add_argument("--color-t", type=float, default=None, help="색 임계 (기본 Otsu 자동)")
    ap.add_argument("--texture-t", type=float, default=None, help="질감 임계 (기본 Otsu 자동)")
    ap.add_argument("--texture-k", type=int, default=automask.TEXTURE_K)
    ap.add_argument("--regrow", type=int, default=automask.REGROW_PX, help="물가 되불림 화소")
    ap.add_argument("--min-ha", type=float, default=automask.MIN_HA)
    ap.add_argument("--png", default=None, help="비교 그림 경로")
    ap.add_argument("--save", default=None, help="초안을 GeoTIFF 로 저장할 경로")
    a = ap.parse_args()

    import rasterio
    from greenalgae import raster

    ref_path = a.ref or paths.mask_tif("lake", a.region)
    ref, res, grid = None, None, None
    if os.path.exists(ref_path):
        with rasterio.open(ref_path) as s:
            ref = s.read(1) > 0
            res = abs(s.transform.a)
            grid = raster.grid(ref_path)
        print("기준 마스크: %s" % ref_path)
    elif not a.date:
        raise SystemExit("기준 마스크가 없습니다. 촬영일을 주어 격자를 정하십시오.")

    print("배경 확인…")
    rgb = basemap.load(a.region, a.source, ref=grid)
    if rgb is None:
        print("  배경이 없습니다 — 지금 굽습니다 (네트워크가 필요합니다)")
        basemap.bake(a.date, ref_path if ref is not None else None, a.region, a.source)
        rgb = basemap.load(a.region, a.source, ref=grid)
    if res is None:
        res = abs(rasterio.open(basemap.basemap_tif(a.region, a.source)).transform.a)

    print("초안 만들기…")
    auto, rep = automask.draft(rgb, res, color_t=a.color_t, texture_k=a.texture_k,
                               texture_t=a.texture_t, regrow=a.regrow,
                               min_ha=a.min_ha, log=print)
    print("  질감 대비: 물 %.4f · 육지 %.4f (%.1f배)"
          % (rep["roughness_water"], rep["roughness_land"],
             rep["roughness_land"] / max(rep["roughness_water"], 1e-9)))

    if ref is not None:
        show(compare(auto, ref, res))
    else:
        print("\n  기준 마스크가 없어 견주지 못했습니다 — 초안 %.2f ha 만 냅니다." % rep["area_ha"])

    if a.save:
        r_, e0, n1, H, W = grid or raster.grid(basemap.basemap_tif(a.region, a.source))
        raster.write_mask(a.save, auto, e0, n1, r_)
        print("  초안 저장: %s" % a.save)
    if a.png:
        print("  그림: %s" % draw(rgb, auto, ref, a.png))


if __name__ == "__main__":
    main()
