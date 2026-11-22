# -*- coding: utf-8 -*-
"""K-water All.tif 와 우리 ODM 정사영상을 **같은 잣대로** 비교한다.

    # ① 규칙 기준선 — 학습 없이 NDCI 만으로 얼마나 나오나 (모델의 판정 기준선)
    uv run python src/scripts/compare_sources.py --what rule

    # ② 장면 판별력 AUC — 라벨을 일부러 밀어본 대조군 포함
    uv run python src/scripts/compare_sources.py --what auc

    # ③ 학습 텐서 진단 — 모델이 실제로 보는 입력의 효과크기
    uv run python src/scripts/compare_sources.py --what tiles

왜 이 도구가 필요한가 (2026-08-11)
---------------------------------
우리 ODM 으로 학습한 모델이 val IoU 0.1924 에 그쳤다(All.tif 학습본 0.5300).
"영상이 나쁜 것"인지 "학습이 실패한 것"인지는 **학습 없는 규칙 기준선**을
같은 소스에서 재봐야 갈린다.

    규칙(ODM) ≫ 모델(ODM)   → 학습 문제 (고칠 수 있다)
    규칙(ODM) ≈ 모델(ODM)   → 영상의 정보 한계 (정사영상을 고쳐야 한다)

실측 결과 (녹조 있는 11일 평균)

    소스           규칙(NDCI)   모델      모델÷규칙
    All.tif        0.4333      0.4909    1.13배  ✅ 규칙을 넘었다
    우리 ODM        0.2739      0.1924    0.70배  ❌ 규칙보다 못하다   ← 학습 문제

→ v2 의 성공 기준은 IoU 절대값이 아니라 **0.2739 초과**다.

⚠️ 라벨(greenalgae)은 K-water 가 자기 처리본에서 만든 것이라 All.tif 의 아티팩트를
   공유한다. All.tif 가 유리한 것은 그 결합 때문이기도 하다 —
   **최종 평가의 심급은 라벨이 아니라 AI Hub 실측점**이어야 한다.
"""
import argparse
import json
import os
import sys

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import make_tiles as mt                                        # noqa: E402  규약 재사용

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJ = mt.PROJ
ODM = os.path.join(PROJ, "data", "03_derived", "ortho_odm")
AO = os.path.join(PROJ, "data", "03_derived", "algae")      # algae_ortho 산출
OUT_DIR = os.path.join(PROJ, "data", "03_derived")

GOOD = ["20220812", "20220819", "20220831", "20220916", "20220920",
        "20221005", "20221011", "20221013", "20221017", "20221019",
        "20230831", "20230904", "20230907", "20230910", "20230914",
        "20230919", "20230922", "20231006", "20231009", "20231012"]

CELL_M = 9.2                       # 라벨 격자 (make_tiles.GRID 와 같은 크기)
WL = np.array([475.0, 560.0, 668.0, 717.0, 842.0])
# 소스별 밴드 순서 → 표준 Blue,Green,Red,RedEdge,NIR
ORDER = {"all": [1, 2, 3, 4, 5], "odm": [3, 2, 1, 5, 4]}


def src_path(date, src):
    if src == "all":
        return mt.anal(date, "All.tif")
    if src == "ao":
        return os.path.join(AO, date, "score.tif")
    return os.path.join(ODM, f"{date}_odm.tif")


def nd(x, y):
    d = x + y
    return np.where(np.abs(d) > 1e-12, (x - y) / np.where(d == 0, 1, d), 0.0)


def kw_label(date):
    """K-water 격자에서 만든 라벨 (§6-3 규약) 과 그 격자 정보."""
    with rasterio.open(mt.anal(date, "greenalgae.tif")) as sg:
        ga = np.nan_to_num(sg.read(1).astype(np.float32))
        tr, crs = sg.transform, sg.crs
    with rasterio.open(mt.anal(date, "ndwi_b.tif")) as sw:
        wt = sw.read(1) > mt.WATER_DN
    lab, info = mt.scene_label(ga, wt)
    return lab, tr, crs, info


def label_on(date, shape, tr, crs, shift_m=0.0):
    """K-water 격자의 라벨을 임의 격자에 올린다. shift_m 은 오정합 대조군용."""
    lab_f, ltr, lcrs, info = kw_label(date)
    if shift_m:                       # 오정합 대조군 — 라벨을 동쪽으로 shift_m 민다
        d = shift_m / (111_000.0 * np.cos(np.deg2rad(36.43))) if lcrs.to_epsg() == 4326 \
            else shift_m
        ltr = rasterio.Affine(ltr.a, ltr.b, ltr.c + d, ltr.d, ltr.e, ltr.f)
    lab = np.full(shape, mt.IGNORE, np.uint8)
    reproject(lab_f, lab, src_transform=ltr, src_crs=lcrs, dst_transform=tr, dst_crs=crs,
              resampling=Resampling.nearest, src_nodata=mt.IGNORE, dst_nodata=mt.IGNORE)
    del lab_f
    return lab, info


def load_ao(date, ds=1, shift_m=0.0):
    """algae_ortho 산출(score.tif)에서 합성 NDCI·물마스크를 **그대로** 읽는다.

    All/ODM 과 결정적으로 다른 점 — NDCI 를 여기서 계산하지 않는다.
    algae_ortho 는 프레임별 NDCI 를 내고 그것을 합성하므로 평가 대상은
    **산출물 자체**다 (그게 서비스가 실제로 내보내는 값이다).
    물마스크도 같은 규약(NDWI>0 다수결)이라 잣대가 어긋나지 않는다.
    """
    p = src_path(date, "ao")
    if not os.path.exists(p):
        return None
    with rasterio.open(p) as s:
        names = list(s.descriptions)
        if not all(n in names for n in ("ndci", "water", "alpha")):
            return None
        h, w = s.height // ds, s.width // ds

        def rd(nm):
            return s.read(names.index(nm) + 1, out_shape=(h, w),
                          resampling=Resampling.average).astype(np.float32)

        score, wat, alpha = rd("ndci"), rd("water"), rd("alpha")
        tr = s.transform * s.transform.scale(s.width / w, s.height / h)
        crs = s.crs
        gsd = abs(tr.a)
    lab, info = label_on(date, (h, w), tr, crs, shift_m)
    m = (alpha > 0) & (wat > 0.5) & np.isfinite(score) & (lab != mt.IGNORE)
    return score, lab, m, gsd, info


def load(date, src, ds=2, shift_m=0.0):
    """소스 5밴드 + 라벨을 같은 격자에 올린다. shift_m 은 라벨을 일부러 미는 양."""
    p = src_path(date, src)
    if not os.path.exists(p):
        return None
    with rasterio.open(p) as s:
        h, w = s.height // ds, s.width // ds
        b = np.stack([s.read(i, out_shape=(h, w), resampling=Resampling.average)
                      for i in ORDER[src]]).astype(np.float32)
        alpha = (s.read(s.count, out_shape=(h, w), resampling=Resampling.average)
                 if s.count >= 6 else None)
        tr = s.transform * s.transform.scale(s.width / w, s.height / h)
        crs = s.crs
        deg = bool(crs and crs.to_epsg() == 4326)
        gsd = abs(tr.a) * (111_000.0 * np.cos(np.deg2rad(36.43)) if deg else 1.0)
    ok = np.isfinite(b).all(0) & (np.abs(b) < 10).all(0) & (b != mt.NODATA).all(0)
    if alpha is not None:
        ok &= alpha > 0

    lab, info = label_on(date, (h, w), tr, crs, shift_m)
    m = ok & (nd(b[1], b[4]) > 0) & (lab != mt.IGNORE)
    return b, lab, m, gsd, info


# ── ① 규칙 기준선 ─────────────────────────────────────────────────────────
def boxmean(v, m, k):
    """유효화소만으로 k×k 상자평균 (누적합 — 라벨이 9.2m 격자라 그 크기로 매끈하게)."""
    def cs(a):
        c = np.zeros((a.shape[0] + 1, a.shape[1] + 1), np.float64)
        c[1:, 1:] = a.cumsum(0).cumsum(1)
        return c
    cv = cs(np.where(m, v, 0.0).astype(np.float64))
    cm = cs(m.astype(np.float64))
    h, H, W = k // 2, v.shape[0], v.shape[1]
    y0 = np.clip(np.arange(H) - h, 0, H); y1 = np.clip(np.arange(H) + h + 1, 0, H)
    x0 = np.clip(np.arange(W) - h, 0, W); x1 = np.clip(np.arange(W) + h + 1, 0, W)
    S = cv[y1][:, x1] - cv[y0][:, x1] - cv[y1][:, x0] + cv[y0][:, x0]
    C = cm[y1][:, x1] - cm[y0][:, x1] - cm[y1][:, x0] + cm[y0][:, x0]
    return np.divide(S, C, out=np.zeros_like(S), where=C > 0)


def rule_iou(score, m, lab, rate):
    """정답과 **같은 비율**만큼 상위를 심각으로 찍고 IoU (장면상대 — 라벨 규약과 일치)."""
    if not 0 < rate < 1:
        return 0.0
    cut = np.quantile(score[m], 1 - rate)
    p = (score >= cut) & m
    t = (lab == 1) & m
    tp = int((p & t).sum()); fp = int((p & ~t & m).sum()); fn = int((~p & t).sum())
    return tp / max(tp + fp + fn, 1)


def cmd_rule(dates):
    """세 소스를 **같은 라벨·같은 9.2m 상자·같은 양성비율**로 채점한다.

    유효화소 수도 같이 낸다 — 소스마다 피복이 다르면 IoU 를 나란히 놓는 것
    자체가 오해를 부르기 때문이다(피복이 좁으면 쉬운 곳만 골라 잰 셈이 된다).
    """
    SRC = [("all", "All.tif"), ("odm", "ODM"), ("ao", "algae_ortho")]
    rows = []
    head = f"{'촬영일':<10}{'정답%':>7}"
    for _, nm in SRC:
        head += f"{nm:>13}{"만화소":>8}"
    print(head)
    print("=" * len(head))
    for d in dates:
        r = {"date": d}
        for src, _ in SRC:
            got = load_ao(d) if src == "ao" else load(d, src)
            if got is None:
                continue
            if src == "ao":
                score, lab, m, gsd, _ = got
            else:
                b, lab, m, gsd, _ = got
                score = nd(b[3], b[2])
                del b
            if m.sum() < 5000:
                del lab, m, score
                continue
            rate = float(((lab == 1) & m).sum()) / int(m.sum())
            k = max(int(round(CELL_M / gsd)) | 1, 3)
            r[src] = round(rule_iou(boxmean(score, m, k), m, lab, rate), 4)
            r[f"{src}_rate"] = round(rate, 4)
            r[f"{src}_px"] = int(m.sum())
            del lab, m, score
        line = f"{d:<10}{r.get('all_rate', 0) * 100:>6.1f}%"
        for src, _ in SRC:
            v = r.get(src)
            px = r.get(f"{src}_px")
            line += (f"{v:>13.4f}" if v is not None else f"{"—":>13}")
            line += (f"{px / 1e6:>8.1f}" if px else f"{"—":>8}")
        print(line)
        rows.append(r)
    print("=" * len(head))
    has = [r for r in rows if r.get("all_rate", 0) > 0.01]
    if has:
        avg = {}
        for src, _ in SRC:
            v = [r[src] for r in has if src in r]
            avg[src] = float(np.mean(v)) if v else float('nan')
        line = f"{'평균(녹조有)':<10}{'':>7}"
        for src, _ in SRC:
            line += f"{avg[src]:>13.4f}{"":>8}"
        print(line + f"   (n={len(has)})")
        print("\n【 판정 】")
        base = avg.get('odm', float('nan'))
        ao = avg.get('ao', float('nan'))
        print(f"  기준선  ODM 규칙        {base:.4f}")
        print(f"  상한    All.tif 규칙    {avg['all']:.4f}")
        print(f"  주장    algae_ortho     {ao:.4f}")
        if ao == ao and base == base:
            d_pp = (ao - base) / max(base, 1e-9) * 100
            gap = (ao - base) / max(avg['all'] - base, 1e-9) * 100
            verdict = '초과 ✅' if ao > base else '미달 ❌'
            print(f"          → ODM 대비 {d_pp:+.1f}% · All.tif 격차의 {gap:+.0f}% 회복 · {verdict}")
    p = os.path.join(OUT_DIR, "rule_baseline.json")
    json.dump(rows, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n  → {p}")


# ── ①-b 공정 비교 — 같은 화소에서만 ────────────────────────────────────
def ao_mask_on(date, shape, tr, crs):
    """algae_ortho 의 유효 화소(alpha>0 & water) 를 다른 격자에 올린다."""
    p = src_path(date, "ao")
    if not os.path.exists(p):
        return None
    with rasterio.open(p) as s:
        names = list(s.descriptions)
        if not all(n in names for n in ("water", "alpha")):
            return None
        a = s.read(names.index("alpha") + 1).astype(np.float32)
        w = s.read(names.index("water") + 1).astype(np.float32)
        srctr, srccrs = s.transform, s.crs
    valid = ((a > 0) & (w > 0.5)).astype(np.uint8)
    out = np.zeros(shape, np.uint8)
    reproject(valid, out, src_transform=srctr, src_crs=srccrs,
              dst_transform=tr, dst_crs=crs, resampling=Resampling.nearest)
    return out > 0


def cmd_fair(dates):
    """All.tif 를 **algae_ortho 가 덮은 화소로 제한**해 다시 채점한다.

    세 숫자를 나란히 놓는다
        All(전역)      기존 상한 — 넓은 면적에서 잰 값
        All(제한)      같은 화소에서만 잰 상한   ← 이것이 진짜 천장
        algae_ortho    우리 산출

    All(제한) 이 All(전역) 보다 낮으면, 격차의 일부는 품질이 아니라
    **algae_ortho 가 덮은 곳이 원래 어려운 곳**이라는 뜻이다.
    """
    rows = []
    head = (f"{'촬영일':<10}{'정답%':>7}{'All(전역)':>12}{'All(제한)':>12}"
            f"{'algae_ortho':>13}{'제한/전역':>10}{'AO/제한':>9}{'피복%':>7}")
    print(head)
    print("=" * len(head))
    for d in dates:
        got = load(d, "all")
        if got is None:
            continue
        b, lab, m, gsd, _ = got
        aom = ao_mask_on(d, lab.shape, *_grid_of(d))
        if aom is None or m.sum() < 5000:
            del b, lab, m
            continue
        score = nd(b[3], b[2])
        del b
        k = max(int(round(CELL_M / gsd)) | 1, 3)
        sm = boxmean(score, m, k)
        m2 = m & aom
        if m2.sum() < 5000:
            del lab, m, m2, score, sm
            continue
        rate = float(((lab == 1) & m).sum()) / int(m.sum())
        rate2 = float(((lab == 1) & m2).sum()) / int(m2.sum())
        i_full = rule_iou(sm, m, lab, rate)
        i_rest = rule_iou(sm, m2, lab, rate2)
        cov = float(m2.sum()) / float(m.sum())
        got2 = load_ao(d)
        i_ao = float('nan')
        if got2 is not None:
            s2, l2, mm2, g2, _ = got2
            if mm2.sum() >= 5000:
                r2 = float(((l2 == 1) & mm2).sum()) / int(mm2.sum())
                k2 = max(int(round(CELL_M / g2)) | 1, 3)
                i_ao = rule_iou(boxmean(s2, mm2, k2), mm2, l2, r2)
            del s2, l2, mm2
        rows.append({'date': d, 'rate': round(rate, 4), 'all_full': round(i_full, 4),
                     'all_rest': round(i_rest, 4), 'ao': round(i_ao, 4),
                     'cov': round(cov, 4)})
        print(f"{d:<10}{rate * 100:>6.1f}%{i_full:>12.4f}{i_rest:>12.4f}"
              f"{i_ao:>13.4f}{i_rest / max(i_full, 1e-9):>10.2f}"
              f"{i_ao / max(i_rest, 1e-9):>9.2f}{cov * 100:>6.1f}%")
        del lab, m, m2, score, sm
    print("=" * len(head))
    has = [r for r in rows if r['rate'] > 0.01]
    if has:
        f = float(np.mean([r['all_full'] for r in has]))
        rs = float(np.mean([r['all_rest'] for r in has]))
        a = float(np.mean([r['ao'] for r in has]))
        c = float(np.mean([r['cov'] for r in has]))
        print(f"{'평균(녹조有)':<10}{'':>7}{f:>12.4f}{rs:>12.4f}{a:>13.4f}"
              f"{rs / max(f, 1e-9):>10.2f}{a / max(rs, 1e-9):>9.2f}{c * 100:>6.1f}%"
              f"   (n={len(has)})")
        print("\n【 판정 】")
        print(f"  같은 화소에서의 천장  All(제한) {rs:.4f}  (전역 {f:.4f} 의 {rs / max(f, 1e-9) * 100:.0f}%)")
        print(f"  우리 산출             algae_ortho {a:.4f}  = 그 천장의 {a / max(rs, 1e-9) * 100:.0f}%")
        print(f"  ODM 기준선(기록)      0.2739")
        if a > 0.2739:
            print(f"  → ODM 대비 {(a - 0.2739) / 0.2739 * 100:+.1f}% · 기준선 초과 ✅")
        else:
            print(f"  → ODM 대비 {(a - 0.2739) / 0.2739 * 100:+.1f}% · 기준선 미달 ❌")
    p = os.path.join(OUT_DIR, "rule_fair.json")
    json.dump(rows, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n  → {p}")


def _grid_of(date):
    """All.tif 를 ds=2 로 읽었을 때의 (transform, crs) — load() 와 같은 규약."""
    with rasterio.open(src_path(date, "all")) as s:
        h, w = s.height // 2, s.width // 2
        return s.transform * s.transform.scale(s.width / w, s.height / h), s.crs


# ── ② 장면 AUC (+ 라벨 밀기 대조군) ───────────────────────────────────────
def auc_of(score, pos):
    s = np.asarray(score, np.float64)
    o = np.argsort(s, kind="mergesort")
    r = np.empty(len(s), np.float64)
    r[o] = np.arange(1, len(s) + 1)
    ss = s[o]; i = 0
    while i < len(ss):                                    # 동점 평균순위
        j = i
        while j + 1 < len(ss) and ss[j + 1] == ss[i]:
            j += 1
        if j > i:
            r[o[i:j + 1]] = (i + 1 + j + 1) / 2.0
        i = j + 1
    n1 = int(pos.sum()); n0 = len(s) - n1
    return float((r[pos].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0)) if n1 and n0 else float("nan")


def cmd_auc(dates, shift=2.4):
    names = ["NDCI", "BL", "NIR", "RedEdge", "NDWI"]
    w = (WL[3] - WL[2]) / (WL[4] - WL[2])

    def idx(b):
        B, G, R, RE, N = b
        return {"NDCI": nd(RE, R), "BL": RE - (R + (N - R) * w), "NIR": N,
                "RedEdge": RE, "NDWI": nd(G, N)}

    cases = [("All.tif", "all", 0.0), (f"All.tif({shift}m밀기)", "all", shift),
             ("우리 ODM", "odm", 0.0)]
    acc = {c[0]: {n: [] for n in names} for c in cases}
    print(f"{'촬영일':<10}{'소스':<18}{'양성%':>7}  " + "".join(f"{n:>10}" for n in names))
    print("=" * 96)
    for d in dates:
        shown = False
        for label, src, sh in cases:
            got = load(d, src, shift_m=sh)
            if got is None:
                continue
            b, lab, m, _, _ = got
            if m.sum() < 5000:
                del b, lab, m; continue
            pos = (lab[m] == 1)
            if pos.sum() < 200 or (~pos).sum() < 200:
                del b, lab, m; continue
            ix = idx(b)
            line = f"{d if not shown else '':<10}{label:<18}{pos.mean()*100:>6.1f}%  "
            for n in names:
                v = auc_of(ix[n][m], pos)
                acc[label][n].append(v)
                line += f"{v:>10.3f}"
            print(line); shown = True
            del b, lab, m, ix
    print("-" * 96)
    for label in acc:
        if acc[label]["NDCI"]:
            print(f"{'평균':<10}{label:<18}{'':>7}  "
                  + "".join(f"{np.mean(acc[label][n]):>10.3f}" for n in names))
    print("\n[읽는 법] 라벨을 밀어도 AUC 가 안 변하면 오정합은 원인이 아니다.")


# ── ③ 학습 텐서 진단 ──────────────────────────────────────────────────────
def cmd_tiles(n_sample=200):
    sets = [(os.path.join(PROJ, "data", "06_dataset", "tiles_v1"), "All.tif"),
            (os.path.join(PROJ, "data", "06_dataset", "tiles_odm"), "우리 ODM")]
    for root, name in sets:
        ip = os.path.join(root, "index.json")
        if not os.path.exists(ip):
            print(f"[{name}] 없다: {ip}"); continue
        idx = json.load(open(ip, encoding="utf-8"))
        ch = idx.get("channels") or [f"c{i}" for i in range(idx["shape"]["c"])]
        x = np.load(os.path.join(root, "x.f16"), mmap_mode="r")
        y = np.load(os.path.join(root, "y.u8"), mmap_mode="r")
        pos = [i for i, r in enumerate(idx["frames"]) if r["algae"] > 0.02]
        rng = np.random.default_rng(0)
        pick = np.sort(rng.choice(pos, size=min(n_sample, len(pos)), replace=False))
        eff = {c: [] for c in ch}
        sd = {c: [] for c in ch}
        for i in pick:
            xi = np.asarray(x[i], np.float32); yi = np.asarray(y[i])
            m = yi != mt.IGNORE
            t = (yi == 1) & m
            if t.sum() < 200 or (m & ~t).sum() < 200:
                continue
            for c in range(len(ch)):
                v = xi[c]
                s = float(v[m].std())
                if s < 1e-9:
                    continue
                sd[ch[c]].append(s)
                eff[ch[c]].append(float((v[t].mean() - v[m & ~t].mean()) / s))
        print(f"\n■ {name} · 타일 {x.shape[0]:,} · 양성타일 {len(pos):,} · 표본 {len(pick)}")
        print(f"  {'채널':<12}{'표준편차':>10}{'효과크기(양성-음성)':>22}")
        for c in ch:
            if eff[c]:
                print(f"  {c:<12}{np.mean(sd[c]):>10.4f}{np.median(eff[c]):>22.3f}")
    print("\n[읽는 법] 효과크기가 클수록 그 채널이 라벨을 잘 가른다. 두 소스를 나란히 본다.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--what", choices=["rule", "fair", "auc", "tiles"], default="rule")
    ap.add_argument("--dates", nargs="+", default=None)
    ap.add_argument("--shift", type=float, default=2.4, help="auc: 라벨을 일부러 미는 양(m)")
    a = ap.parse_args()
    dates = a.dates or GOOD
    if a.what == "rule":
        cmd_rule(dates)
    elif a.what == "fair":
        cmd_fair(dates)
    elif a.what == "auc":
        cmd_auc(dates, a.shift)
    else:
        cmd_tiles()


if __name__ == "__main__":
    main()
