# -*- coding: utf-8 -*-
r"""전수 육안 검수용 썸네일 + 의심도 지표 생성기.

    uv run python apps/algae_labeler/tools/make_review_index.py                 # 없거나 바뀐 것만
    uv run python apps/algae_labeler/tools/make_review_index.py --dates 20220812
    uv run python apps/algae_labeler/tools/make_review_index.py --force         # 전량 재생성

왜 만드나
─────────
5,200 프레임 라벨을 한 장씩 열어 보면 장당 5초라도 8시간이다. 그래서
    ① 한 화면에 70장씩 깔 수 있는 작은 썸네일을 미리 만들어 두고
    ② "이 프레임 라벨이 의심스러운 이유"를 수치로 계산해
    ③ 의심스러운 것부터 보도록 순서를 정한다.
프레임을 **한 번만 읽어** ①과 ②를 같이 만든다 (썸네일과 지표가 같은 배열을 쓴다).

산출물  data/03_derived/review/
    review_index.json          전 프레임 지표·의심도·검수순서 (검수순서로 정렬돼 있다)
    thumbs/<촬영일>/<cid>.<서명>.webp
    _cache/<촬영일>.json        증분 재실행용 (프레임별 서명 + 원지표)

색보정 — 상세뷰(gl.js)와 같은 식을 쓴다
──────────────────────────────────────
검수는 "상세뷰에서 보게 될 것"을 미리 훑는 일이라, 격자와 상세뷰의 색이 다르면 의미가 없다.
    webapp.py:211-216  st_lo/st_hi = 밴드별 **유효화소 전체**의 p2/p98 (반사율 원본)
    gl.js:38           st(v,i) = clamp((v-lo)/(hi-lo), 0, 1)        ← 감마·밝기 보정 없음
    gl.js:62           자연색 = vec3(st(R,2), st(G,1), st(B,0))
    gl.js:99           valid < 0.5 → col *= 0.30
분위수는 서브샘플로 근사하지 않는다 — stride 4 로 줄이면 표시값이 최대 10/255 어긋난다
(조사 실측). 전체 화소로 계산해도 프레임당 30ms 라 전량 12초 차이뿐이다.

`band_scale` 은 곱하지 않는다. webapp.py:226 이 uint16 전송용으로 나누고 gl.js:144-150 이
다시 곱해 원래 반사율로 돌아온다. numpy 는 float16 원본을 그대로 쓰므로 왕복이 없다.

의도적으로 상세뷰와 **다르게** 한 것 2가지 (이유가 있다)
    · 축소는 INTER_AREA(면적평균). GPU 는 밉맵 없이 LINEAR 라 축소 시 점샘플에 가깝지만,
      그걸 흉내내면 작은 녹조가 에일리어싱으로 사라진다. 훑어보기용에는 면적평균이 맞다.
    · 라벨 0(녹조 없음)은 칠하지 않는다. 상세뷰는 파랑으로 덮지만, 격자에서 수면 전체를
      덮으면 정반사·오탐을 판정할 근거(물빛)가 가려진다. `--overlay detail` 로 상세뷰와
      완전히 같은 3색 칠하기를 쓸 수 있다.

라벨 축소는 블록최댓값 — 절대 평균·stride 로 줄이지 않는다
    녹조는 유효화소의 1.5% 뿐이다. stride 4 로 줄이면 녹조 연결성분의 28%가 통째로
    사라진다(조사 실측, 16프레임 264조각 중 74조각). 검수해야 할 것이 화면에서 없어진다.
    반대로 제외(255)에 최댓값을 쓰면 얇은 경계띠가 화면을 덮어서, 제외만 면적비로 줄인다.

증분 재실행
    서명 = label.npy(크기·mtime_ns) + edit.npy(mtime_ns) + 촬영일 임계.
    라벨 서명이 썸네일 **파일명에 박혀** 있어 파일이 있으면 최신이고 없으면 다시 만든다.
    비교는 반드시 동일성(==)이다. 대소(>)로 하면 안 된다 — restore_labels.py 는
    shutil.copy2 로 mtime 을 과거로 되돌린다.
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import cv2                    # noqa: E402  경로 설정 뒤에 부른다
import algae_rule             # noqa: E402  라벨 규칙 SSOT — box_blur·NDCI_MIN·WATER_LO 공유

# tools/ → algae_labeler/ → apps/ → <루트>
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SRC = os.path.join(PROJ, "data", "02_interim")
OUT = os.path.join(PROJ, "data", "03_derived", "review")

# 생성 규칙 버전 — 색·크기·오버레이·지표 공식을 바꾸면 올린다(서명에 들어가 전량 무효화).
#   v1 → v2 : distanceTransform 이 경계 없는 프레임에 FLT_MAX 를 채워 dwater_med 가 inf 가
#             되고, 그 inf 가 JSON 을 표준 밖으로 만들어 브라우저가 색인을 통째로 못 읽었다.
GEN = "v2"
TW, TH = 180, 132   # 조사 실측: 이 크기에서 녹조 덩어리의 98.8%가 9px 이상으로 보인다
QUALITY = 80        # WebP. 같은 화질의 JPEG q85 대비 용량 70%, PNG 대비 1/7

# gl.js 셰이더 상수 그대로 (주석의 #32d74b/#0a84ff 는 낡은 값이다 — 코드 값을 쓴다)
GREEN = np.array([0.235, 0.945, 0.360], np.float32)   # label 1   gl.js:91
BLUE = np.array([0.235, 0.640, 1.000], np.float32)    # label 0   gl.js:93
WHITE = np.array([1.0, 1.0, 1.0], np.float32)         # label 255 gl.js:95
MAGENTA = np.array([1.0, 0.10, 0.85], np.float32)     # 격자 전용 — 녹조 윤곽선
ALPHA = 0.85                                          # webapp.py:236 기본값

BORDER = 12         # C3 가장자리 밴드 폭(px)
EXC_FRAC = 0.35     # 제외(255) 를 칠할 블록 면적비 하한

AXES = {
    "C1": "물가띠", "C2": "고립물체", "C3": "가장자리", "C4": "파편",
    "C5": "경계선", "C6": "제외과다", "C7": "불안정",
}


# ────────────────────────── 축소 ──────────────────────────
def _blockmax(m, tw, th):
    """bool (H,W) → (th,tw) bool. 블록 안에 하나라도 True 면 True. **손실 0을 보장한다.**

    정수배로 나뉘면 reshape 이 정확하고 가장 빠르다. 아니면 팽창 후 최근접인데,
    이때 팽창 반경이 블록 절반보다 작으면 화소가 샘플점 사이로 빠져 사라진다.
    880/132 = 6.67 → 샘플 간격 6.67 → 반경 ceil(3.34)=4 가 있어야 빠짐이 없다.
    (반경 3 으로 두면 3.34px 떨어진 외톨이 화소를 놓친다.)
    """
    H, W = m.shape
    if H % th == 0 and W % tw == 0:
        return m.reshape(th, H // th, tw, W // tw).max(axis=(1, 3))
    ry = int(np.ceil(H / th / 2.0)); rx = int(np.ceil(W / tw / 2.0))
    k = np.ones((2 * ry + 1, 2 * rx + 1), np.uint8)
    d = cv2.dilate(m.view(np.uint8), k)
    return cv2.resize(d, (tw, th), interpolation=cv2.INTER_NEAREST) > 0


def _blockfrac(m, tw, th):
    """bool (H,W) → (th,tw) float. 블록 내 True 면적비 (INTER_AREA = 면적평균)."""
    return cv2.resize(m.astype(np.float32), (tw, th), interpolation=cv2.INTER_AREA)


# ────────────────────────── 지수 ──────────────────────────
def _ratio(a, b):
    """(a-b)/(a+b) — 0 나눗셈을 피하고 [-1,1] 로 자른다. webapp._ndci 와 같은 식."""
    den = a + b
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (a[m] - b[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


def _ndci(x):
    """(RedEdge − Red)/(RedEdge + Red). 밴드순 1=B 2=G 3=R 4=RE 5=NIR → 0-base 2,3."""
    return _ratio(x[3], x[2])


def _ndwi(x):
    """(Green − NIR)/(Green + NIR)."""
    return _ratio(x[1], x[4])


# ────────────────────────── 썸네일 ──────────────────────────
def render(x, valid, lab, tw, th, overlay="grid"):
    """(5,H,W)+(H,W)+(H,W) → (th,tw,3) uint8 RGB. 색보정은 gl.js 와 같은 식."""
    # ① 밴드별 p2/p98 — webapp.py:211-216 과 문자 그대로 같다 (유효화소 전체, 근사 없음)
    v = valid.astype(bool)
    lo = np.empty(3, np.float32); hi = np.empty(3, np.float32)
    for k, b in enumerate((2, 1, 0)):                 # R, G, B 순으로 담는다
        a = x[b][v]
        lo[k], hi[k] = (np.percentile(a, [2, 98]) if a.size else (0.0, 1.0))

    # ② 축소 → 스트레치 순서. cv2.resize 는 float16 을 못 받아 밴드별로 float32 변환한다
    #    (전치해서 3채널을 한 번에 줄이면 2.2배 느리다 — 조사 실측).
    small = np.dstack([cv2.resize(x[b].astype(np.float32), (tw, th),
                                  interpolation=cv2.INTER_AREA) for b in (2, 1, 0)])
    col = np.clip((small - lo) / np.maximum(hi - lo, 1e-6), 0, 1)

    # ③ 무효화소 감쇠 — gl.js:99 `if (valid < 0.5) col *= 0.30`
    #    축소했으니 이진이 아니라 유효비율로 부드럽게 섞는다.
    vf = cv2.resize(v.astype(np.float32), (tw, th), interpolation=cv2.INTER_AREA)
    col *= (0.30 + 0.70 * vf)[..., None]

    alg = _blockmax(lab == 1, tw, th)                 # 놓치면 안 되는 쪽 = 최댓값
    if overlay == "detail":                           # 상세뷰와 완전 동일한 3색 칠하기
        exc = _blockmax(lab == 255, tw, th)
        zer = _blockmax(lab == 0, tw, th)
        aw = min(1.0, ALPHA + 0.15)                   # gl.js:95 제외는 조금 더 불투명
        col = np.where(zer[..., None], col * (1 - ALPHA) + BLUE * ALPHA, col)
        col = np.where(exc[..., None], col * (1 - aw) + WHITE * aw, col)
        col = np.where(alg[..., None], col * (1 - ALPHA) + GREEN * ALPHA, col)
    else:                                             # 격자 기본 — 물빛이 비쳐야 오탐을 가른다
        exc = _blockfrac(lab == 255, tw, th) > EXC_FRAC
        col = np.where(exc[..., None], col * 0.55 + 0.45, col)            # 제외 = 흐린 흰색
        col = np.where(alg[..., None], col * 0.45 + GREEN * 0.55, col)    # 녹조 = 반투명 초록
        # 대청호 수면이 연녹색이라 초록만으로는 최악의 경우 인접 물과 구분이 안 된다
        # (조사 실측 색차 ΔE 최소 45.5 → 마젠타 윤곽을 더하면 74.3). 1px 윤곽으로 보완한다.
        ring = cv2.dilate(alg.view(np.uint8), np.ones((3, 3), np.uint8)) - alg.view(np.uint8)
        col = np.where((ring > 0)[..., None], MAGENTA, col)

    return (np.clip(col, 0, 1) * 255 + 0.5).astype(np.uint8)


# ────────────────────────── 지표 ──────────────────────────
def metrics(x, valid, edit, lab, th_hi):
    """조사에서 육안 대조로 살아남은 축만 계산한다.

    버린 것: glint_frac·glint2_frac(물 면적과 스피어만 -0.34 = 물이 적은 프레임을 세는 것뿐,
    육안으로 정반사가 확실한 프레임에서 0.0000 이었다) · 밴드 포화율(반사율이 0~1 정규화가
    아니라 물리적 의미가 없다) · nir_tail(algae_out_water 와 중복).
    """
    H, W = valid.shape
    npx = H * W
    d = {}

    ndci = _ndci(x)
    nds = algae_rule.box_blur(ndci)                   # 7px 박스평균 — 저장 규칙과 같은 창
    water = (_ndwi(x) > algae_rule.WATER_LO) & valid  # 구멍메우기 **전** 물마스크
    core = edit == 0                                  # 자동 판정 영역(물 안쪽)
    region = (edit != 1) & valid
    a1 = lab == 1
    n1 = int(a1.sum())
    n255 = int((lab == 255).sum())

    d["n_algae"] = n1
    d["p_ignore"] = n255 / npx
    d["p_algae"] = n1 / max(npx - n255, 1)            # 학습에 실제로 쓰는 화소 기준
    d["core_px"] = int(core.sum())

    # 규칙이 버린 화소 — 조각정리(ALGAE_MIN=400)가 얼마나 뒤집었나 = 판정 불안정
    raw = (nds > th_hi) & region
    d["dropped_px"] = int((raw & (lab == 0)).sum())

    if n1:
        # C1 물가 띠 — 물 경계에서 20px 이내에 붙은 녹조 비율
        #
        # ⚠️ core 에 0 화소가 하나도 없으면(= 프레임 전체가 열린 물) cv2.distanceTransform 은
        #    거리를 못 재고 FLT_MAX(3.403e38) 를 전 화소에 채운다. 그대로 median 을 내면
        #    float32 누산이 넘쳐 inf 가 되고, json.dump 가 표준이 아닌 `Infinity` 를 써서
        #    **브라우저 JSON.parse 가 통째로 실패한다**(실측 36프레임). 여기서 갈라 준다.
        #    이 경우 '물 경계가 없다' = 경계에 붙은 녹조도 없다 → 0.0 이 의미상 맞다.
        if core.all():
            d["near_wedge20_frac"] = 0.0
            d["dwater_med"] = None
        else:
            dt = cv2.distanceTransform(core.astype(np.uint8), cv2.DIST_L2, 5)
            dv = dt[a1]
            d["near_wedge20_frac"] = float((dv <= 20).mean())
            d["dwater_med"] = float(np.median(dv.astype(np.float64)))
        # C2 고립 물체 — 물마스크 밖인데 녹조. 구멍메우기가 섬을 물로 삼킨 자리다
        d["algae_out_water"] = float((~water[a1]).mean())
        # C3 프레임 가장자리 — 정합 crop 잔재의 육지·나무
        bm = np.zeros((H, W), bool)
        bm[:BORDER, :] = bm[-BORDER:, :] = True
        bm[:, :BORDER] = bm[:, -BORDER:] = True
        d["border12_frac"] = float((a1 & bm).sum() / n1)
        # C4 파편·필라멘트 — 둘레비 1.0 = 전 화소가 경계 = 1px 실오라기
        er = cv2.erode(a1.view(np.uint8), np.ones((3, 3), np.uint8))
        d["perim_ratio"] = float((n1 - int(er.sum())) / n1)
        nc, _, stt, _ = cv2.connectedComponentsWithStats(a1.view(np.uint8), 8)
        ar = stt[1:, cv2.CC_STAT_AREA].astype(np.int64)
        d["n_cc"] = int(nc - 1)
        d["cc_small_area_frac"] = float(ar[ar < 1000].sum() / n1)
        # C5 경계선 라벨 — 임계 바로 위에 걸친 녹조 비율(임계를 조금만 움직여도 뒤집힌다)
        sv = nds[a1]
        d["marg002_frac"] = float((sv < th_hi + 0.02).mean())
        d["ndci_algae_med"] = float(np.median(sv))
    else:
        for k in ("near_wedge20_frac", "dwater_med", "algae_out_water", "border12_frac",
                  "perim_ratio", "cc_small_area_frac", "marg002_frac", "ndci_algae_med"):
            d[k] = None
        d["n_cc"] = 0
    return d


# ────────────────────────── 프레임 1장 ──────────────────────────
def sig_of(stem, th):
    """캐시 서명. 라벨·편집·임계·생성규칙 중 하나라도 바뀌면 달라진다.

    라벨 서명만 썸네일 파일명에 들어간다 — 썸네일은 임계에 의존하지 않기 때문이다
    (임계는 이미 label 에 반영돼 있다). 지표는 임계를 직접 쓰므로 서명에 포함한다.

    GEN(생성규칙 버전)이 서명에 들어가는 것이 중요하다. 서명이 **데이터만** 덮으면
    색·지표 공식을 고쳐도 옛 캐시가 그대로 살아남아 낡은 값을 낸다. 규칙을 고쳤으면
    GEN 을 올려서 전량을 다시 만든다(전량 90초).
    """
    ls = os.stat(stem + "_label.npy")
    lab_sig = f"{GEN}-{ls.st_size}-{ls.st_mtime_ns}"
    try:
        es = os.stat(stem + "_edit.npy").st_mtime_ns
    except OSError:
        es = 0
    return lab_sig, f"{lab_sig}.{es}.{th:.4f}"


def thumb_path(date, cid, lab_sig):
    return os.path.join(OUT, "thumbs", date, f"{cid}.{lab_sig}.webp")


def work(job):
    """프레임 1장 = 썸네일 + 지표. 배열을 한 번만 읽어 둘 다 만든다."""
    date, cid, th_hi, tw, th, overlay, quality, force = job
    stem = os.path.join(SRC, date, f"IMG_{cid}")
    try:
        lab_sig, full_sig = sig_of(stem, th_hi)
        tp = thumb_path(date, cid, lab_sig)
        # 썸네일만 있고 지표 캐시가 없을 수도 있으니 지표는 항상 낸다. 썸네일만 건너뛴다.
        need_thumb = force or not os.path.exists(tp)

        x = np.load(stem + "_x.npy").astype(np.float32)
        valid = np.load(stem + "_valid.npy").astype(bool)
        edit = np.load(stem + "_edit.npy").astype(np.uint8)
        lab = np.load(stem + "_label.npy").astype(np.uint8)

        nbytes = 0
        if need_thumb:
            im = render(x, valid, lab, tw, th, overlay)
            ok, buf = cv2.imencode(".webp", im[:, :, ::-1],   # cv2 는 BGR 로 받는다
                                   [cv2.IMWRITE_WEBP_QUALITY, quality])
            if not ok:
                raise RuntimeError("webp 인코딩 실패")
            b = buf.tobytes()
            os.makedirs(os.path.dirname(tp), exist_ok=True)
            # 한글 경로에서 cv2.imwrite 는 예외 없이 조용히 실패한다 → imencode + open 을 쓴다.
            # 원자적 교체 — 반쪽 파일이 서빙되는 일이 없다.
            tmp = tp + ".tmp"
            with open(tmp, "wb") as f:
                f.write(b)
            os.replace(tmp, tp)
            nbytes = len(b)
            _drop_stale(os.path.dirname(tp), cid, os.path.basename(tp))

        m = metrics(x, valid, edit, lab, th_hi)
        m.update(date=date, cid=cid, sig=full_sig,
                 thumb=f"thumbs/{date}/{cid}.{lab_sig}.webp")
        return {"ok": True, "row": m, "made": int(need_thumb), "bytes": nbytes}
    except Exception as e:
        return {"ok": False, "date": date, "cid": cid, "err": f"{type(e).__name__}: {e}"}


def _drop_stale(dirpath, cid, keep):
    """같은 cid 의 옛 서명 썸네일 정리 — 라벨이 바뀌면 옛 그림이 남지 않는다."""
    pre = cid + "."
    for f in os.listdir(dirpath):
        if f.startswith(pre) and f != keep:
            try:
                os.remove(os.path.join(dirpath, f))
            except OSError:
                pass


# ────────────────────────── 의심도 순위 ──────────────────────────
def rank(rows, npx):
    """축별 순위의 **최솟값**(rank-min)으로 정렬한다. 가중합을 쓰면 안 된다.

    가중합으로 정렬했더니 섬을 통째로 녹조로 찍은 프레임이 하위 12위에 들어갔다(조사 실측).
    섬은 물 경계에서 멀고 덩어리가 깨끗해서 '형태 나쁨' 항목이 전부 0 이기 때문이다.
    축마다 '정상의 모양'이 다르므로 섞으면 반드시 축 하나가 파묻힌다.
    → 어떤 축에서든 1등이면 전체 1등으로 올린다.
    """
    def g(r, k, dv=0.0):
        v = r.get(k)
        return dv if v is None else float(v)

    for r in rows:
        n = float(r.get("n_algae") or 0)
        r["심각도"] = {
            "C1": n * g(r, "near_wedge20_frac"),
            "C2": n * g(r, "algae_out_water") * (g(r, "near_wedge20_frac", 1.0) < 0.3),
            "C3": n * g(r, "border12_frac"),
            "C4": n * g(r, "cc_small_area_frac") * (g(r, "perim_ratio") > 0.3),
            "C5": n * g(r, "marg002_frac") * (g(r, "marg002_frac") > 0.4),
            "C6": g(r, "p_ignore") * npx * (g(r, "p_ignore") >= 0.20),
            "C7": g(r, "dropped_px") * (g(r, "dropped_px") >= 3000),
        }

    # 축별 내림차순 순위. 심각도 0 인 프레임은 그 축에서 빠진다(가장 뒤로 보낸다).
    BIG = len(rows) + 1
    order = {r["date"] + r["cid"]: {} for r in rows}
    for ax in AXES:
        vals = [(r["심각도"][ax], r) for r in rows if r["심각도"][ax] > 0]
        vals.sort(key=lambda t: -t[0])
        for i, (_, r) in enumerate(vals, 1):
            order[r["date"] + r["cid"]][ax] = i

    for r in rows:
        o = order[r["date"] + r["cid"]]
        if o:
            ax = min(o, key=lambda a: o[a])
            r["주축"] = f"{ax}_{AXES[ax]}"
            r["순위키"] = o[ax]
        else:
            r["주축"] = None
            r["순위키"] = BIG
        # 동률 정리용 = 그 프레임에서 가장 큰 오염 규모(화소)
        r["오염px"] = int(max(r["심각도"].values()))
        r["심각도"] = {k: round(v, 1) for k, v in r["심각도"].items() if v > 0}

    rows.sort(key=lambda r: (r["순위키"], -r["오염px"], r["date"], r["cid"]))
    for i, r in enumerate(rows, 1):
        r["검수순서"] = i
    return rows


def add_date_z(rows):
    """촬영일 대비 녹조 비율이 얼마나 튀는가 (MAD 기준 z). 순위에는 안 쓰고 표시만 한다.

    촬영일별 녹조 비율이 0.29%~5.1% 로 18배 차이나서 전체 기준으로는 비교가 안 된다.
    """
    by = {}
    for r in rows:
        by.setdefault(r["date"], []).append(r)
    for date, rs in by.items():
        v = np.array([r["p_algae"] for r in rs], np.float64)
        med = float(np.median(v))
        mad = float(np.median(np.abs(v - med))) * 1.4826
        for r, p in zip(rs, v):
            r["z_p_algae"] = round(float((p - med) / mad), 2) if mad > 1e-12 else 0.0


# ────────────────────────── 캐시 ──────────────────────────
def cache_path(date):
    return os.path.join(OUT, "_cache", f"{date}.json")


def load_cache(date):
    p = cache_path(date)
    if not os.path.exists(p):
        return {}
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}


def save_cache(date, d):
    p = cache_path(date)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)


def date_threshold(date):
    """촬영일 임계 = max(_meta.json brush.threshold, NDCI_MIN).

    24일 중 7일은 캘리브레이션이 하한에 붙어(-0.5996) 실효 임계가 0.0 이다.
    원값을 그대로 쓰면 지표가 어긋나므로 반드시 하한을 먹인 값을 쓴다(algae_rule:187 과 동일).
    """
    mp = os.path.join(SRC, date, "_meta.json")
    th = 0.10
    if os.path.exists(mp):
        try:
            th = json.load(open(mp, encoding="utf-8")).get("brush", {}).get("threshold", 0.10)
        except Exception:
            pass
    return max(float(th), algae_rule.NDCI_MIN)


# ────────────────────────── main ──────────────────────────
def main():
    ap = argparse.ArgumentParser(description="검수용 썸네일 + 의심도 지표 생성")
    ap.add_argument("--dates", default="", help="쉼표로 구분. 비우면 전 촬영일")
    ap.add_argument("--force", action="store_true", help="캐시 무시하고 전량 재생성")
    ap.add_argument("--workers", type=int, default=12, help="프로세스 수 (실측 12개가 최적)")
    ap.add_argument("--size", default=f"{TW}x{TH}", help="썸네일 크기 (기본 180x132)")
    ap.add_argument("--overlay", choices=("grid", "detail"), default="grid",
                    help="grid=녹조·제외만 칠함(기본) / detail=상세뷰와 동일한 3색")
    ap.add_argument("--quality", type=int, default=QUALITY)
    a = ap.parse_args()

    tw, th_px = (int(v) for v in a.size.lower().split("x"))
    if not os.path.isdir(SRC):
        print(f"!! 전처리 폴더가 없다: {SRC}")
        return 1

    all_dates = sorted(d for d in os.listdir(SRC) if os.path.isdir(os.path.join(SRC, d)))
    run_dates = [d for d in a.dates.split(",") if d] or all_dates
    unknown = [d for d in run_dates if d not in all_dates]
    if unknown:
        print(f"!! 없는 촬영일: {', '.join(unknown)}")
        return 1

    # ── 할 일 목록 + 캐시 조회 ─────────────────────────────
    t0 = time.perf_counter()
    jobs, cached, caches = [], {}, {}
    for d in run_dates:
        thr = date_threshold(d)
        cache = load_cache(d)
        caches[d] = cache
        p = os.path.join(SRC, d)
        cids = sorted(f[4:8] for f in os.listdir(p) if f.endswith("_label.npy"))
        for cid in cids:
            stem = os.path.join(p, f"IMG_{cid}")
            lab_sig, full_sig = sig_of(stem, thr)
            hit = cache.get(cid)
            if (not a.force and hit and hit.get("sig") == full_sig
                    and os.path.exists(thumb_path(d, cid, lab_sig))):
                cached[(d, cid)] = hit
            else:
                jobs.append((d, cid, thr, tw, th_px, a.overlay, a.quality, a.force))
    n_all = len(jobs) + len(cached)
    print(f"촬영일 {len(run_dates)}개 · 프레임 {n_all}장 "
          f"(재사용 {len(cached)} · 생성 {len(jobs)}) · 목록 {time.perf_counter()-t0:.2f}s",
          flush=True)

    # ── 생성 ────────────────────────────────────────────
    rows, made, byt, errs = list(cached.values()), 0, 0, []
    if jobs:
        t1 = time.perf_counter()
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            for k, res in enumerate(ex.map(work, jobs, chunksize=4), 1):
                if res["ok"]:
                    rows.append(res["row"])
                    made += res["made"]; byt += res["bytes"]
                else:
                    errs.append(res)
                if k % 200 == 0 or k == len(jobs):
                    el = time.perf_counter() - t1
                    eta = el / k * (len(jobs) - k)
                    print(f"  {k}/{len(jobs)}  {el:6.1f}s  "
                          f"{el/k*1000:5.1f} ms/장  남은시간 {eta/60:4.1f}분  "
                          f"{byt/1048576:6.1f} MiB", flush=True)
        print(f"생성 {made}장 · {time.perf_counter()-t1:.1f}s · {byt/1048576:.1f} MiB", flush=True)
    for e in errs:
        print(f"  [실패] {e['date']}/{e['cid']}  {e['err']}")

    # ── 캐시 갱신 (생성한 촬영일만) ─────────────────────────
    touched = {}
    for r in rows:
        touched.setdefault(r["date"], {})[r["cid"]] = r
    for d in run_dates:
        if d in touched:
            save_cache(d, touched[d])

    # ── 이번에 안 돌린 촬영일은 캐시에서 붙여 전체 색인을 만든다 ──
    #    캐시가 옛 생성규칙(GEN)으로 만들어졌으면 색인 안에서 버전이 섞인다. 조용히 넘기면
    #    "왜 어떤 날만 지표가 다르지" 를 나중에 추적하게 되므로 여기서 세어 알린다.
    stale, missing = {}, []
    for d in all_dates:
        if d in run_dates:
            continue
        c = load_cache(d)
        if not c:
            missing.append(d)
            continue
        for cid, r in c.items():
            if not str(r.get("sig", "")).startswith(GEN + "-"):
                stale[d] = stale.get(d, 0) + 1
            rows.append(r)
    if missing:
        print(f"  (색인에 없는 촬영일 {len(missing)}개 — 아직 한 번도 안 돌렸다: "
              f"{', '.join(missing[:5])}{' 외' if len(missing) > 5 else ''})")
    if stale:
        n = sum(stale.values())
        print(f"  !! 옛 생성규칙 캐시 {n}장이 섞였다 ({', '.join(sorted(stale))}). "
              f"--dates 없이 한 번 돌려 전량을 {GEN} 로 맞출 것")

    if not rows:
        print("!! 색인에 넣을 프레임이 없다")
        return 1

    # ── 순위 매기기 ──────────────────────────────────────
    # C6(제외과다) 심각도를 화소 단위로 환산하려면 실제 프레임 크기가 필요하다
    sample = os.path.join(SRC, rows[0]["date"], f"IMG_{rows[0]['cid']}_valid.npy")
    H, W = np.load(sample, mmap_mode="r").shape
    npx = H * W
    add_date_z(rows)
    rows = rank(rows, npx)

    by_date = {}
    for r in rows:
        by_date.setdefault(r["date"], []).append(r)
    dates_info = [{
        "date": d,
        "frames": len(rs),
        "녹조비율중앙": round(float(np.median([x["p_algae"] for x in rs])), 5),
        "임계": round(date_threshold(d), 4),
        "최상위검수순서": min(x["검수순서"] for x in rs),
    } for d, rs in sorted(by_date.items())]

    doc = {
        "생성시각": time.strftime("%Y-%m-%d %H:%M:%S"),
        "생성규칙": GEN,
        "프레임수": len(rows),
        "프레임크기": [W, H],
        "썸네일": {"폭": tw, "높이": th_px, "형식": "webp", "품질": a.quality,
                   "오버레이": a.overlay, "경로": "thumbs/<촬영일>/<cid>.<라벨서명>.webp"},
        "축": {k: f"{k}_{v}" for k, v in AXES.items()},
        "정렬": "축별 순위의 최솟값(rank-min) 오름차순, 동률은 오염px 내림차순",
        "촬영일": dates_info,
        "프레임": rows,
    }
    os.makedirs(OUT, exist_ok=True)
    ip = os.path.join(OUT, "review_index.json")
    # allow_nan=False 는 일부러다. 파이썬 json 은 기본값으로 inf/nan 을 `Infinity`·`NaN` 으로
    # 쓰는데 이건 표준 JSON 이 아니라 **브라우저 JSON.parse 가 파일 전체를 거부한다.**
    # 실제로 그런 값이 새어 화면이 통째로 안 뜬 적이 있다(distanceTransform FLT_MAX).
    # 조용히 넘기지 말고 여기서 터뜨려 생성 단계에서 잡는다.
    with open(ip, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    axc = {}
    for r in rows:
        axc[r["주축"] or "없음"] = axc.get(r["주축"] or "없음", 0) + 1
    print(f"색인 {ip}  {os.path.getsize(ip)/1048576:.1f} MiB  프레임 {len(rows)}")
    print("주축 분포: " + " · ".join(f"{k} {v}" for k, v in sorted(axc.items())))
    print(f"총 {time.perf_counter()-t0:.1f}s")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # 한국어 Windows 콘솔(cp949) 가드
    except Exception:
        pass
    sys.exit(main())
