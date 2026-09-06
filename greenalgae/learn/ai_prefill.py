# -*- coding: utf-8 -*-
r"""AI 사전 라벨 — 학습된 모델로 '육지'와 '육지 테두리'만 미리 칠한다.

⚠ 2026-08-27 — 육지가 독립 클래스(edit 4)가 됐지만 **이 도구는 그대로 edit 1
  (물·녹조 없음)로 적는다.** 육지는 사람이 직접 칠한다 (사용자 결정).

수작업을 줄이려고 어느 정도 학습된 모델을 앞에 세우는 것이지, 정답을 모델에게
맡기는 게 아니다. 그래서 **모델 값은 두 군데에만 쓴다**:

    edit 1 (녹조 없음)  ← NDCI 는 "녹조"라는데 모델은 "아니다" 라는 곳
                          = 육지·나무·정반사. 사람이 제일 많이 칠하던 부분이다.
                          (육지 확정은 사람 몫 — edit 4 는 여기서 안 쓴다)
    edit 3 (학습 제외)  ← 위 육지 영역의 **테두리**를 반지름 r 원으로 두른 띠.
                          모델도 사람도 경계는 몇 픽셀씩 틀린다 → 아예 빼 버린다.
    edit 0              ← 나머지 전부. 물은 건드리지 않는다.

**녹조(1)는 절대 칠하지 않는다.** 물의 녹조 유무는 지금까지처럼 NDCI 임계값이
정한다 (webapp.save_capture 의 규칙 그대로). 모델이 "여기 녹조"라고 해도 무시한다.

왜 이 규칙으로 육지가 잡히나 — 식생은 RedEdge 반사가 커서 NDCI 가 높다. 그래서
임계값만 쓰면 육지가 통째로 녹조로 잡히고, 사람은 그걸 지우느라 시간을 다 쓴다.
모델은 5밴드 문맥을 보고 육지를 녹조로 착각하지 않는다 → 둘의 불일치 = 육지.

    land = valid & (NDCI > 임계) & (모델 확률 <= τ)

사람이 이미 칠한 화소는 절대 덮지 않는다. 다시 돌려도 사람 손질은 그대로 남는다
(직전 AI 자국을 _ai.npy 로 기억해 두고 그것만 걷어낸 뒤 다시 깐다).

저장물 (촬영일 폴더):
    IMG_XXXX_edit.npy   사람 편집 + AI 제안이 합쳐진 편집 상태 (라벨링 앱이 읽는다)
    IMG_XXXX_ai.npy     이번에 AI 가 깐 것만 (0·1·3) — 재실행 시 걷어내는 용도

의존성: torch (추론) · opencv-python (모폴로지). 둘 다 지연 임포트라
라벨링만 하는 팀원의 환경은 이 파일을 부르지 않는 한 영향을 받지 않는다.
"""
import glob
import json
import os
import sys

import numpy as np

# 한국어 Windows 콘솔(cp949)에서 '—' 등을 출력하다 UnicodeEncodeError 로 죽는 것을 막는다
# (webapp.py · make_algae_labels.py 와 동일 가드).
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# 저장소 루트를 경로에 넣어 greenalgae.detect.model 을 쓴다 (체크포인트가 이 구조로 저장돼 있다).
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# 2026-09-06 — **4-클래스 모델이면 육지·그림자를 제 이름으로 적는다** (사용자 결정).
#
# 그 전에는 여기서 찾은 것이 사실상 육지인데도 「물(녹조 없음)」(edit 1) 로 적었다.
# 육지 라벨은 사람이 확정하기로 했었기 때문이다. 이제 모델이 네 클래스를 배웠으니
# 모델이 말한 것을 그 이름 그대로 적는다 — 물·육지·그림자가 한 칸에 뭉쳐 있으면
# 재학습이 그 셋을 못 가른다.
#
# **녹조는 여전히 안 칠한다.** 녹조 유·무는 NDCI 임계값이 정하는 것이고 (사람이
# 화면에서 손잡이로 옮긴다), 모델이 그 자리를 먼저 채우면 임계값이 할 일이 없다.
#
# 레거시(1-채널) 모델은 녹조 유·무만 배웠다 — 그때는 예전대로 물(1)과 띠(3)만 낸다.
from greenalgae.learn import codes                                  # noqa: E402

E_NO = codes.EDIT_WATER       # 물 (녹조 없음) — 레거시 모델이 찾은 육지가 여기로 간다
E_IGNORE = codes.EDIT_IGNORE  # 학습 제외 (테두리)
E_LAND = codes.EDIT_LAND      # 육지   ← 4-클래스 모델일 때만
E_SHADOW = codes.EDIT_SHADOW  # 그림자 ← 4-클래스 모델일 때만

ARCHS = ("unet", "unet_se", "attunet")   # greenalgae.model.get_model 이 아는 이름

TILE = 512        # 슬라이딩 윈도 크기 (infer.py 와 같은 값)
OVERLAP = 128
MIN_AREA = 128    # 이보다 작은 육지 조각·구멍은 잡티로 보고 정리한다 (px)

_models = {}      # {체크포인트 경로: (model, mean, std, tau, arch, out_ch)}


# ────────────────────────── 모델 목록 ──────────────────────────
def list_models(models_dir):
    """models_dir 아래 체크포인트 목록. runs/<이름>/best.pt 와 runs/*.pt 를 본다.

    텐서는 mmap 으로 열어 메타(arch·τ·IoU)만 읽는다 — 90MB짜리라도 즉시 끝난다.
    """
    import torch

    paths = sorted(glob.glob(os.path.join(models_dir, "*", "best.pt")))
    paths += sorted(glob.glob(os.path.join(models_dir, "*.pt")))
    out = []
    for p in paths:
        d = os.path.dirname(p)
        name = os.path.basename(d) if os.path.basename(p) == "best.pt" \
            else os.path.splitext(os.path.basename(p))[0]
        if name.startswith("_"):          # runs/_test 같은 실험 부스러기는 목록에서 뺀다
            continue
        info = {"path": os.path.normpath(p), "name": name,
                "arch": "?", "tau": None, "iou": None, "epoch": None, "error": None}
        # 못 읽는 체크포인트는 조용히 건너뛰지 않는다 — 목록에서 사라지면 사용자는
        # '모델이 아예 없다'고 오해하고 원인을 영영 못 찾는다. 이유를 달아서 내보낸다.
        ck = None
        for kw in ({"mmap": True}, {}):    # mmap 은 torch 2.1+ 다. 안 되면 통째로 읽는다
            try:
                ck = torch.load(p, map_location="cpu", weights_only=False, **kw)
                break
            except Exception as e:
                info["error"] = f"{type(e).__name__}: {e}"
        if ck is None:
            out.append(info)
            continue
        info["error"] = None
        if not hasattr(ck, "get"):
            info["error"] = (f"체크포인트 형식이 아니다 ({type(ck).__name__}). "
                             f"train.py 가 저장한 dict 여야 한다")
            out.append(info)
            continue
        if "model" not in ck:
            info["error"] = f"'model'(state_dict) 키가 없다. 들어있는 키: {list(ck)[:8]}"
        info["arch"] = str(ck.get("arch", "?"))
        if info["arch"] not in ARCHS:
            info["error"] = f"모르는 arch '{info['arch']}' (아는 것: {', '.join(ARCHS)})"
        for k, dst, fn in (("tau", "tau", lambda v: round(float(v), 3)),
                           ("best", "iou", lambda v: round(float(v), 4)),
                           ("epoch", "epoch", int)):
            try:
                if ck.get(k) is not None:
                    info[dst] = fn(ck[k])
            except Exception:
                pass                      # 메타 하나가 이상해도 목록에선 빠지지 않는다
        # best.json 이 있으면 지표를 그쪽으로 (평가 시점 값이 더 정확하다)
        bj = os.path.join(d, "best.json")
        if os.path.isfile(bj):
            try:
                j = json.load(open(bj, encoding="utf-8"))
                info["iou"] = round(float(j.get("iou", info["iou"] or 0)), 4)
                if j.get("tau") is not None:
                    info["tau"] = round(float(j["tau"]), 3)
                if j.get("epoch") is not None:
                    info["epoch"] = int(j["epoch"])
            except Exception:
                pass
        del ck
        out.append(info)
    # 성능 좋은 것부터
    out.sort(key=lambda r: -(r["iou"] or 0))
    return out


def load_model(path, device=None):
    """체크포인트 → (model, mean, std, tau, arch, out_ch). 같은 파일은 한 번만 올린다."""
    import torch
    from greenalgae.detect.model import get_model, out_ch_of

    key = (os.path.abspath(path), os.path.getmtime(path))
    if key in _models:
        return _models[key]

    dev = device or ("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(path, map_location=dev, weights_only=False)
    arch = str(ck.get("arch", "unet"))
    out_ch = out_ch_of(ck)               # 모델을 만들기 전에 클래스 수를 알아야 한다
    model = get_model(arch, 5, int(ck.get("base", 32)), out_ch=out_ch).to(dev).eval()
    model.load_state_dict(ck["model"])
    mean = np.asarray(ck["mean"], np.float32).reshape(5, 1, 1)
    std = np.maximum(np.asarray(ck["std"], np.float32), 1e-6).reshape(5, 1, 1)
    tau = float(ck.get("tau", 0.5))
    # 모델이 몇 클래스를 말할 수 있나 — 출력층 채널이 곧 답이다.
    #   1 = 레거시(녹조 이진). 육지·그림자를 배운 적이 없다.
    #   3·4 = 0 물 · 1 녹조 · 2 육지 (· 3 그림자)   ← greenalgae/learn/codes.py
    _models.clear()               # 90MB×N 을 들고 있을 이유가 없다 — 한 개만 유지
    _models[key] = (model, mean, std, tau, arch, out_ch)
    return _models[key]


def device_name():
    try:
        import torch
        return torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"
    except Exception:
        return "?"


# ────────────────────────── 추론 ──────────────────────────
def _starts(n, tile, step):
    s = list(range(0, n - tile + 1, step))
    if not s or s[-1] != n - tile:
        s.append(n - tile)
    return s


def predict_prob(model, x_raw, mean, std, tile=TILE, overlap=OVERLAP):
    """x_raw (5,H,W) 반사율 → 녹조 확률 (H,W) float32.

    타일을 겹쳐 돌리고 hann 창으로 섞는다 (infer.py 와 같은 방식) — 타일 경계에
    줄이 생기면 그 줄을 따라 육지 판정이 흔들려서 테두리가 지저분해진다.
    """
    import torch

    dev = next(model.parameters()).device
    x = torch.from_numpy((x_raw.astype(np.float32) - mean) / std)[None].to(dev)
    _, _, H, W = x.shape

    ph, pw = max(0, tile - H), max(0, tile - W)
    if ph or pw:
        x = torch.nn.functional.pad(x, (0, pw, 0, ph), mode="reflect")
    Hp, Wp = H + ph, W + pw
    step = max(1, tile - overlap)
    win = torch.hann_window(tile, periodic=False, device=dev).clamp_min(1e-3)
    win = win[:, None] * win[None, :]
    acc_p = torch.zeros(Hp, Wp, device=dev)
    acc_w = torch.zeros(Hp, Wp, device=dev)
    with torch.no_grad():
        for y in _starts(Hp, tile, step):
            for xx in _starts(Wp, tile, step):
                p = torch.sigmoid(model(x[:, :, y:y + tile, xx:xx + tile]).float())
                acc_p[y:y + tile, xx:xx + tile] += p[0, 0] * win
                acc_w[y:y + tile, xx:xx + tile] += win
    prob = (acc_p / acc_w.clamp_min(1e-6))[:H, :W]
    return prob.cpu().numpy().astype(np.float32)



def predict_classes(model, x_raw, mean, std, tile=TILE, overlap=OVERLAP):
    """x_raw (5,H,W) 반사율 → **클래스 판정** (H,W) uint8. 4-클래스 모델용.

    predict_prob 는 `sigmoid(채널 0)` 을 쓴다 — 녹조 하나만 배운 옛 모델의 방식이다.
    4-클래스 모델의 채널 0 은 **물**이라 거기에 sigmoid 를 씌우면 뜻이 없는 수가
    나온다 (실측 2026-09-06 — 그 값으로 육지를 찾고 있었다). 여기서는 채널 축에
    softmax 를 씌우고 가장 큰 것을 고른다.

    타일을 겹쳐 돌리고 hann 창으로 섞는 것은 predict_prob 와 같다 — 타일 경계에
    줄이 생기면 그 줄을 따라 판정이 흔들려 테두리가 지저분해진다. 섞는 대상은
    로짓이 아니라 **확률**이다 (로짓은 타일마다 눈금이 달라 섞으면 뜻이 어긋난다).
    """
    import torch

    dev = next(model.parameters()).device
    x = torch.from_numpy((x_raw.astype(np.float32) - mean) / std)[None].to(dev)
    _, _, H, W = x.shape

    ph, pw = max(0, tile - H), max(0, tile - W)
    if ph or pw:
        x = torch.nn.functional.pad(x, (0, pw, 0, ph), mode="reflect")
    Hp, Wp = H + ph, W + pw
    step = max(1, tile - overlap)
    win = torch.hann_window(tile, periodic=False, device=dev).clamp_min(1e-3)
    win = win[:, None] * win[None, :]

    acc_w = torch.zeros(Hp, Wp, device=dev)
    acc_p = None
    with torch.no_grad():
        for y in _starts(Hp, tile, step):
            for xx in _starts(Wp, tile, step):
                p = torch.softmax(model(x[:, :, y:y + tile, xx:xx + tile]).float(), dim=1)[0]
                if acc_p is None:
                    acc_p = torch.zeros(p.shape[0], Hp, Wp, device=dev)
                acc_p[:, y:y + tile, xx:xx + tile] += p * win
                acc_w[y:y + tile, xx:xx + tile] += win
    prob = (acc_p / acc_w.clamp_min(1e-6))[:, :H, :W]
    return prob.argmax(0).to(torch.uint8).cpu().numpy()


# ────────────────────────── 육지 · 테두리 ──────────────────────────
def _disk(r):
    """반지름 r 원형 커널. 네모 커널로 부풀리면 테두리 모서리가 각진다."""
    import cv2
    r = max(1, int(r))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _drop_small(m, min_area):
    """min_area 보다 작은 연결영역을 지운다. m: uint8 0/1."""
    import cv2
    if min_area <= 1:
        return m
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    out = np.zeros_like(m)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= min_area:
            out[lab == i] = 1
    return out


def fill_holes(m):
    """완전히 둘러싸인 구멍을 **전부** 메운다. m: uint8 0/1.

    화면 가장자리에 닿은 배경은 '바깥 물'이므로 남기고, 육지에 갇힌 배경만 메운다.
    크기 제한을 두지 않는 게 핵심이다 — 도로·그늘·모델 오탐 같은 큰 구멍이 남으면
    (a) 그 안이 임계값 자동 판정으로 넘어가 육지 한복판에 녹조가 찍히고
    (b) 구멍마다 테두리 띠가 따로 생겨 '학습 제외' 안쪽에 녹조가 갇힌다.
    """
    import cv2
    inv = (1 - m).astype(np.uint8)
    n, lab, _, _ = cv2.connectedComponentsWithStats(inv, 4)   # 배경은 4-이웃
    if n <= 1:
        return m
    outside = np.zeros(n, bool)
    for edge in (lab[0, :], lab[-1, :], lab[:, 0], lab[:, -1]):
        outside[np.unique(edge)] = True                        # 가장자리에 닿음 = 바깥
    out = m.copy()
    out[(lab > 0) & ~outside[lab]] = 1                         # 갇힌 배경 = 구멍 → 육지
    return out


def clean_land(land, min_area=MIN_AREA):
    """육지 마스크의 잡티·구멍 정리. bool → bool.

    임계값과 모델이 스치듯 어긋난 몇 픽셀짜리 점이 그대로 남으면, 그 점마다
    테두리 띠가 생겨 화면이 하얗게 뒤덮인다. 열기→닫기→작은 조각 제거→구멍 전부 메움.
    """
    import cv2
    br = cv2.BORDER_REPLICATE
    m = land.astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, _disk(2), borderType=br)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, _disk(3), borderType=br)
    m = _drop_small(m, min_area)                       # 물 위 잡티 제거
    m = fill_holes(m)                                  # 육지 안 구멍은 크기 불문 전부
    return m.astype(bool)


def border_ring(land, radius):
    """육지 테두리를 반지름 radius 원으로 두른 띠 (안쪽 r · 바깥쪽 r).

    dilate ⊖ erode 를 원형 커널로 한다 = 경계에서 원 반지름만큼 퍼진 폭 2r 띠.
    """
    import cv2
    if radius <= 0:
        return np.zeros_like(land, bool)
    br = cv2.BORDER_REPLICATE
    m = land.astype(np.uint8)
    k = _disk(radius)
    # BORDER_REPLICATE — 화면 가장자리를 '물'로 보면 이미지 테두리에 띠가 생긴다.
    out = cv2.dilate(m, k, borderType=br)
    inn = cv2.erode(m, k, borderType=br)
    return (out.astype(bool) & ~inn.astype(bool))


def ndci_from_refl(x_raw):
    """원본 반사율 (5,H,W) [B,G,R,RE,NIR] → NDCI (H,W). webapp._ndci 와 같은 식."""
    R, RE = x_raw[2].astype(np.float32), x_raw[3].astype(np.float32)
    den = RE + R
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (RE[m] - R[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


def seal_interior(e, fill=None):
    """**학습 제외(3) 띠로 둘러싸인 안쪽은 무조건 녹조 없음(1)** 으로 채운다.

    화면 가장자리에서 '제외가 아닌' 화소만 밟고 들어갈 수 없는 영역 = 띠 안쪽이다.
    clean_land 가 구멍을 다 메우므로 보통은 이미 1 이지만, 형태 연산 결과에 기대지
    않고 여기서 못 박는다 — 띠 안에 녹조가 한 점이라도 갇히면 '육지 한복판의 녹조'
    라는 말이 안 되는 정답이 학습에 들어간다.
    """
    import cv2
    free = (e != E_IGNORE).astype(np.uint8)      # 띠가 아닌 곳 = 지나다닐 수 있는 곳
    n, lab, _, _ = cv2.connectedComponentsWithStats(free, 4)
    if n <= 1:
        return e
    outside = np.zeros(n, bool)
    for edge in (lab[0, :], lab[-1, :], lab[:, 0], lab[:, -1]):
        outside[np.unique(edge)] = True          # 가장자리에 닿으면 바깥과 통한다
    e = e.copy()
    # 4-클래스에서는 띠 안쪽이 육지다 — 물로 채우면 「육지 한복판의 물」이 된다
    e[(lab > 0) & ~outside[lab]] = E_NO if fill is None else fill
    return e


def propose_edit(prob, ndci, valid, tau, thresh, radius, min_area=MIN_AREA,
                 ignore_only=False):
    """모델 확률 + NDCI → AI 편집 제안 (uint8 0·1·3).

    녹조(2)는 만들지 않는다 — 녹조 판정은 임계값 몫이다.

    ignore_only=True — **경계 학습 제외(3)만** 낸다. 육지 칠(1)은 버린다.
      레거시(2-클래스) 모델용이다. 그 모델은 녹조 유·무만 배웠고 육지·그림자는
      모른다. 그러니 그 모델이 낸 「녹조 아님」을 사람이 칠한 육지·그림자 위에
      덮으면 안 된다 — 배운 적 없는 것으로 배운 것을 지우는 꼴이다.
      경계 띠는 land 영역의 바깥선이라 여전히 쓸모 있다 (오류가 몰리는 자리).
    """
    land = valid & (ndci > thresh) & (prob <= tau)
    land = clean_land(land, min_area)            # 구멍을 다 메운 뒤라 테두리는 바깥선 하나뿐
    ring = border_ring(land, radius) & valid

    e = np.zeros(prob.shape, np.uint8)
    if not ignore_only:
        e[land] = E_NO
    e[ring] = E_IGNORE            # 테두리가 이긴다 (경계는 아예 빼는 게 목적)
    if ignore_only:
        return e                  # 띠만 — 안쪽을 봉할 육지 칠이 없다
    return seal_interior(e)       # 띠 안쪽에 녹조가 갇히는 일은 없다


def propose_edit_4c(cls, valid, radius, min_area=MIN_AREA):
    """4-클래스 판정 → AI 편집 제안 (0 · 3 · 4 · 5).

    칠하는 것은 **육지 · 그림자 · 학습 제외** 셋뿐이다.

    물(0)과 녹조(1)는 **안 칠한다.** 녹조 유·무는 NDCI 임계값 몫이고, 물은 「아무것도
    안 칠한 자리」가 곧 물이다 — 굳이 칠하면 사람이 녹조로 고쳐 둔 자리를 도로 덮는다.

    띠는 육지 바깥선이다 (물·육지 경계가 오류가 몰리는 자리라 학습에서 뺀다 —
    docs/DESIGN.md §2). 그림자에는 띠를 두르지 않는다: 그림자 경계는 물과 물 사이라
    화소가 어긋나도 「물이냐 육지냐」가 갈리지 않는다.
    """
    land = clean_land((cls == codes.LABEL_LAND) & valid, min_area)
    shadow = _drop_small(((cls == codes.LABEL_SHADOW) & valid).astype(np.uint8),
                         min_area).astype(bool)
    ring = border_ring(land, radius) & valid

    e = np.zeros(cls.shape, np.uint8)
    e[shadow] = E_SHADOW
    e[land] = E_LAND              # 육지가 그림자를 이긴다 (뭍에 진 그늘은 뭍이다)
    e[ring] = E_IGNORE            # 테두리가 이긴다 (경계는 아예 빼는 게 목적)
    return seal_interior(e, fill=E_LAND)


def merge_edit_ai_first(prev_edit, ai, ai_can=None):
    """**AI 결과를 쓰되, 사람이 칠한 「학습 제외」는 지킨다.** (2026-08-29)

    ai_can — AI 가 **판단할 수 있는** edit 값 집합. None 이면 전부.
      레거시(2-클래스) 모델은 `{E_IGNORE}` 다 — 경계 제외만 말할 수 있다.
      3·4-클래스 모델이 나오면 육지·그림자가 여기 들어간다.

        학습 제외가 없는 자리  → AI 우선
        학습 제외가 있는 자리  → 수작업 우선

    왜 제외만 지키나 — 경계는 모델도 사람도 몇 화소씩 틀리는 자리라 애초에 학습에서
    빼는 것이 목적이다(docs/DESIGN.md §2). 사람이 그어 둔 그 띠는 AI 가 덮으면
    안 된다. 나머지(물·녹조·육지)는 AI 판단을 그대로 받는다.

    AI 가 스스로 친 테두리도 그대로 남으므로 제외는 **양쪽의 합집합**이 된다.

    ⚠ 사람이 칠한 물·녹조·육지를 덮는다. 되돌리려면 `--restore` (백업은 처음 한 번만).
    """
    ai = ai.astype(np.uint8)
    human = prev_edit.astype(np.uint8)
    if ai_can is None:
        out = ai.copy()                       # AI 가 전부 말할 수 있다 → 통째로 받는다
    else:
        out = human.copy()                    # 못 말하는 클래스는 사람 것을 지킨다
        for v in ai_can:
            out[ai == v] = v
    out[human == E_IGNORE] = E_IGNORE         # 사람이 그은 제외 띠는 언제나 산다
    return out


def merge_edit(prev_edit, prev_ai, ai):
    """사람 편집을 지키면서 AI 제안을 깐다 (기본).

    prev_ai 는 직전에 AI 가 깐 것. 그 자국 중 사람이 손대지 않은 화소만 걷어내고
    새 제안을 넣는다 → 반경/모델을 바꿔 몇 번을 다시 돌려도 사람 손질은 남는다.
    """
    human = prev_edit.astype(np.uint8).copy()
    if prev_ai is not None:
        human[(prev_ai > 0) & (human == prev_ai)] = 0
    out = human.copy()
    fill = (human == 0) & (ai > 0)
    out[fill] = ai[fill]
    return out


# ────────────────────────── 캡처 한 장 ──────────────────────────
def backup_once(st):
    """사람이 만든 원본을 딱 한 번만 백업한다. 반환: 이번에 새로 뜬 백업 목록.

    '한 번만' 이 핵심이다. 매번 덮으면 두 번째 AI 실행이 첫 번째 AI 결과를 원본으로
    저장해 버려서, 정작 사람이 칠한 것은 영영 사라진다.
    """
    made = []
    for kind in ("edit", "label"):
        src, dst = f"{st}_{kind}.npy", f"{st}_{kind}.orig.npy"
        if os.path.exists(src) and not os.path.exists(dst):
            np.save(dst, np.load(src))
            made.append(os.path.basename(dst))
    return made


def restore_capture(dirpath, cid):
    """백업(.orig.npy)을 되돌린다. 반환: 되돌린 파일 수."""
    st = os.path.join(dirpath, f"IMG_{cid}")
    n = 0
    for kind in ("edit", "label"):
        src = f"{st}_{kind}.orig.npy"
        if os.path.exists(src):
            np.save(f"{st}_{kind}.npy", np.load(src))
            n += 1
    if n and os.path.exists(st + "_ai.npy"):
        os.remove(st + "_ai.npy")        # AI 자국 기록도 지운다 (원본 상태로 복귀)
    return n


def clear_capture(dirpath, cid, thresh=None):
    """AI 가 깐 자국만 걷어낸다. 사람이 칠한 것은 그대로 둔다. (2026-08-30)

    `_ai.npy` 는 「이번에 AI 가 깐 것만」 이라, 그 자리 중 **사람이 손대지 않은 화소**
    (edit 이 아직 AI 값 그대로인 곳)만 0 으로 되돌리면 된다. merge_edit 이 다시 깔 때
    쓰는 규칙과 같다 — 사람 손질은 몇 번을 지우고 다시 깔아도 남는다.

    label.npy 가 있으면 새 edit 으로 다시 만든다 (thresh 를 줘야 한다). 사람이 저장한
    적이 없어 label 이 없으면 건드리지 않는다.

    반환 {edit, label, ai} — 바뀐 파일 수.
    """
    st = os.path.join(dirpath, f"IMG_{cid}")
    ap_path, ep = st + "_ai.npy", st + "_edit.npy"
    out = {"edit": 0, "label": 0, "ai": 0}
    if not os.path.exists(ap_path):
        return out
    ai = np.load(ap_path).astype(np.uint8)
    if os.path.exists(ep):
        edit = np.load(ep).astype(np.uint8)
        edit[(ai > 0) & (edit == ai)] = codes.EDIT_AUTO     # 사람이 안 만진 AI 자국만
        np.save(ep, edit)
        out["edit"] = 1
        lp = st + "_label.npy"
        if os.path.exists(lp) and thresh is not None:
            x = np.load(st + "_x.npy").astype(np.float32)
            valid = np.load(st + "_valid.npy").astype(bool)
            R_, RE = x[2], x[3]
            den = RE + R_
            nd = np.zeros_like(den, np.float32)
            m = np.abs(den) > 1e-9
            nd[m] = (RE[m] - R_[m]) / den[m]
            label = (np.clip(nd, -1, 1) > thresh).astype(np.uint8)
            codes.apply_edit(label, edit)
            label[~valid] = codes.IGNORE
            np.save(lp, label)
            out["label"] = 1
    os.remove(ap_path)
    out["ai"] = 1
    return out


def counts_text(r):
    """진행 문구 — 무엇을 얼마나 깔았나. 화면과 콘솔이 같은 문장을 쓴다.

    4-클래스면 육지·그림자를 제 이름으로 센다. 레거시(1-채널)는 예전대로 「육지」로
    적지만 실제로 적힌 값은 물(1)이다 — 그 모델은 육지를 배운 적이 없다.
    """
    if r.get("land") or r.get("shadow"):
        return "육지 %s  그림자 %s  제외 %s" % (format(r.get("land", 0), ","),
                                          format(r.get("shadow", 0), ","),
                                          format(r["ignore"], ","))
    return "육지 %s  제외 %s" % (format(r["no"], ","), format(r["ignore"], ","))


def prefill_capture(dirpath, cid, bundle, thresh, radius, min_area=MIN_AREA,
                    overwrite=False, ai_first=False):
    """캡처 한 장에 AI 제안을 깐다. 반환: {no, ignore, edit, backed_up}.

    overwrite=False (기본) — 사람이 칠한 화소는 그대로 두고 빈 곳만 채운다.
    overwrite=True        — 사람 손질을 **전부 지우고** AI 결과로 교체한다.
                            지우기 전에 _edit.orig.npy · _label.orig.npy 로 한 번 백업한다.
    ai_first=True         — AI 우선. 사람이 칠한 **「학습 제외」만** 지키고 나머지는
                            AI 결과로 간다 (merge_edit_ai_first). 백업은 overwrite 와 같다.

    _label.npy 는 여기서 만들지 않는다 — 호출부(webapp)가 정한다.
    """
    model, mean, std, tau, _, out_ch = bundle
    # 레거시(1채널) 모델은 녹조 유·무만 배웠다 → 경계 제외만 낸다.
    # 육지·그림자를 배운 적 없는 모델이 사람이 칠한 그것들을 덮으면 안 된다.
    legacy = out_ch <= 1
    st = os.path.join(dirpath, f"IMG_{cid}")
    x = np.load(st + "_x.npy").astype(np.float32)
    valid = np.load(st + "_valid.npy").astype(bool)

    if legacy:
        ai_can = {E_IGNORE}
        prob = predict_prob(model, x, mean, std)
        ndci = ndci_from_refl(x)
        ai = propose_edit(prob, ndci, valid, tau, thresh, radius, min_area,
                          ignore_only=ai_first)
    else:
        # 4-클래스 모델 — 말할 수 있는 것은 육지·그림자·띠 셋이다. 녹조·물은 안 칠하므로
        # ai_can 에서도 뺀다: None(=전부) 으로 두면 사람이 칠한 녹조를 0 으로 덮는다.
        ai_can = {E_IGNORE, E_LAND, E_SHADOW}
        cls = predict_classes(model, x, mean, std)
        ai = propose_edit_4c(cls, valid, radius, min_area)

    backed = []
    prev_edit_path = st + "_edit.npy"
    if overwrite:
        backed = backup_once(st)
        edit = ai.copy()                  # 사람 흔적(녹조 칠한 것 포함) 전부 교체
    elif ai_first:
        backed = backup_once(st)          # 사람 물·녹조·육지를 덮으므로 한 번 떠 둔다
        prev_edit = (np.load(prev_edit_path).astype(np.uint8)
                     if os.path.exists(prev_edit_path) else np.zeros(valid.shape, np.uint8))
        edit = merge_edit_ai_first(prev_edit, ai, ai_can)
    else:
        prev_edit = (np.load(st + "_edit.npy").astype(np.uint8)
                     if os.path.exists(st + "_edit.npy") else np.zeros(valid.shape, np.uint8))
        prev_ai = (np.load(st + "_ai.npy").astype(np.uint8)
                   if os.path.exists(st + "_ai.npy") else None)
        edit = merge_edit(prev_edit, prev_ai, ai)

    np.save(st + "_ai.npy", ai)
    np.save(st + "_edit.npy", edit)
    return {"no": int((ai == E_NO).sum()), "ignore": int((ai == E_IGNORE).sum()),
            "land": int((ai == E_LAND).sum()), "shadow": int((ai == E_SHADOW).sum()),
            "edit": edit, "backed_up": backed}


def captures_in(dirpath):
    return sorted(f[4:-6] for f in os.listdir(dirpath)
                  if f.startswith("IMG_") and f.endswith("_x.npy"))


# ────────────────────────── CLI (앱 없이 돌릴 때) ──────────────────────────
def main():
    import argparse
    ap = argparse.ArgumentParser(description="AI 사전 라벨 — 육지·테두리만 미리 칠한다")
    ap.add_argument("--ckpt", help="체크포인트 (runs/unet2/best.pt 등)")
    ap.add_argument("--data", required=True, help="촬영일 폴더 (IMG_*_x.npy 가 있는 곳)")
    ap.add_argument("--thresh", type=float, default=-0.03, help="NDCI 임계값")
    ap.add_argument("--radius", type=int, default=16, help="테두리 제외 반경 (px · 기본 16)")
    ap.add_argument("--tau", type=float, default=None, help="기본값 = 체크포인트의 τ")
    ap.add_argument("--ai-first", action="store_true",
                    help="AI 우선 — 사람이 칠한 「학습 제외」만 지키고 나머지는 AI 결과로")
    ap.add_argument("--overwrite", action="store_true",
                    help="사람이 칠한 라벨을 AI 결과로 교체 (원본은 .orig.npy 로 백업)")
    ap.add_argument("--restore", action="store_true",
                    help="백업(.orig.npy)을 되돌리고 끝낸다")
    a = ap.parse_args()

    if a.restore:
        caps = captures_in(a.data)
        n = sum(1 for cid in caps if restore_capture(a.data, cid))
        print(f"복구 완료 — {n}/{len(caps)}장을 사람이 만든 원본으로 되돌렸다.")
        return
    if not a.ckpt:
        raise SystemExit("--ckpt 가 필요하다 (--restore 일 때만 생략 가능)")

    bundle = load_model(a.ckpt)
    if a.tau is not None:
        bundle = (*bundle[:3], float(a.tau), bundle[4], bundle[5])
    print(f"모델 {bundle[4]}  τ={bundle[3]:.2f}  출력 {bundle[5]}채널  장치={device_name()}")
    if a.ai_first and bundle[5] <= 1:
        print("  레거시(2-클래스) 모델 — AI 우선은 **경계 학습 제외만** 낸다 "
              "(육지·그림자·녹조는 사람 것을 그대로 둔다)")

    caps = captures_in(a.data)
    if a.overwrite:
        print("!! 덮어쓰기 — 사람이 칠한 라벨이 AI 결과로 교체된다 "
              "(원본은 *_edit.orig.npy · *_label.orig.npy 로 백업, --restore 로 복구)")
    for i, cid in enumerate(caps, 1):
        r = prefill_capture(a.data, cid, bundle, a.thresh, a.radius,
                            overwrite=a.overwrite, ai_first=a.ai_first)
        bk = f"  백업 {len(r['backed_up'])}" if r["backed_up"] else ""
        print(f"[{i:3d}/{len(caps)}] IMG_{cid}  {counts_text(r)}{bk}")
    print(f"완료 — {len(caps)}장. 라벨링 앱에서 확인·수정하고 저장할 것.")


if __name__ == "__main__":
    main()
