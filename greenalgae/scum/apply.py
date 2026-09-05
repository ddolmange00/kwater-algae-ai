# -*- coding: utf-8 -*-
"""⑤ 후처리 진입점 — 놓친 스컴을 판정에 심고 색인을 다시 굽는다.

    python greenalgae/scum/apply.py 20220831
    python greenalgae/scum/apply.py --all --no-build
    python greenalgae/scum/apply.py 20220831 --restore      후처리 이전으로 되돌린다

한 명령이 하는 일:

    ① 그날 굽기 읽기      greenalgae/out/<날짜>/{map_rgb, score, ai}.tif
    ② 호수마스크 맞추기   격자가 다르면 좌표 기준 재투영
    ③ 스컴 찾기           흰 스컴 · 조류 매트 ∩ 호수 − 날짜별 제외   (scum/detect.py)
    ④ 판정에 심기         판정이 **비워 둔 흰 구멍만** 채운다 (히트맵은 그대로)
    ⑤ 색인·경보 재빌드    greenalgae/index.py --primary ai

왜 AI 판정에만 심나
────
경보와 출동 지시는 주 판정 하나를 따른다 (`service/methods.py`). 스컴 후처리는 그 주
판정이 AI 일 때를 위한 것이다 — 규칙식(score.tif)은 K-water 공식 방식 그대로 두어야
"기존이 놓친 것을 우리가 잡는다" 를 나란히 놓고 보일 수 있다. 대조군을 고치면 대조가
아니다.

값을 NDCI 로 넣지 않는 이유
────
스컴의 실제 NDCI 는 ~0 이다. 그대로 넣으면 화면에서 다시 '약함(흰색)'이 된다. 그래서
**지수값이 아니라 '짙은 스컴' 이라는 깃발**로 심각값(`paths.SCUM_VALUE`)을 준다. 그
대가로 스컴 안의 농도 차이는 없다 — 균일한 심각이다. 정직하게 말해 그것이 한계다
(`docs/SCUM.md` §한계).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from greenalgae import paths, raster                             # noqa: E402
from greenalgae.console import use_stdout_utf8                   # noqa: E402
from greenalgae.scum import detect, excludes, mask               # noqa: E402


def _need(*ps):
    for p in ps:
        if not os.path.exists(p):
            raise SystemExit(
                "없음: %s\n  → 이 촬영일을 먼저 구워야 합니다:\n"
                "       python greenalgae/build.py <날짜>          ①③ 굽기\n"
                "       python greenalgae/detect/infer.py <날짜>   ④ AI 판정" % p)


def restore(date, log=print):
    """후처리 이전 판정으로 되돌린다."""
    orig, ai = paths.ai_orig_tif(date), paths.ai_tif(date)
    if not os.path.exists(orig):
        log("  %s — 후처리한 적이 없습니다 (ai_orig.tif 없음)." % date)
        return False
    shutil.copy(orig, ai)
    # ai_orig 도 지운다 — 되돌린 뒤에는 ai.tif 와 바이트 동일이라 정보가 없고,
    # 남겨두면 원클릭의 "스컴 완료" 판정(ai_orig 존재)이 참으로 남아 후처리를
    # 영영 건너뛴다. 완료 표식은 scum.tif 하나다.
    for p in (paths.scum_tif(date), orig):
        if os.path.exists(p):
            os.remove(p)
    log("  %s — ai.tif 를 원본으로 되돌렸습니다." % date)
    return True


def inputs(date):
    """그날 굽기에서 검출이 먹는 것 — (rgb, valid, water, ref, ndci, count). 없으면 SystemExit.

    ndci·count 는 2026-09-03 게이트(detect.find ①'·①'')가 먹는다 — 같은 score.tif 다.

    `run_one` 과 `delta.py` 가 같은 것을 읽어야 한다 — 마스크를 바꿨을 때의 증감을 실제
    후처리와 **같은 입력**으로 재야 안전장치가 된다.
    """
    import tifffile

    rgb_path, score_path = (os.path.join(paths.out_dir(date), f)
                            for f in ("map_rgb.tif", "score.tif"))
    _need(rgb_path, score_path)
    ref = raster.grid(score_path)

    # 유효영역 — 굽기가 실제로 값을 채운 곳. score 의 피복(alpha)과 RGB 피복을 같이 본다.
    sc = tifffile.imread(score_path)
    ndci, count, water, alpha = sc[..., 0], sc[..., 2], sc[..., 3] > 0.5, sc[..., 4]
    valid = np.isfinite(ndci) & (alpha > 0)
    rgb = tifffile.imread(rgb_path).astype(np.float32)
    if rgb.shape[-1] >= 4:
        valid &= rgb[..., 3] > 0
    return rgb, valid, water, ref, ndci, count


def water_area(water, res, shore_m=None, log=print):
    """스컴을 찾을 범위 — **모델이 물이라 한 곳에서 경계로부터 조금 물러선 안쪽.**

    예전에는 사람이 그린 호수 마스크(`fixed/<지역>/lake_mask.tif`)를 썼다. 안 쓰는 이유 셋
    (2026-09-05):

      · 수역마다 사람이 다시 그려야 한다 — 낙동강이 들어오면 그때 또 그린다.
      · 수위가 바뀌면 낡는다. 그 날 물이 아니라 **그린 날의 물**을 쓰게 된다.
      · 4-클래스 모델이 이미 물·육지를 가른다. 사람이 한 번 더 그릴 이유가 없다.

    남는 문제는 **경계 혼합화소** 하나다. 물가 한 줄은 물과 육지가 섞여 밝게 뜨고 흰기
    문턱을 넘어 스컴으로 잡힌다(실측 20231006: 물가를 따라 실선 0.28 ha). 경계에서
    `SCUM_SHORE_M` 만큼 물러서면 그 줄만 빠진다.

    실측(24 촬영일 합계) — 물림 폭을 바꿔 가며 옛 호수마스크와 견준 것:

        모델 물만 21.3 ha │ 1 m 19.3 │ **2 m 18.0** │ 3 m 17.0 │ 5 m 15.3 │ 8 m 13.6
        옛 호수마스크 18.6 ha            ← 2 m 가 0.58 ha(3 %) 차이로 가장 가깝다

    5 m 이상은 만 안쪽 진짜 덩어리까지 깎는다(20220812: 4.81 → 3.88 ha). 1 m 는 물가
    한 줄을 못 다 뺀다. 그래서 2 m — 1 m 격자에서 두 화소다.
    """
    from scipy import ndimage
    m = paths.SCUM_SHORE_M if shore_m is None else float(shore_m)
    if m <= 0:
        return water
    dist = ndimage.distance_transform_edt(water) * float(res)
    inner = water & (dist > m)
    if log:
        log("      스컴 범위 — 모델 물에서 물가 %.0f m 안쪽 (%.1f → %.1f ha)"
            % (m, water.sum() * res * res / 1e4, inner.sum() * res * res / 1e4))
    return inner


def lake_body(water, res, shore_m=None, log=print):
    """**매트**를 찾을 범위 — 물 덩어리에서 안쪽 구멍을 메운 것.

    `find_mat` 은 「물마스크가 뺀 곳(¬water)이면서 호수 안」을 본다. 수면에 뜬 조류 매트는
    NIR 이 튀어 물마스크가 육지로 밀어내는데, 그 자리가 바로 매트다. 그래서 이 영역은
    **물이 아닌 화소를 품어야** 한다.

    ⚠ `water_area()`(물 경계 물림)를 여기 그대로 쓰면 안 된다 — 그것은 물의 부분집합이라
    `¬water ∩ 영역` 이 **공집합**이 되어 매트가 24 촬영일 내내 0.00 ha 로 나온다
    (2026-09-05 실측 · 내가 낸 결함이다. 흰 스컴은 `lake` 를 「가둘 울타리」로만 쓰지만
    매트는 「물이 아닌 곳」을 찾으므로 같은 영역을 쓸 수 없다).

    구멍 메우기(`binary_fill_holes`)면 된다 — 물에 둘러싸인 비-물 조각이 영역에 들어오고,
    바깥 육지는 안 들어온다. 사람이 그린 호수 마스크가 하던 일을 그 날 물이 대신한다.
    """
    from scipy import ndimage
    m = paths.SCUM_SHORE_M if shore_m is None else float(shore_m)
    body = ndimage.binary_fill_holes(water)
    if m > 0:
        body = body & (ndimage.distance_transform_edt(body) * float(res) > m)
    if log:
        px = res * res / 1e4
        log("      매트 범위 — 물 덩어리 구멍 메움 (%.1f ha · 그중 물 아닌 곳 %.2f ha)"
            % (body.sum() * px, (body & ~water).sum() * px))
    return body


def land_mask(date, ref, t=None, log=print):
    """모델이 육지라고 본 곳 — `ai_prob.tif` 의 `ai_land` 밴드. 없으면 None.

    4클래스 모델로 판정한 날만 있다. 이진 모델·옛 산출물에는 그 밴드가 없어 None 이고,
    그때는 호수 마스크 하나로 돌아간다 (없는 것을 지어내지 않는다).
    """
    import rasterio

    p = paths.prob_tif(date)
    if not os.path.exists(p):
        return None
    try:
        with rasterio.open(p) as s:
            names = [(s.descriptions[i] or "") for i in range(s.count)]
            if "ai_land" not in names:
                return None
            band = names.index("ai_land") + 1
            if (s.height, s.width) != (ref[3], ref[4]):
                return None
            a = s.read(band).astype(np.float32)
    except Exception as exc:
        log("      ⚠ 육지 층을 못 읽었습니다 — 마스크만 씁니다 (%s)" % exc)
        return None
    thr = paths.SCUM_LAND if t is None else t
    m = np.isfinite(a) & (a >= thr)
    log("      스컴 게이트 — 모델이 육지라 한 곳 %.2f ha 제외 (확률 ≥ %.2f)"
        % (m.sum() * ref[0] * ref[0] / 1e4, thr))
    return m


def find_all(date, rgb, valid, water, lake, ref, white=None, exg=None, mat=True, land=None,
             ndci=None, count=None, mat_area=None):
    """흰 스컴 · 조류 매트 · 날짜별 제외 → {"scum", "mat", "ex", "all"} (전부 bool (H,W)).

    `all = (scum ∪ mat) − ex` 가 판정에 심는 것이다. 나눠 돌려주는 것은 델타 표가
    흰 스컴과 매트를 따로 보여야 해서다 — 마스크를 깎으면 먼저 죽는 쪽이 매트다.
    """
    # 흰색 눈금의 기준은 **물**이다 — "물보다 얼마나 밝은가". 커버리지 전체(육지 포함)로
    # 재면 나대지·지붕이 눈금 위쪽을 정해 수면 위 스컴이 눌린다(detect.whiteness 머리말).
    base = (lake & water) if lake is not None else water
    # 문턱은 **그 날 물 분포의 이상치**다 — 고정 숫자가 아니다(detect.outlier_t). 여기서
    # 미리 뽑아 두는 것은 `scum_meta.json` 에 그 날 실제로 쓴 값과 근거를 남기기 위해서다.
    wt, wi = ((float(white), {"t": float(white), "basis": "manual"}) if white is not None
              else detect.white_threshold(rgb, valid, base))
    et, ei = ((float(exg), {"t": float(exg), "basis": "manual"}) if exg is not None
              else detect.mat_threshold(rgb, valid, water,
                                        lake if mat_area is None else mat_area))
    # 분광 게이트 — 흰 후보가 물보다 유별나게 붉어야(NDCI) 스컴이다. 밝기만 같은 글린트·
    # 연무를 여기서 거른다(detect.find 머리말 실측). ndci 를 안 주면(옛 호출) 게이트 없음.
    nt, ni = ((None, {"basis": "none"}) if ndci is None
              else detect.ndci_threshold(ndci, base & valid))
    scum = detect.find(rgb, valid, lake=lake, ref=base, land=land, white_t=wt,
                       ndci=ndci, ndci_t=nt, count=count)
    # 매트 — 흰 스컴과 같은 이유로 빠지지만 희지 않고 진한 초록이라 규칙이 다르다.
    m = (detect.find_mat(rgb, valid, water,
                         lake=(lake if mat_area is None else mat_area),
                         land=land, exg_t=et, count=count)
         if mat else np.zeros_like(scum))
    # 날짜별 제외 — 물인데 그 날만 퇴적물·부유물이었던 자리. 마스크는 건드리지 않는다
    # (`greenalgae/scum/excludes.py` 머리말). 원본 판정에서 늘 다시 적용하므로 지우면 돌아온다.
    ex = excludes.mask_for(date, ref)
    both = scum | m
    return {"scum": scum, "mat": m, "ex": ex, "all": both if ex is None else both & ~ex,
            "white_t": wi, "exg_t": ei, "ndci_t": ni,
            "min_count": None if count is None else paths.SCUM_MIN_COUNT}


def run_one(date, white=None, value=None, region=None, exg=None, mat=True, log=print,
            mark_only=False):
    """한 촬영일. 되찾은 면적(ha)을 돌려준다.

    `mark_only` 면 **판정(ai.tif)을 건드리지 않고 `scum.tif` 만 남긴다** (2026-09-05).
    심어 보니 24 일 통틀어 1.3 ha 밖에 안 늘었다 — 스컴이 나는 자리를 AI 가 이미
    녹조로 그리고 있었다. 그래도 「이 구역에 스컴이 떴다」는 수거·방제 우선순위를
    바꾸므로, 면적은 그대로 두고 구역 카드에 표시만 한다 (index/zones.py).
    """
    import tifffile

    ai_path, orig = paths.ai_tif(date), paths.ai_orig_tif(date)
    _need(ai_path)
    rgb, valid, water, ref, ndci, count = inputs(date)
    res, e0, n1, H, W = ref
    px_ha = res * res / 1e4

    if not mark_only and not os.path.exists(orig):   # 최초 한 번만. 이후엔 늘 원본에서 다시.
        shutil.copy(ai_path, orig)
        log("      원본 백업 → ai_orig.tif")

    lake = water_area(water, res, log=log)

    mat_area = lake_body(water, res, log=log) if mat else None
    land = land_mask(date, ref, log=log)          # 스컴 게이트 (4클래스 모델 판정일 때만)
    f = find_all(date, rgb, valid, water, lake, ref, white, exg, mat, land=land,
                 ndci=ndci, count=count, mat_area=mat_area)
    log("      스컴 게이트 — NDCI ≥ %s (물 중앙 %s + %s×σ %s) · 프레임 ≥ %d장"
        % (f["ndci_t"].get("t"), f["ndci_t"].get("med"), f["ndci_t"].get("k"),
           f["ndci_t"].get("sigma"), f["min_count"]))
    log("      흰 스컴 %.2f ha" % (f["scum"].sum() * px_ha))
    if mat:
        log("      조류 매트 %.2f ha" % (f["mat"].sum() * px_ha))
    if f["ex"] is not None:
        log("      날짜별 제외 %d건 — %.2f ha 뺐습니다"
            % (len(excludes.for_date(date)), ((f["scum"] | f["mat"]) & f["ex"]).sum() * px_ha))
    scum = f["all"]

    # ── 심기 — 판정이 **비워 둔 곳만** 채운다 (규칙은 detect.overlay 한 곳) ──
    if mark_only:
        # 판정은 그대로 둔다 — 문턱을 정할 때 심어 둔 0.40 이 물 분포에 섞이지 않아
        # 몇 번을 돌려도 같은 결과가 나온다(심는 모드의 재실행 비멱등 문제도 사라진다).
        _write_kind(paths.scum_tif(date), scum, f["mat"], e0, n1, res,
                    filled=np.zeros_like(scum))
        # 기록도 여기서 남긴다 — 안 남기면 `scum_meta.json` 이 **옛 실행 것으로 남아**
        # 지금 쓴 문턱과 어긋난다(2026-09-05 실측: 매트 문턱을 고쳤는데 meta 는 n=0 인
        # 옛 값이었다). 감사 기록이 실행과 갈리면 없느니만 못하다.
        _write_meta(date, f, rgb, valid, paths.SCUM_VALUE if value is None else value,
                    mat, 0.0, mark_only=True)
        log("      표시만 — 판정은 손대지 않았습니다 (scum.tif · scum_meta.json 만 남김)")
        return 0.0

    ai = tifffile.imread(orig).astype(np.float32)       # 항상 원본에서 (몇 번을 돌려도 같다)
    judged = np.isfinite(ai[..., 0]) & (ai[..., 3] > 0.5) & (ai[..., 4] > 0)
    v = paths.SCUM_VALUE if value is None else value
    (aiv, std, cnt, wat, alp), fill = detect.overlay(
        [ai[..., i] for i in range(5)], scum, v)

    raster.write(ai_path, [aiv, std, cnt, wat, alp],
                 ["ai", "score_std", "count", "water", "alpha"],
                 e0, n1, res, nodata=float("nan"))
    # scum.tif 는 **스컴으로 본 곳 전부**를 남기되 심은 것과 갈라 적는다.
    #   1 흰 스컴(심음) · 2 매트(심음) · 3 흰 스컴(판정이 이미 그림) · 4 매트(이미 그림)
    # 둘을 갈라야 "이것은 스컴이다"(수거 대상)와 "판정을 고쳤다"(되찾은 양)를 따로 셀 수
    # 있다. 한 벌로 두면 AI 가 이미 그린 넓은 스컴이 「일반 녹조」로 분류된다
    # (실측 20230904: 후보 25.8 ha 중 20.6 ha 가 이미 판정돼 스컴에서 빠졌다).
    _write_kind(paths.scum_tif(date), scum, f["mat"], e0, n1, res, filled=fill)
    got = fill.sum() * px_ha
    _write_meta(date, f, rgb, valid, v, mat, got)
    log("      되찾음 %.1f ha → 판정값 %.2f (심각) · 기존 히트맵 %.1f ha 는 그대로"
        % (got, v, judged.sum() * px_ha))
    return got


def _write_meta(date, f, rgb, valid, value, mat, got, mark_only=False):
    """재현·감사 기록 — 어떤 임계·눈금으로 잡았는지. 화면(설정·스컴)이 상수를 보여줄 때
    실제 실행값과 대조할 수 있는 유일한 근거다 (--white/--value 재정의 실행 포함)."""
    import json as _json
    import time as _time
    _, _, stretch = detect.whiteness(rgb, valid)
    meta_p = os.path.join(paths.out_dir(date), "scum_meta.json")
    with open(meta_p, "w", encoding="utf-8") as mf:
        _json.dump({"date": date, "at": _time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "mark_only": bool(mark_only),
                    # 문턱은 날마다 다르다 — 쓴 값과 그 근거(중앙값·강건σ·K)를 같이 남긴다
                    "white_t": f["white_t"], "exg_t": f["exg_t"],
                    "ndci_t": f["ndci_t"], "min_count": f["min_count"],
                    "value": value, "mat": bool(mat),
                    "stretch_2_98": stretch,
                    "filled_ha": round(float(got), 3)}, mf, ensure_ascii=False, indent=1)


def _write_kind(path, scum, mat, e0, n1, res, filled=None):
    """scum.tif — 스컴으로 본 곳. `read_mask` 는 >0 으로 읽으니 예전과 같다.

        0 없음
        1 흰 스컴 (심음)          3 흰 스컴 (판정이 이미 그림)
        2 조류 매트 (심음)        4 조류 매트 (판정이 이미 그림)

    종류를 남기는 것은 `delta.py` 가 마스크를 고쳤을 때 흰 스컴과 매트의 증감을 따로 재기
    때문이다 (매트가 먼저 죽는다 — delta.py 머리말).

    1·2 와 3·4 를 가르는 이유는 **묻는 질문이 둘**이라서다 — "이것이 스컴인가"(수거 대상
    이니 물가 침식 면제·종류 표시)와 "판정을 고쳤나"(후처리가 되찾은 양). 한 벌로 두면
    AI 가 이미 녹조로 그린 넓은 스컴이 스컴으로 안 보인다 (build._scum_masks 머리말).
    """
    import rasterio
    from rasterio.transform import Affine

    on = scum if filled is None else (scum | filled)
    is_mat = mat & on
    kind = np.where(is_mat, 2, np.where(on, 1, 0)).astype(np.uint8)
    if filled is not None:                      # 심지 않은 곳(판정이 이미 그림)은 +2
        kind = np.where(on & ~filled, kind + 2, kind).astype(np.uint8)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", height=kind.shape[0], width=kind.shape[1], count=1,
                       dtype="uint8", crs=paths.UTM, transform=Affine(res, 0.0, e0, 0.0, -res, n1),
                       compress="deflate", nodata=0) as d:
        d.write(kind, 1)


def rebuild(log=print):
    """색인·경보를 AI 주 판정으로 다시 굽는다 — 화면이 읽는 것은 색인이다."""
    py = os.path.join(paths.ROOT, ".venv", "Scripts", "python.exe")
    if not os.path.exists(py):
        py = sys.executable
    cmd = [py, os.path.join("greenalgae", "index.py"), "--all", "--primary", "ai"]
    log("  색인·경보 재빌드 — %s" % " ".join(cmd[1:]))
    r = subprocess.run(cmd, cwd=paths.ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    for line in (r.stdout or "").splitlines():
        if any(k in line for k in ("사건", "됐습니다", "심각")):
            log("    " + line.strip())
    if r.returncode != 0:
        log("  [경고] 재빌드 실패:\n" + (r.stderr or "")[-800:])
    return r.returncode == 0


def main():
    use_stdout_utf8()
    ap = argparse.ArgumentParser(description="놓친 스컴 후처리 — 판정에 심고 색인 재빌드")
    ap.add_argument("dates", nargs="*", help="촬영일 (없으면 --all)")
    ap.add_argument("--all", action="store_true", help="판정이 있는 촬영일 전부")
    ap.add_argument("--white", type=float, default=None,
                    help="흰색 임계를 직접 고정 (기본은 그 날 물 분포의 중앙값 + %.1f×강건σ)"
                         % paths.SCUM_K)
    ap.add_argument("--value", type=float, default=None,
                    help="스컴에 넣을 판정값 (기본 %.2f)" % paths.SCUM_VALUE)
    ap.add_argument("--region", default=None, help="고정마스크 지역 (기본 %s)" % paths.REGION)
    ap.add_argument("--exg", type=float, default=None,
                    help="매트 초록우세도 임계를 직접 고정 (기본은 같은 방식의 이상치 문턱)")
    ap.add_argument("--no-mat", action="store_true",
                    help="조류 매트 검출을 끈다 (흰 스컴만)")
    ap.add_argument("--mark-only", action="store_true",
                    help="판정은 손대지 않고 scum.tif 만 남긴다 (구역 카드 표시용 · 기본 권장)")
    ap.add_argument("--restore", action="store_true", help="후처리 이전으로 되돌린다")
    ap.add_argument("--no-build", action="store_true", help="색인 재빌드 생략")
    a = ap.parse_args()

    dates = a.dates
    if not dates:
        if not a.all:
            ap.error("촬영일을 주거나 --all 을 쓰십시오.")
        dates = [d for d in paths.dates_in(paths.SRC_OUT)
                 if os.path.exists(paths.ai_tif(d))]
    if not dates:
        raise SystemExit("AI 판정이 있는 촬영일이 없습니다 — python greenalgae/detect/infer.py <날짜>")

    touched = False
    for d in dates:
        print("  %s" % d)
        touched |= restore(d) if a.restore else (
            run_one(d, a.white, a.value, a.region, a.exg, not a.no_mat,
                    mark_only=a.mark_only) >= 0)

    if a.no_build or not touched:
        print("\n  색인 재빌드 생략 — 수동:  python greenalgae/index.py --all --primary ai")
        return
    print("")
    if rebuild():
        print("\n  됐습니다 —  python v9/serve.py --primary ai   (또는 녹조누리.bat ai)")


if __name__ == "__main__":
    main()
