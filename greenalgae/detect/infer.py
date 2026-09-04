# -*- coding: utf-8 -*-
r"""④ AI 판정 — v1 1차 학습모델이 어디가 녹조인지 정한다.

    python greenalgae/detect/infer.py 20230831                      # 확률 합성 + 게이트
    python greenalgae/detect/infer.py 20230831 --ckpt runs\attunet2\best.pt
    python greenalgae/detect/infer.py 20230831 --tau 0.5 --regate    # 다시 안 굽고 문턱만 바꾼다
    python greenalgae/detect/infer.py --all

## 무엇을 굽나

    ai_prob.tif   모델 확률을 겹침 평균한 정사영상 (0~1)
    ai.tif        그 확률이 τ 를 넘은 곳의 **NDCI** — 이것이 판정이다

값이 NDCI 인 이유는 v1 이 그렇게 정의했기 때문이다 (docs/DESIGN.md §6) —
*"5밴드 → 모델(이진 0/1) → binary × NDCI → 지수맵. 값은 NDCI에서, 모델은 게이팅(on/off)만."*
그래서 규칙식과 **눈금이 같고**(`greenalgae/service/grade.py` SCALES["ai"] == SCALES["ndci"]),
두 판정의 차이는 "얼마나 세게 보나"가 아니라 **"물 안에서 어디를 녹조로 보나"** 뿐이다.

## 왜 확률을 먼저 굽고 나중에 자르나

프레임에서 잘라 NaN 으로 만들면 합성이 망가진다. `compose/maptool/ortho.py:322` 가
유효 화소를 **판정끼리 공유**하기 때문이다 (`okS &= oks & np.isfinite(sv)`) — 한 판정이
비운 자리는 다른 판정에서도 빈다. 게다가 겹친 프레임 중 하나만 "녹조"라고 해도 그
화소는 그 한 장의 값만 받는다. 겹침이 자산이 아니라 잡음이 되는 것이다.

그래서 **확률을 먼저 겹침 평균**한다 (7장이면 잡음 1/√7). 자르는 것은 그 다음이다.

## 모델 입력은 v1 반사율이어야 한다

1차 모델은 v1 반사율로 학습됐다. `greenalgae/compose/engine.py` 머리말이 실측으로 못 박아 둔
제약이 그것이다 — *"1차 모델은 보정 이전 프레임을 써야 한다 (raw 를 넣으면 표준화 후
양성이 0% 가 된다)"*. 굽기의 기본 반사율이 v1 이라 그대로 통한다.
`meta.json` 의 `frames_source` 가 `v1` 이 아니면 굽지 않고 멈춘다.

## 굽기(`build.py`)가 먼저다

수면 평면·격자·프레임 선별을 굽기의 `meta.json` 에서 그대로 가져온다. 다시 풀지 않는
이유는 두 가지다 — (a) 평면 탐색이 이 파이프라인에서 제일 느리고, (b) 격자가 1 화소라도
어긋나면 `score.tif` 의 NDCI 와 화소가 안 맞아 게이트가 엉뚱한 자리를 자른다.
어긋나면 굽지 않고 멈춘다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from greenalgae import raster                                        # noqa: E402
from greenalgae.compose import blend, select, source                  # noqa: E402
from greenalgae.pose import load as pose                              # noqa: E402
from greenalgae import paths                                          # noqa: E402
from greenalgae.paths import CKPT, SFM_DIR, SRC_OUT                   # noqa: E402

import greenalgae.reflect.adapter  # noqa: F401,E402  — 임포트만으로 "v1" 프레임 소스가 등록된다

from greenalgae.detect import tiling                                  # noqa: E402
from greenalgae.detect.tiling import OVERLAP, TILE                    # noqa: E402

from greenalgae.console import use_stdout_utf8   # noqa: E402  — argparse 보다 먼저 켠다

use_stdout_utf8()

"""추론 격자는 `detect/tiling.py` 가 정한다 — 학습 쪽 CLI(`learn/infer.py`)와 **같은 한 벌**이다.

예전에는 이 파일이 런타임에 `sys.path` 에 `v1/scripts` 를 얹고 `import infer` 를 했다.
편법이었지만 이유는 옳았다 — 베끼면 τ 나 창 함수를 한쪽만 고치는 날이 온다.
v7 은 그 코드를 `detect/tiling.py` 로 옮겨 양쪽이 임포트한다."""


# ── 모델 ─────────────────────────────────────────────────────────────


class Model:
    """프레임 하나 → 녹조 확률 (H, W). 체크포인트가 정규화 통계와 τ 를 들고 있다."""

    def __init__(self, ckpt=CKPT, tta=False, tile=TILE, overlap=OVERLAP,
                 date=None, cache=True, log=print):
        import torch

        from greenalgae.detect.model import get_model, out_ch_of

        self.torch = torch
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        ck = torch.load(ckpt, map_location=self.dev, weights_only=False)
        self.out_ch = out_ch_of(ck)          # 1 = 녹조 이진 · 4 = 물·녹조·육지·그림자
        # 이진 모델의 출력은 1채널이지만 클래스는 둘이다(녹조/그 외). 학습·라벨 쪽은
        # 「클래스 수」로 말하므로 그 이름으로도 읽을 수 있게 둔다 — 두 값을 각각
        # 계산하면 언젠가 갈린다.
        self.classes = 2 if self.out_ch == 1 else self.out_ch
        self.net = get_model(ck["arch"], 5, ck["base"], out_ch=self.out_ch).to(self.dev).eval()
        self.net.load_state_dict(ck["model"])
        self.mean = np.asarray(ck["mean"], np.float32).reshape(5, 1, 1)
        self.std = np.maximum(np.asarray(ck["std"], np.float32), 1e-6).reshape(5, 1, 1)
        self.tau = float(ck["tau"])
        self.arch, self.base = ck["arch"], ck["base"]
        self.ckpt = os.path.abspath(ckpt)
        self.run = os.path.basename(os.path.dirname(self.ckpt))
        self.tta, self.tile, self.overlap = tta, tile, overlap
        self.cache_dir = paths.cache_dir(date, self.tag) if (cache and date) else None
        self.n_run = self.n_hit = 0
        log("      %s (%s base=%d) · τ=%.2f · %s%s"
            % (self.run, self.arch, self.base, self.tau,
               self.dev.upper(), " · TTA" if tta else ""))

    @property
    def tag(self):
        return "%s_t%d%s" % (self.run, self.tile, "_tta" if self.tta else "")

    def _cached(self, name):
        return os.path.join(self.cache_dir, name + ".npy") if self.cache_dir else None

    @property
    def knows_land(self):
        """4클래스 모델만 육지를 배웠다 — 이진 모델은 수면 판단을 못 한다."""
        return self.out_ch > 1

    def prob(self, arr, name=None):
        """(5,H,W) v1 반사율 → 확률 (H,W). 밴드가 하나라도 비면 그 화소는 NaN."""
        fin = np.isfinite(arr).all(0)
        p = None
        cp = self._cached(name) if name else None
        if cp and os.path.exists(cp):
            try:
                p = np.load(cp).astype(np.float32) / 255.0
                self.n_hit += 1
            except Exception:
                p = None
        if p is None:
            x = np.where(np.isfinite(arr), arr, 0.0).astype(np.float32)
            xt = self.torch.from_numpy((x - self.mean) / self.std)[None].to(self.dev)
            p = tiling.predict(self.net, xt, self.tta, self.tile, self.overlap)
            self.n_run += 1
            if cp:
                os.makedirs(os.path.dirname(cp), exist_ok=True)
                # 0~255 로 담는다 (프레임당 1.2 MB · float32 면 4.9 MB). 양자화 폭
                # 1/255=0.004 는 게이트 문턱 0.30 에서 화소 판정을 바꾸지 않는다.
                np.save(cp, np.clip(p * 255.0 + 0.5, 0, 255).astype(np.uint8))
        return np.where(fin, p, np.nan)

    def wet(self, arr, name=None):
        """(5,H,W) → **수면 확률** (H,W) = 1 − p(육지). 이진 모델이면 전부 NaN.

        정사영상 단계에서 NDWI 물마스크를 대신한다 — 스컴을 육지로 버리지 않으려면
        물/육지 판단도 모델이 해야 한다 (docs/DESIGN.md 4클래스).
        """
        fin = np.isfinite(arr).all(0)
        if not self.knows_land:
            return np.full(fin.shape, np.nan, np.float32)
        cp = self._cached(name + "__wet") if name else None
        if cp and os.path.exists(cp):
            try:
                return np.where(fin, np.load(cp).astype(np.float32) / 255.0, np.nan)
            except Exception:
                pass
        x = np.where(np.isfinite(arr), arr, 0.0).astype(np.float32)
        xt = self.torch.from_numpy((x - self.mean) / self.std)[None].to(self.dev)
        p = tiling.predict(self.net, xt, self.tta, self.tile, self.overlap, what="wet")
        if cp:
            os.makedirs(os.path.dirname(cp), exist_ok=True)
            np.save(cp, np.clip(p * 255.0 + 0.5, 0, 255).astype(np.uint8))
        return np.where(fin, p, np.nan)


class AiEngine:
    """`ortho.mosaic(engine=…)` 규약 — `engine(arr, name) → ((k,h,w), None)`, `n_out`.

    `compose/engine.py:Engine` 과 같은 규약이되 판정이 함수가 아니라 모델이다.
    합성이 프레임을 두 번 읽으므로(1차 + clip 2차) 캐시가 없으면 모델도 두 번 돈다.
    """

    SC_PROB = {"id": "ai_prob", "file": "ai_prob.tif", "band": "ai_prob",
               "label": "모델 확률", "unit": "",
               "note": "U-Net 이 낸 녹조 확률을 겹침 평균한 것 (0~1)"}
    SC_WET = {"id": "ai_wet", "file": "ai_wet.tif", "band": "ai_wet",
              "label": "모델 수면 확률", "unit": "",
              "note": "4클래스 모델의 1 − p(육지). NDWI 물마스크를 대신한다 (0~1)"}

    def __init__(self, model, log=print):
        self.m = model
        self.log = log
        self._n = 0
        self._t0 = time.time()
        # 4클래스면 수면 확률도 같이 합성한다 — 이진 모델은 예전 그대로 한 장
        self.scores = (self.SC_PROB, self.SC_WET) if model.knows_land else (self.SC_PROB,)
        self.n_out = len(self.scores)
        self.out_names = [x["id"] for x in self.scores]

    def __call__(self, arr, name=None):
        p = self.m.prob(arr, name)
        if self.n_out > 1:
            p = np.stack([p, self.m.wet(arr, name)])
        self._n += 1
        if self._n % 50 == 0:
            self.log("      추론 %d장 (새로 %d · 캐시 %d) %.0fs"
                     % (self._n, self.m.n_run, self.m.n_hit, time.time() - self._t0))
        return (p if p.ndim == 3 else p[None]), None

    def describe(self):
        return " · ".join("%d:%s" % (i, x["id"]) for i, x in enumerate(self.scores)) + " (%s)" % self.m.run


# ── ① 확률 합성 ──────────────────────────────────────────────────────
def bake(date, model, out_root=SRC_OUT, sfm_dir=SFM_DIR, log=print):
    """굽기와 **같은 격자·같은 평면**에서 확률만 합성해 ai_prob.tif 를 낸다."""
    mp = paths.meta_json(date, out_root)
    if not os.path.exists(mp):
        raise SystemExit("%s — 굽기가 없습니다. 먼저:  python greenalgae/build.py %s" % (date, date))
    with open(mp, encoding="utf-8") as f:
        bake = json.load(f)
    if bake.get("frames_source") != "v1":
        raise SystemExit("%s — 굽기의 프레임 소스가 '%s' 입니다. 1차 모델은 v1 반사율에서만 "
                         "성립합니다 (greenalgae/compose/engine.py 머리말)." % (date, bake.get("frames_source")))
    z, res = float(bake["plane_z"]), float(bake["res"])
    rule = bake.get("blend", blend.DEFAULT_RULE)

    log("[1/4] 자세 · 프레임 — %s" % os.path.join(sfm_dir, date, "poses.npz"))
    shots, cam, X, intr = pose.load(date, sfm_dir=sfm_dir)
    frames = source.open_frames(date, intr, source="v1")

    log("[2/4] 프레임 선별 (굽기와 같은 평면 z = %+.2f m)" % z)
    shots, sel = select.select(shots, cam, z)
    log("      " + select.describe(sel))
    if sel["kept"] != bake.get("shots_kept"):
        log("      ⚠ 굽기는 %s장을 썼습니다 — 선별이 갈렸습니다." % bake.get("shots_kept"))

    log("[3/4] 확률 합성 — %.1f m 격자 · 값 조정 '%s'" % (res, rule))
    eng = AiEngine(model, log=log)
    mo = blend.combine(frames, shots, cam, z, res, rule=rule, engine=eng, log=log)
    e0, n1, GW, GH = mo["bounds"]

    grid, org = [int(GW), int(GH)], bake.get("origin_utm") or [0, 0]
    if grid != list(bake.get("grid", [])) or abs(e0 - org[0]) > 1e-6 or abs(n1 - org[1]) > 1e-6:
        raise SystemExit("격자가 굽기와 다릅니다 — 판정 %s@%.3f,%.3f  굽기 %s@%.3f,%.3f\n"
                         "  같은 격자가 아니면 게이트가 엉뚱한 화소를 자릅니다."
                         % (grid, e0, n1, bake.get("grid"), org[0], org[1]))

    prob = np.asarray(mo["score"], np.float32)
    std = np.asarray(mo["score_std"], np.float32)
    wet = None
    if prob.ndim == 3:
        if prob.shape[0] > 1:
            wet = prob[1]                      # 모델이 낸 수면 확률 (1 − 육지)
        prob, std = prob[0], std[0]
    cov = mo["cov"]
    bands = [np.where(cov, prob, np.nan), std, mo["count"],
             mo["water"].astype(np.float32), cov.astype(np.float32)]
    names = ["ai_prob", "score_std", "count", "water", "alpha"]
    if wet is not None:
        # 규칙식 water 는 견줘 볼 수 있게 남기고, 모델 수면을 한 밴드 더 붙인다
        bands.append(np.where(cov, wet, np.nan))
        names.append("ai_wet")
    raster.write(paths.prob_tif(date, out_root), bands, names,
                 e0, n1, res, nodata=float("nan"))

    meta = {"date": date, "res": res, "plane_z": z, "used": int(mo["used"]),
            "frames_source": "v1", "blend": mo.get("blend"), "clip": mo.get("clip"),
            "model": {"run": model.run, "ckpt": model.ckpt, "arch": model.arch,
                      "base": model.base, "tau_ckpt": model.tau, "tta": model.tta,
                      "tile": model.tile, "overlap": model.overlap},
            "frames_inferred": model.n_run, "frames_cached": model.n_hit,
            "grid": grid, "origin_utm": [float(e0), float(n1)], "crs": raster.UTM,
            "from_v5_meta": os.path.abspath(mp)}
    with open(paths.ai_meta_json(date, out_root), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return meta


# ── ② 게이트 ─────────────────────────────────────────────────────────
def _read(path):
    import rasterio
    with rasterio.open(path) as s:
        return s.read().astype(np.float32), s.transform


def gate(date, tau, out_root=SRC_OUT, log=print):
    """ai_prob.tif × score.tif → ai.tif.  값은 NDCI, 자르는 것은 모델이다."""
    pp, sp = paths.prob_tif(date, out_root), paths.score_tif(date, out_root)
    for p in (pp, sp):
        if not os.path.exists(p):
            raise SystemExit("%s 가 없습니다." % p)
    a, T = _read(pp)
    b, T2 = _read(sp)
    if a.shape[1:] != b.shape[1:] or tuple(T)[:6] != tuple(T2)[:6]:
        raise SystemExit("ai_prob.tif 와 score.tif 의 격자가 다릅니다 — 다시 구우십시오.")

    prob = a[0]
    ndci, std, cnt, water, alpha = b
    # 4클래스 모델이 수면을 스스로 가르면 그것을 쓴다 — NDWI 물마스크가 스컴을 육지로
    # 버리는 것이 이 파이프라인의 원래 실패였다 (docs/MAPPING.md · 23~35쪽 근거).
    src_water = "규칙식 NDWI"
    if a.shape[0] >= 6 and np.isfinite(a[5]).any():
        water = np.where(np.isfinite(a[5]), (a[5] > 0.5).astype(np.float32), water)
        src_water = "모델 (1 − p 육지)"
    on = np.isfinite(prob) & (prob > tau)
    ai = np.where(on & np.isfinite(ndci), ndci, np.nan).astype(np.float32)

    # 밴드 배치는 굽기 규약 그대로다 (greenalgae/service/index/raster.py:BANDS). 산포·겹침·물·피복은
    # **NDCI 쪽 값을 그대로** 쓴다 — 값이 NDCI 이므로 그 값의 산포가 산포다.
    raster.write(paths.ai_tif(date, out_root), [ai, std, cnt, water, alpha],
                 ["ai", "score_std", "count", "water", "alpha"],
                 T.c, T.f, abs(T.a), nodata=float("nan"))

    wet = (water > 0.5) & (alpha > 0)
    px_ha = abs(T.a) * abs(T.e) / 10000.0
    n_wet = int(wet.sum())
    n_on = int((on & wet).sum())
    n_rule = int((wet & np.isfinite(ndci) & (ndci > -0.03)).sum())
    both = int((on & wet & (ndci > -0.03)).sum())
    uni = n_on + n_rule - both
    log("      수면 판단 — %s" % src_water)
    log("      수면 %.1f ha · 모델 녹조 %.1f ha (%.1f%%) · 규칙식(NDCI>−0.03) %.1f ha (%.1f%%)"
        % (n_wet * px_ha, n_on * px_ha, 100.0 * n_on / max(n_wet, 1),
           n_rule * px_ha, 100.0 * n_rule / max(n_wet, 1)))
    log("      두 판정이 같이 짚은 곳 %.1f ha · IoU %.3f"
        % (both * px_ha, both / max(uni, 1)))
    v = ai[np.isfinite(ai)]
    if v.size:
        log("      모델이 녹조라 한 곳의 NDCI  p50 %+.4f · p90 %+.4f"
            % (np.median(v), np.percentile(v, 90)))
    return {"tau": float(tau), "water_src": src_water, "water_ha": round(n_wet * px_ha, 2),
            "ai_ha": round(n_on * px_ha, 2), "rule_ha": round(n_rule * px_ha, 2),
            "both_ha": round(both * px_ha, 2), "iou": round(both / max(uni, 1), 3)}


# ── 한 날 ────────────────────────────────────────────────────────────
def run_one(date, ckpt=CKPT, tau=None, tta=False, regate=False, cache=True,
            out_root=SRC_OUT, sfm_dir=SFM_DIR, log=print):
    t0 = time.time()
    log("\n%s" % ("=" * 60))
    log("  %s — v1 1차 학습모델 판정" % date)
    log("=" * 60)

    have = os.path.exists(paths.prob_tif(date, out_root))
    if regate and not have:
        raise SystemExit("%s — ai_prob.tif 가 없어 --regate 할 것이 없습니다." % date)

    model = None
    if not (regate and have):
        model = Model(ckpt, tta=tta, date=date, cache=cache, log=log)
        bake(date, model, out_root=out_root, sfm_dir=sfm_dir, log=log)
    else:
        log("[1/4] 확률은 그대로 두고 문턱만 다시 적용합니다 (ai_prob.tif)")

    t = tau if tau is not None else (model.tau if model else _tau_of(date, out_root))
    log("[4/4] 게이트 — 확률 > %.2f 인 곳의 NDCI" % t)
    st = gate(date, t, out_root=out_root, log=log)

    # 게이트 문턱은 판정의 일부다 — 어느 값으로 잘랐는지 굽기 기록에 남긴다.
    mp = paths.ai_meta_json(date, out_root)
    if os.path.exists(mp):
        with open(mp, encoding="utf-8") as f:
            m = json.load(f)
        m["gate"] = st
        with open(mp, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=2)
    log("\n  %s  ({}s)".format(int(time.time() - t0)) % paths.ai_tif(date, out_root))
    return st


def _tau_of(date, out_root):
    """--regate 인데 모델을 안 띄웠을 때 — 지난번에 쓴 τ 를 굽기 기록에서 찾는다."""
    p = paths.ai_meta_json(date, out_root)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            m = json.load(f)
        return float((m.get("gate") or {}).get("tau") or m["model"]["tau_ckpt"])
    raise SystemExit("τ 를 알 수 없습니다 — --tau 로 주십시오.")


def bakeable(out_root=SRC_OUT):
    from greenalgae.paths import dates_in
    return [d for d in dates_in(out_root)
            if os.path.exists(paths.score_tif(d, out_root))]


def main():
    ap = argparse.ArgumentParser(
        description="v1 1차 학습모델로 녹조를 판정해 굽기 폴더에 ai.tif 를 넣는다")
    ap.add_argument("dates", nargs="*", help="촬영일 YYYYMMDD (없으면 --all)")
    ap.add_argument("--all", action="store_true", help="굽기가 끝난 촬영일 전부")
    ap.add_argument("--ckpt", default=CKPT, help="체크포인트 (기본 runs/unet2/best.pt)")
    ap.add_argument("--tau", type=float, default=None,
                    help="게이트 문턱. 생략하면 체크포인트에 저장된 값")
    ap.add_argument("--tta", action="store_true", help="뒤집기 4종 평균 (4배 느리다)")
    ap.add_argument("--regate", action="store_true",
                    help="다시 안 굽고 ai_prob.tif 에 문턱만 다시 적용")
    ap.add_argument("--no-cache", action="store_true", help="프레임 확률을 캐시하지 않는다")
    ap.add_argument("--out", default=SRC_OUT, help="굽기 폴더 (기본 greenalgae/out)")
    ap.add_argument("--sfm-dir", default=SFM_DIR)
    a = ap.parse_args()
    paths.use_stdout_utf8()

    dates = a.dates or (bakeable(a.out) if a.all else [])
    if not dates:
        raise SystemExit("촬영일을 주거나 --all 을 쓰십시오. 구울 수 있는 날: %s"
                         % (", ".join(bakeable(a.out)) or "없음 — 먼저 greenalgae/build.py"))
    for d in dates:
        run_one(d, ckpt=a.ckpt, tau=a.tau, tta=a.tta, regate=a.regate,
                cache=not a.no_cache, out_root=a.out, sfm_dir=a.sfm_dir)
    print("\n  다음:  python greenalgae/index.py --primary ai   (색인·경보) → python web/serve.py --primary ai")


if __name__ == "__main__":
    main()
