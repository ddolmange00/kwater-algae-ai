# -*- coding: utf-8 -*-
r"""전처리 (v1 팀 방식으로 통일) — raw 5밴드 TIFF → 라벨링/학습 재료.

    python tools/preprocess.py 20220831 --out ./dataset --stride 4

방사보정·밴드정합·지수는 전부 `tools/make_algae_labels.py`(팀 검증 전처리)의 함수를
그대로 호출한다 → 팀 학습 데이터와 100% 같은 파이프라인이다.

    방사보정  to_reflectance : ρ = (BandSensitivity/게인)·(DN−BlackLevel)/노출 / DLS · 1e-5
    밴드정합  estimate_warps : Green 기준 위상상관+ECC, 질감 캡처 중앙값 → 전 캡처 공용, crop 40px
    지수      indices        : NDWI=(G−NIR)/(G+NIR) 물마스크 · NDCI=(RE−R)/(RE+R)  (평활 없음)

출력  <out>/<date>/IMG_XXXX_x.npy       float16 (5,H,W)  반사율 [Blue,Green,Red,RedEdge,NIR]
                   IMG_XXXX_draft.npy   float32 (H,W)    NDCI. 물 아님 = NaN
                   IMG_XXXX_valid.npy   bool    (H,W)    유효 화소 (정합 crop·무효 제외)
      <out>/<date>/_meta.json           붓 기본값 · 방식 기록

라벨링 앱(tools/webapp.py)과 학습(greenalgae/)은 이 포맷만 읽는다.
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import algae_rule               # 자동 판정 규칙 SSOT (평활·조각정리) — 분위수 계산에 같이 쓴다
import make_algae_labels as m   # 팀 전처리 (방사보정·정합·지수) — 그대로 재사용
from algae_dates import ALGAE   # 촬영일별 녹조 강도 (24일 전수, 실측)

# 프로젝트 루트 = tools/ → algae_labeler/ → apps/ → <루트>
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

# 원본 촬영일 폴더가 있는 곳. --raw 로 덮어쓸 수 있다.
DEFAULT_RAW = os.environ.get("ALGAE_FRAMES") or os.path.join(PROJ, "data", "01_raw")
# 전처리 결과가 쌓이는 곳. --out 으로 덮어쓸 수 있다.
DEFAULT_OUT = os.path.join(PROJ, "data", "02_interim")

# 라벨 판정 기준 (분위수) — 근거 = 문서/기획/03_라벨링/현행_라벨링도구/라벨링_임계기준.md
#   그 촬영일 물 화소 NDCI 에서
#     상위 (100-P_HI)% 이상  → 녹조 (1)
#     하위 P_LO% 이하        → 녹조 아님 (0)
#     그 사이                → 학습 제외 (255)   ← 경계가 불확실한 구간은 학습시키지 않는다
P_HI, P_LO = 95, 85


def build_one(date, raw, out_root, stride, limit, progress=None):
    """progress(stage, done, total, msg) — 웹앱 진행률 표시용 콜백 (없으면 콘솔만)."""
    def report(stage, done=0, total=0, msg=""):
        if progress:
            try:
                progress(stage, done, total, msg)
            except Exception:
                pass

    date_dir = os.path.join(raw, date)
    if not os.path.isdir(date_dir):
        print(f"!! 촬영일 폴더가 없다: {date_dir}")
        report("error", 0, 0, f"촬영일 폴더가 없다: {date_dir}")
        return
    out_dir = os.path.join(out_root, date)
    os.makedirs(out_dir, exist_ok=True)

    # 팀 모듈의 밴드 폴더 경로만 이 날짜의 절대경로로 덮어쓴다 (전처리 동작은 원본 그대로)
    m.FOLDERS = {name: os.path.join(date_dir, folder)
                 for name, folder in {"Blue": "Blue", "Green": "Green", "Red": "Red",
                                      "RedEdge": "Rededge", "NIR": "Nir"}.items()}
    m.ALIGN = True

    pct, tag = ALGAE.get(date, (float("nan"), "?"))
    print(f"\n{'='*60}\n[{date}]  v1 방식 방사보정 전처리   (녹조 {pct}% {tag})\n{'='*60}")

    # ① 촬영시각 그룹핑 + 지상 패널 자동 제외 (파일번호 아님 — DATA.md ⑤)
    report("index", 0, 0, "촬영시각으로 5밴드 묶는 중… (원본 EXIF 읽기)")
    index = m.build_index()
    captures = sorted(k for k, v in index.items() if len(v) == 5)
    print(f"5밴드 완전 캡처: {len(captures)}개")
    if not captures:
        print("!! 5밴드가 매칭된 캡처가 없다. 밴드 폴더/파일명을 확인할 것.")
        report("error", 0, 0, "5밴드가 매칭된 캡처가 없다. 밴드 폴더/파일명을 확인할 것.")
        return

    # ② 밴드 매칭 검사 (메타 BandName ↔ 파일명 끝숫자)
    m.check_bands(index)

    # ③ 정합 워프 추정 (질감 있는 캡처 중앙값 → 전 캡처 공용)
    report("align", 0, 0, f"밴드 정합(렌즈 오프셋) 계산 중… · 캡처 {len(captures)}개")
    m.estimate_warps(index, captures)

    if stride > 1:
        captures = captures[::stride]
        print(f"[stride {stride}] → {len(captures)}개 처리 (프레임 중첩 70~80%)")
    if limit:
        captures = captures[:limit]
        print(f"[limit] 앞 {len(captures)}개만")

    # ④ 캡처별: DN→반사율 + Green기준 정합 + 40px crop → 지수 → 우리 포맷 저장
    t0 = time.time()
    ok, pool = 0, []
    for i, img in enumerate(captures, 1):
        try:
            refl = m.load_capture(index, img)
            if refl is None:
                print(f"  [건너뜀] {img}: 밴드/보정 메타 불완전")
                continue
            _, water, ndci = m.indices(refl)

            # _x : 반사율 스택 [Blue, Green, Red, RedEdge, NIR] — 셰이더/학습 밴드순서
            stack = np.stack([refl[b] for b in m.BANDS]).astype(np.float32)
            valid = (stack.min(0) > 0) & np.all(np.isfinite(stack), 0)

            # float16(최대 65504) 저장이라 값이 크면 조용히 inf 가 된다.
            # 실제로 20230814·20230816 이 메타 이상으로 1e10 규모가 나와 전 화소가 inf 였고,
            # valid 는 float32 기준이라 True 로 남아 "정상처럼 보이는 깨진 데이터"가 됐다.
            # 조용히 넘기지 말고 여기서 잡는다 (메타 보정은 make_algae_labels._fix_sens).
            if valid.any() and not np.isfinite(stack.astype(np.float16))[:, valid].all():
                mx = float(stack[:, valid].max())
                print(f"  [건너뜀] {img}: 반사율이 float16 범위를 넘는다 (최대 {mx:.4g}). "
                      f"메타(BandSensitivity·SpectralIrradiance) 확인 필요")
                continue

            # _draft : NDCI. 물 & 유효 화소만, 나머지는 NaN(= 녹조 아님)
            ndci = np.clip(ndci, -1.0, 1.0)
            draft = np.where(water & valid, ndci, np.nan).astype(np.float32)

            base = os.path.join(out_dir, f"IMG_{img.split('_')[-1]}")
            np.save(base + "_x.npy", stack.astype(np.float16))
            np.save(base + "_draft.npy", draft)
            np.save(base + "_valid.npy", valid)

            w = np.isfinite(draft)
            if w.any():
                v = draft[w]
                rng = np.random.RandomState(0)
                pool.append(v[rng.choice(v.size, min(v.size, 20000), replace=False)])
            ok += 1
            report("capture", i, len(captures), f"{img} 처리 중")
            if i % 20 == 0 or i == len(captures):
                print(f"  [{i}/{len(captures)}] {img}  물 {100*w.mean():5.1f}%  "
                      f"({time.time()-t0:.0f}s)")
        except Exception as e:
            print(f"  [오류] {img}: {e}")
            report("capture", i, len(captures), f"{img} 건너뜀 ({e})")

    if not ok:
        print("!! 처리된 캡처가 없다.")
        report("error", 0, 0, "처리된 캡처가 없다 (보정 메타 확인 필요)")
        return

    # ⑤ 붓 기본값 — 분위수 기준 (절대 NDCI 값이 아니라 "그 날 물 화소 상위 N%")
    allv = np.concatenate(pool) if pool else np.array([0.0], np.float32)
    qgrid = {p: float(np.percentile(allv, p)) for p in range(1, 100)}
    q = {p: qgrid[p] for p in (5, 25, 50, 75, 90, 95, 99)}

    # 왜 절대 임계를 안 쓰나 — 근거는 문서/기획/03_라벨링/현행_라벨링도구/라벨링_임계기준.md
    #  · 촬영일 간 반사도 드리프트가 크다 (프레임 NDCI p90 이 -0.038 ~ +0.309)
    #  · 지난 라운드 역산 결과 실제로 쓰인 임계가 -0.100 ~ +0.330 (상위 1.1% ~ 57.1%)
    #    = 같은 '녹조' 라벨이 날마다 50배 다른 면적을 가리켰다
    #  · K-water 공식 설명서에도 "몇 이상이 녹조"라는 기준이 없다
    # → 절대값 대신 분위수로 고정하고, 경계가 불확실한 구간은 아예 학습에서 뺀다.
    thr0 = round(qgrid[P_HI], 4)          # 상위 (100-P_HI)% 이상 = 녹조
    vmin, vmax = round(q[50], 4), round(max(q[99], q[90] + 0.05), 4)
    meta = {
        "date": date, "captures": ok, "source": "tools/make_algae_labels.py (v1 팀 방식)",
        "method": {
            "radiometric": "BandSensitivity 상대보정 · DLS SpectralIrradiance · GLOBAL_SCALE 1e-5",
            "align": f"Green 기준 위상상관+ECC · crop {m.ALIGN_CROP}px",
            "ndci_smooth": "없음 (팀 방식)",
        },
        "ndci_water": {f"p{p}": q[p] for p in q},
        "ndci_q": {str(p): round(qgrid[p], 5) for p in qgrid},   # 임계 ↔ 분위수 역변환용
        "brush": {
            "offsets": [0.05, 0.10, 0.15],
            "base_level": q[50],
            "scum_level": q[99],
            "vmin": vmin, "vmax": vmax, "threshold": thr0,
            "p_hi": P_HI, "p_lo": P_LO,     # 녹조 기준 / 비녹조 기준 (분위수)
        },
    }
    json.dump(meta, open(os.path.join(out_dir, "_meta.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    sz = sum(os.path.getsize(os.path.join(out_dir, f)) for f in os.listdir(out_dir))
    print(f"\n[완료] {date}  {ok}캡처  {time.time()-t0:.0f}s  {sz/1e9:.2f}GB → {out_dir}")
    print(f"  NDCI(물)  p50 {q[50]:+.3f}  p90 {q[90]:+.3f}  p99 {q[99]:+.3f}")

    # 위에서 쓴 thr0(분포에서 뗀 p95)은 **임시값**이다.
    # 분포 분위수를 그대로 쓰면 실제 면적이 목표에 못 미친다(실측 1.3%) — 재는 경로와
    # 적용 경로가 다르기 때문. 곧바로 캘리브레이션해 실제 5% 가 되는 임계로 덮는다.
    print("  임계 캘리브레이션 중…")
    rebuild_meta(date, out_root)
    print(f"다음:  python tools/webapp.py --root {out_root}")
    report("done", ok, ok, f"완료 · {ok}캡처 · {sz/1e9:.2f}GB")


CAL_FRAMES = 24       # 캘리브레이션 표본 프레임 수 (프레임 간 편차가 커서 6장으로는 촬영일을 대표 못 한다 — 실측)
CAL_ITER = 11         # 이분 탐색 횟수


def _ndci_full(x):
    """전체 화소 NDCI — 저장 경로(webapp._ndci)와 같은 계산."""
    r, re_ = x[2], x[3]
    den = re_ + r
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (re_[m] - r[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


def calibrate_threshold(d, drafts, target_pct, lo=-0.6, hi=0.9):
    """물 화소 중 녹조로 판정되는 비율이 `target_pct`(%) 가 되는 임계를 찾는다.

    분포에서 분위수를 떼어 쓰지 않고 **저장 때와 똑같이**
    (전체 화소 NDCI → 7px 평활 → 임계 → 조각정리) 돌려서 실제 면적을 잰다.
    그래야 "상위 5%" 가 말뿐이 아니라 실제 5% 가 된다.
    """
    idx = np.linspace(0, len(drafts) - 1, min(CAL_FRAMES, len(drafts))).astype(int)
    samples = []
    for i in idx:
        base = os.path.join(d, drafts[i][:-len("_draft.npy")])
        if not (os.path.exists(base + "_x.npy") and os.path.exists(base + "_valid.npy")):
            continue
        water = np.isfinite(np.load(base + "_draft.npy"))
        if water.sum() < 5000:
            continue
        x = np.load(base + "_x.npy").astype(np.float32)
        valid = np.load(base + "_valid.npy").astype(bool)
        ep = base + "_edit.npy"
        edit = (np.load(ep).astype(np.uint8) if os.path.exists(ep)
                else np.zeros(valid.shape, np.uint8))
        # 분모 = 실제로 녹조/비녹조가 갈릴 수 있는 곳
        #   (물 ∩ 유효 ∩ 사람이 '없음'·'제외'로 확정하지 않은 곳)
        denom = water & valid & (edit != 1) & (edit != 3)
        if denom.sum() < 5000:
            continue
        samples.append((_ndci_full(x), valid, edit, denom))
    if not samples:
        return None

    def frac(t):
        """임계 t 로 저장했을 때 실제 라벨에서 녹조가 되는 비율 (%).

        `algae_rule.compute_label` 을 그대로 호출한다 — 저장 경로와 같은 함수다.
        따로 계산했다가 `edit==3` 처리가 빠져 5% 목표가 1.6% 로 나온 적이 있다.
        """
        got = [(algae_rule.compute_label(nd, v, e, float(t))[m] == 1).mean()
               for nd, v, e, m in samples]
        return 100.0 * float(np.mean(got))

    for _ in range(CAL_ITER):                     # 임계 ↑ → 면적 ↓ (단조)
        mid = (lo + hi) / 2
        if frac(mid) > target_pct:
            lo = mid
        else:
            hi = mid
    t = round((lo + hi) / 2, 4)
    return t, frac(t), len(samples)


def _ndwi_full(x):
    g, n = x[1], x[4]
    den = g + n
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (g[m] - n[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


def make_auto_edit(date, out_root, force=False):
    """NDWI 로 확실한 물/육지를 갈라 초기 `_edit.npy` 를 깔아 둔다 (사람 손 최소화).

    사람이 하던 일의 절반이 육지 칠하기였고(실측 49%, 그중 93% 가 물 밖), NDWI 는
    물과 육지를 뚜렷이 가른다(육지 -0.5~-0.7, 물 +0.4~+0.7, 애매대는 2.1% 뿐).
    → 육지는 자동으로 `edit=1`, 애매한 경계는 `edit=3`, 확실한 물만 판정에 남긴다.

    ⚠️ **이걸 깔면 판정 영역이 바뀌므로 임계를 다시 캘리브레이션해야 한다.**
    안 하면 기존 임계가 안 맞아 녹조가 0% 로 나온다(실측). 그래서 이 함수를 쓴 뒤에는
    반드시 `rebuild_meta` 가 이어서 돈다.

    이미 사람이 만든 `_edit.npy` 는 건드리지 않는다 (force=True 일 때만 덮어쓴다).
    """
    d = os.path.join(out_root, date)
    if not os.path.isdir(d):
        return 0, 0
    made = skipped = 0
    for f in sorted(x for x in os.listdir(d) if x.endswith("_x.npy")):
        base = os.path.join(d, f[:-len("_x.npy")])
        if os.path.exists(base + "_edit.npy") and not force:
            skipped += 1
            continue
        x = np.load(base + "_x.npy").astype(np.float32)
        valid = np.load(base + "_valid.npy").astype(bool)
        np.save(base + "_edit.npy", algae_rule.auto_edit(_ndwi_full(x), valid))
        made += 1
    return made, skipped


def rebuild_meta(date, out_root, keep_threshold=False):
    """이미 만들어 둔 _draft.npy 로 _meta.json 만 다시 쓴다 (전처리 재실행 없이 기준만 갱신).

    기본은 **임계를 P_HI 분위수로 통일**한다 — 촬영일마다 다른 값이 남아 있으면
    분위수 기준을 도입한 의미가 없다(그게 바로 고치려던 문제다).
    `keep_threshold=True` 면 기존 값을 보존한다(구 라벨 재현이 필요할 때만).
    """
    d = os.path.join(out_root, date)
    drafts = sorted(f for f in os.listdir(d) if f.endswith("_draft.npy")) \
        if os.path.isdir(d) else []
    if not drafts:
        print(f"  [건너뜀] {date}: _draft.npy 가 없다")
        return

    # 분위수 표는 참고용(화면 표시)으로만 쓰고, **임계는 실제 결과로 캘리브레이션**한다.
    #
    # 분포에서 p95 를 떼어 그대로 쓰면 실제 면적이 목표에 한참 못 미쳤다(실측 1.3%).
    # 임계를 재는 경로(물 화소만)와 적용하는 경로(육지 포함 전체를 평활 → 조각정리)가
    # 미묘하게 달라서 생기는 차이다. 그래서 "상위 5%" 라고 말하려면
    # **적용 경로를 그대로 돌려 실제로 5% 가 되는 임계를 찾아야** 한다 (calibrate_threshold).
    rng = np.random.RandomState(0)
    pool = []
    for f in drafts:
        a = np.load(os.path.join(d, f))
        w = np.isfinite(a)
        if not w.any():
            continue
        sm = algae_rule.box_blur(np.where(w, a, 0.0).astype(np.float32))
        v = sm[w]
        if v.size:
            pool.append(v[rng.choice(v.size, min(v.size, 20000), replace=False)])
    if not pool:
        print(f"  [건너뜀] {date}: 물 화소가 없다")
        return

    allv = np.concatenate(pool)
    qgrid = {p: float(np.percentile(allv, p)) for p in range(1, 100)}
    q = {p: qgrid[p] for p in (5, 25, 50, 75, 90, 95, 99)}

    # 화면 전송 스케일 — webapp 이 x/band_scale 을 0~65535 uint16 으로 잘라 보낸다.
    # 기본 4.0/65535 는 반사율이 0~4 라는 가정인데, 20230814·20230816 은 DLS 조도가
    # 100배 작게 기록돼 값이 40~100배 크다(중앙 16.9·28.8). 그대로 두면 Blue·Green 이
    # 100% 포화돼 0 이 되고 Red 만 남아 **화면이 검붉게** 나온다(실측).
    # NDCI 는 비율이라 라벨에는 영향이 없으므로 표시 스케일만 촬영일별로 맞춘다.
    hi = []
    for f in [drafts[i] for i in np.linspace(0, len(drafts) - 1, min(6, len(drafts))).astype(int)]:
        xp = os.path.join(d, f[:-len("_draft.npy")] + "_x.npy")
        vp = os.path.join(d, f[:-len("_draft.npy")] + "_valid.npy")
        if os.path.exists(xp) and os.path.exists(vp):
            a = np.load(xp).astype(np.float32)[:, np.load(vp).astype(bool)]
            if a.size:
                hi.append(float(np.quantile(a, 0.999)))
    band_scale = max(4.0, (max(hi) * 1.2) if hi else 4.0) / 65535.0

    mp = os.path.join(d, "_meta.json")
    meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {"date": date}
    meta["band_scale"] = band_scale
    br = meta.setdefault("brush", {})
    kept = br.get("threshold") if keep_threshold else None
    prev = br.get("threshold")                       # 기록용 (무엇을 덮었는지 남긴다)
    meta["captures"] = len(drafts)
    meta["ndci_water"] = {f"p{p}": q[p] for p in q}
    meta["ndci_q"] = {str(p): round(qgrid[p], 5) for p in qgrid}
    br.update(base_level=q[50], scum_level=q[99],
              vmin=round(q[50], 4), vmax=round(max(q[99], q[90] + 0.05), 4),
              p_hi=P_HI, p_lo=P_LO)
    br.setdefault("offsets", [0.05, 0.10, 0.15])
    if kept is not None:
        br["threshold"] = kept
        print(f"  {date}  임계 {kept:+.4f} (기존값 보존)  캡처 {len(drafts)}")
    else:
        cal = calibrate_threshold(d, drafts, 100 - P_HI)          # 목표 = 물 화소의 5%
        cal_lo = calibrate_threshold(d, drafts, 100 - P_LO)       # 목표 = 물 화소의 15%
        if cal is None:
            print(f"  [건너뜀] {date}: 캘리브레이션 표본을 못 만들었다")
            return
        t, got, n = cal
        br["threshold"] = t
        meta["threshold_calibrated"] = {
            "value": t, "target_pct": 100 - P_HI, "measured_pct": round(got, 2),
            "lo_value": cal_lo[0] if cal_lo else None,
            "lo_target_pct": 100 - P_LO,
            "lo_measured_pct": round(cal_lo[1], 2) if cal_lo else None,
            "probe_frames": n, "prev": prev,
            "method": "저장 경로(전체 NDCI→7px 평활→임계→조각정리) 그대로 이분 탐색",
        }
        print(f"  {date}  임계 {t:+.4f} → 물 기준 {got:4.1f}% (목표 {100-P_HI}%) · "
              f"아래 임계 {cal_lo[0]:+.4f} → {cal_lo[1]:4.1f}% (목표 {100-P_LO}%) · "
              f"표본 {n}장 · 캡처 {len(drafts)}")
    json.dump(meta, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser(description="raw 5밴드 TIFF → 라벨링/학습 재료 (v1 팀 방식)")
    ap.add_argument("dates", nargs="+", help="촬영일 (예: 20220831 20220916)")
    ap.add_argument("--raw", default=DEFAULT_RAW, help="원본 촬영일 폴더들이 있는 경로")
    ap.add_argument("--out", default=DEFAULT_OUT, help="출력 루트 (기본 data/02_interim)")
    ap.add_argument("--stride", type=int, default=1, help="N장마다 1장. 프레임 중첩 70~80%라 3~4 권장")
    ap.add_argument("--limit", type=int, default=0, help="테스트: 앞 N개만")
    ap.add_argument("--meta-only", action="store_true",
                    help="영상은 그대로 두고 _meta.json(판정 기준)만 다시 계산")
    ap.add_argument("--keep-threshold", action="store_true",
                    help="--meta-only 시 기존 임계값을 보존 (기본은 p%d 로 통일)" % P_HI)
    ap.add_argument("--auto-edit", action="store_true",
                    help="NDWI 로 물/육지를 갈라 초기 edit 을 깔고 임계를 다시 캘리브레이션")
    ap.add_argument("--force", action="store_true",
                    help="--auto-edit 시 사람이 만든 edit 도 덮어쓴다 (주의)")
    a = ap.parse_args()
    dates = a.dates
    if dates == ["all"]:
        dates = sorted(x for x in os.listdir(a.out) if os.path.isdir(os.path.join(a.out, x)))
    for d in dates:
        if a.auto_edit:
            made, skipped = make_auto_edit(d, a.out, force=a.force)
            print(f"  {d}  자동 edit {made}장 생성 · 기존 {skipped}장 유지")
            if made:                       # 판정 영역이 바뀌었으니 임계를 다시 잡는다
                rebuild_meta(d, a.out)
        elif a.meta_only:
            rebuild_meta(d, a.out, keep_threshold=a.keep_threshold)
        else:
            build_one(d, a.raw, a.out, a.stride, a.limit)


if __name__ == "__main__":
    main()
