# -*- coding: utf-8 -*-
r"""라벨링 웹앱 — 서버 (docs/DESIGN.md §2·§3).

    녹조누리 서버가 /api/label/<…> 를 이 모듈의 dispatch() 에 넘긴다 (web/api/server.py).
    2026-08-26 까지는 독립 서버(:8765 · 라벨링.bat)였다 — 앱 넷을 한 서버·한 화면으로
    합치면서 HTTP 껍데기(Handler·main)를 걷고 라우팅 함수만 남겼다.

라벨은 3-상태다 (docs/DESIGN.md §2). 사람은 최소한만 칠하고, 물의 녹조 유무는
NDCI 임계값이 자동으로 정한다.

    edit 0 = 자동      → NDCI > 임계 ? 녹조(1) : 없음(0)
         1 = 물 (녹조 없음) → 0   (정반사·그림자 오탐)
         2 = 녹조 있음  → 1   (놓친 녹조·스컴)
         3 = 학습 제외  → 255 (땅↔물·스컴↔땅 경계)
         4 = 육지       → 2   (2026-08-27 신설 · codes.py 참고)

저장 (label.npy, uint8):
    label = (NDCI > 임계) ? 1 : 0        # NDCI = (RedEdge−Red)/(RedEdge+Red), NDWI 안 씀
    codes.apply_edit 이 덮는다 (물 0 · 녹조 1 · 육지 2 · 그림자 3 · 제외 255) · label[~valid] = 255

[AI 사전 라벨] (docs/DESIGN.md §2.1) — 학습된 모델로 **육지(edit 1)** 와 그 **테두리
(edit 3)** 만 미리 깔아 수작업을 줄인다. 녹조 유무는 여기서도 NDCI 임계값이 정한다.
규칙·이유는 greenalgae/learn/ai_prefill.py 머리말. torch·opencv 는 그때만 지연 임포트하므로,
라벨링만 하는 팀원 환경은 이 기능을 안 쓰는 한 그대로 돌아간다.

numpy 만 쓴다 (torch·opencv 는 AI 사전 라벨 때만 지연 임포트).
"""
import json
import os
import re
import sys
import threading

import numpy as np

from greenalgae.learn import codes

# 한국어 Windows 콘솔(cp949)에서 시작 안내의 '—' 등 출력 시 UnicodeEncodeError 로
# 서버가 시작도 못 하고 죽는 것을 막는다 (make_algae_labels.py 와 동일 가드).
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


PRE_STRIDE = int(os.environ.get("ALGAE_PRE_STRIDE", "4"))
"""전처리 기본 stride — 물러난 전처리.bat 과 같은 값이다(archive/bat/).
두 길이 다른 학습셋을 만들면 안 되므로 옮길 때 값을 그대로 가져왔다."""
BAND_SCALE = 4.0 / 65535.0        # 반사율 → uint16 (정반사로 1.0 넘는 값까지 담는다)
IGNORE = 255
# 데이터셋 공통 NDCI 임계값. _meta.json 에 값이 없을 때만 쓰는 최후 기본값이며,
# greenalgae/learn/preprocess.py 의 NDCI_THRESH 와 반드시 같아야 한다.
NDCI_THRESH = -0.03

# 촬영일별 녹조 강도 (참고용) — 지역 프로필에서 (config/regions.json · algae)
from greenalgae import regions as _regions   # noqa: E402
ALGAE = _regions.algae()

ROOT = "./dataset"
# 데이터가 여러 폴더로 갈려 있다 — 학습셋(dataset/) · 재검수 전(dataset_archive/) ·
# 라벨링 대기(dataset_pending/). ROOTS 는 '읽을 곳 전부', ROOT 는 '새로 전처리한 결과를
# 쓸 곳'이다. 하나만 보면 (a) 다른 폴더의 촬영일이 목록에서 사라지고 (b) 이미 전처리된
# 날이 '원본만 있음'으로 떠서 다시 전처리하라고 권하게 된다 — 그러면 학습셋이 오염된다.
ROOTS = [ROOT]
HERE = os.path.dirname(os.path.abspath(__file__))
# 아래 세 경로는 tools/ 가 루트에 있던 시절 기준이라 dirname 이 한 겹 모자랐다
# (MODELS 만 v1/ 로 옮길 때 고쳐졌다). 저장소 루트 기준으로 맞춘다 — 셋 다 --옵션으로 바꿀 수 있다.
PROJECT = os.path.dirname(os.path.dirname(HERE))          # greenalgae/learn/ → v1/ → 저장소 루트
# 라벨 의심 목록 (greenalgae/learn/find_label_issues.py 산출). 있으면 앱에 '의심' 탭이 생긴다.
SUSPECTS = os.path.join(PROJECT, "report", "label_suspects.csv")
# 전수 평가 리포트 (greenalgae/learn/eval_all.py 산출). full/ 의 6패널 이미지를 앱에서 열어 본다.
REPORT = os.path.join(PROJECT, "report")
# 원본 촬영일 폴더들이 있는 곳 (--raw 로 바꿀 수 있다). 앱에서 전처리를 돌릴 때 쓴다.
RAW = _regions.active()["raw"]                 # 활성 지역의 원본 폴더
BAND_DIRS = ("Blue", "Green", "Red", "Rededge", "Nir")
# 학습된 체크포인트가 있는 곳 (--models). 앱의 'AI 사전 라벨'에서 모델을 고른다.
MODELS = os.path.join(PROJECT, "runs")

_cache = {}
_lock = threading.Lock()

# 전처리 작업 상태 {촬영일: {state, stage, done, total, msg, error}}
_jobs = {}
_job_lock = threading.Lock()
_job_queue = []                 # (date, stride) — 전처리는 한 번에 하나

# AI 사전 라벨 작업 상태 {촬영일: {state, done, total, msg, error, cancel}}
_aijobs = {}
_ai_lock = threading.Lock()
_ai_queue = []                  # (date, opts) — AI 사전 라벨은 GPU 한 번에 하나


# ────────────────────────── 설정 (원본 폴더 기억) ──────────────────────────
# 앱에서 고른 원본 폴더를 다음 실행에도 그대로 쓰도록 ROOT(결과 폴더, git 제외)에 남긴다.
def _config_path():
    return os.path.join(ROOT, "_labeler.json")


def _load_config():
    try:
        with open(_config_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_config(**kv):
    cfg = _load_config()
    cfg.update(kv)
    try:
        os.makedirs(ROOT, exist_ok=True)
        with open(_config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ────────────────────────── 원본 → 전처리 ──────────────────────────
def date_root(date):
    """이 촬영일이 실제로 들어있는 폴더. 없으면 쓰기 대상(ROOT)을 돌려준다.

    앞쪽 ROOTS 가 우선이므로, 같은 날짜가 두 폴더에 있으면 먼저 지정한 쪽을 쓴다.
    """
    for r in ROOTS:
        if os.path.isdir(os.path.join(r, date)):
            return r
    return ROOT


def _caps_in(p):
    try:
        return sorted(f[4:-6] for f in os.listdir(p)
                      if f.startswith("IMG_") and f.endswith("_x.npy"))
    except OSError:
        return []


def raw_dates():
    """원본 촬영일 폴더 목록 (5밴드 폴더가 다 있는 것만) + 전처리 진행 상태."""
    out = []
    if not os.path.isdir(RAW):
        return out
    for d in sorted(os.listdir(RAW)):
        p = os.path.join(RAW, d)
        if not os.path.isdir(p) or not all(
                os.path.isdir(os.path.join(p, b)) for b in BAND_DIRS):
            continue
        try:                      # 캡처 수 추정 = Blue 폴더의 tif 개수
            n = sum(1 for f in os.listdir(os.path.join(p, "Blue"))
                    if f.lower().endswith(".tif"))
        except OSError:
            n = 0
        # 어느 폴더든 이미 전처리돼 있으면 그걸로 친다. ROOT 만 보면 이미 끝난 날을
        # '전처리 필요'로 띄우고, 누르면 학습셋 폴더에 덮어써 버린다.
        pre = len(_caps_in(os.path.join(date_root(d), d)))
        pct, tag = ALGAE.get(d, (0.0, "?"))
        out.append({"date": d, "raw_captures": n, "preprocessed": pre,
                    "algae": pct, "algae_tag": tag, "job": job_status(d)})
    out.sort(key=lambda r: -r["algae"])
    return out


def set_raw(path):
    """앱에서 고른 원본 폴더로 바꾼다. 유효하면 다음 실행에도 쓰도록 기억한다."""
    global RAW
    p = os.path.abspath(os.path.expanduser(str(path or "").strip().strip('"')))
    if not path or not str(path).strip():
        return {"ok": False, "error": "폴더 경로가 비어 있다."}
    if not os.path.isdir(p):
        return {"ok": False, "error": f"폴더를 찾을 수 없다: {p}"}
    RAW = p
    _save_config(raw=p)
    _regions.set_path(_regions.active_id(), "raw", p)   # 지역 프로필에도 (다음 실행의 진실)
    dates = raw_dates()
    return {"ok": True, "raw": p, "dates": dates, "warn": (
        None if dates else
        "이 폴더 안에서 날짜 폴더(20220812 …)를 찾지 못했다. 상위/하위 폴더인지 확인할 것.")}


def browse_folder():
    """OS 폴더 선택 창을 띄운다 (별도 프로세스의 tkinter). 취소하면 빈 경로."""
    code = (
        "import sys, tkinter as tk\n"
        "from tkinter import filedialog\n"
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
        "p = filedialog.askdirectory(title='원본 촬영일 폴더 선택',\n"
        "    initialdir=(sys.argv[1] if len(sys.argv) > 1 else ''))\n"
        "r.destroy()\n"
        "sys.stdout.buffer.write((p or '').encode('utf-8'))\n"
    )
    init = RAW if os.path.isdir(RAW) else ""
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}   # 콘솔 창 안 뜨게
    try:
        import subprocess
        r = subprocess.run([sys.executable, "-c", code, init],
                           capture_output=True, timeout=300, **kw)
        return {"path": r.stdout.decode("utf-8", "replace").strip()}
    except Exception as e:
        return {"error": f"폴더 창을 열 수 없다 ({e}). 경로를 직접 붙여넣을 것."}


def job_status(date):
    with _job_lock:
        j = _jobs.get(date)
        if not j:
            return {"state": "idle"}
        out = dict(j)
        if out.get("state") == "queued":
            out["queue_pos"] = next((i for i, x in enumerate(_job_queue, 1)
                                     if x[0] == date), 0)
            out["msg"] = "대기 %d번째" % out["queue_pos"] if out["queue_pos"] else "대기 중"
        return out


def start_job(date, stride=PRE_STRIDE):
    """전처리를 백그라운드 스레드로 시작. 이미 돌고 있으면 그대로 둔다.

    `stride` 는 **N 장마다 한 장**이다. 프레임 중첩이 70~80% 라 1 로 두면 사실상
    같은 그림이 서너 장씩 학습셋에 들어간다 (`preprocess.py:184` 도 3~4 를 권한다).
    예전에는 앱이 1 로 못 박고 있었고, 고르려면 전처리.bat 을 따로 써야 했다.
    """
    with _job_lock:
        j = _jobs.get(date)
        if j and j.get("state") == "running":
            return dict(j)
        for d, other in _jobs.items():       # 동시에 여러 개 돌리면 디스크·CPU가 엉킨다
            if d != date and other.get("state") == "running":
                if not any(x[0] == date for x in _job_queue):
                    _job_queue.append((date, int(stride)))
                _jobs[date] = {"state": "queued", "stage": "wait", "done": 0, "total": 0,
                               "msg": "대기 중", "error": None}
                return dict(_jobs[date], queue_pos=len(_job_queue),
                            msg="대기 %d번째" % len(_job_queue))
        _jobs[date] = {"state": "running", "stage": "start", "done": 0, "total": 0,
                       "msg": "준비 중…", "error": None}

    def prog(stage, done, total, msg):
        with _job_lock:
            j = _jobs.get(date)
            if j is not None:
                j.update(stage=stage, done=int(done), total=int(total), msg=str(msg))

    def run():
        try:
            sys.path.insert(0, HERE)
            # 지연 임포트 — 라벨링만 하는 팀원은 cv2/tifffile/PIL 없이도 앱이 뜬다.
            import preprocess as pp
            pp.build_one(date, RAW, ROOT, stride, 0, progress=prog)
            with _job_lock:
                j = _jobs[date]
                if j.get("stage") == "error":
                    j.update(state="error", error=j.get("msg"))
                else:
                    j.update(state="done", msg=j.get("msg") or "완료")
            with _lock:
                _cache.clear()          # 새 데이터 → 캐시 무효화
        except ImportError as e:
            with _job_lock:
                _jobs[date].update(state="error", error=(
                    f"전처리에 필요한 패키지가 없다 ({e}).  "
                    f"명령창에서:  pip install numpy tifffile opencv-python pillow"))
        except Exception as e:
            import traceback
            traceback.print_exc()
            with _job_lock:
                _jobs[date].update(state="error", error=str(e))
        finally:
            _start_next_preprocess()

    threading.Thread(target=run, daemon=True).start()
    return job_status(date)


def _start_next_preprocess():
    """방금 전처리가 끝났으면 대기열 첫 촬영일을 이어서 시작한다."""
    with _job_lock:
        if any(j.get("state") == "running" for j in _jobs.values()) or not _job_queue:
            return
        date, stride = _job_queue.pop(0)
        # start_job 이 새 상태를 설치하도록 queued 표식을 걷는다.
        _jobs.pop(date, None)
    start_job(date, stride)


# ────────────────────────── AI 사전 라벨 ──────────────────────────
# 학습된 모델로 '육지(녹조 없음)'와 '육지 테두리(학습 제외)'만 미리 칠해 둔다.
# 녹조 유무는 지금까지처럼 NDCI 임계값이 정한다 — 모델 값을 쓰지 않는다.
# 자세한 규칙은 greenalgae/learn/ai_prefill.py 머리말 참고.
def folders():
    """어디에 무엇이 쌓이는지. 앱 안에서 파일을 만지려면 먼저 **보여야** 한다.

    경로만 적어 두면 사람은 그 폴더가 실제로 있는지, 안에 뭐가 얼마나 들었는지
    알 수 없어서 결국 탐색기를 따로 연다. 그래서 여는 단추까지 여기서 준다.
    """
    def gb(path):                      # 폴더 용량 — 큰 폴더에서 느려지지 않게 얕게 센다
        tot = 0
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    tot += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
            if tot > 200 << 30:        # 200GB 넘어가면 그만 — 표시에는 충분하다
                break
        return round(tot / (1 << 30), 1)

    out = []
    raw_days = [r for r in os.listdir(RAW)] if os.path.isdir(RAW) else []
    out.append({"key": "raw", "name": "원본 (드론 촬영)", "path": os.path.abspath(RAW),
                "exists": os.path.isdir(RAW),
                "note": f"날짜 폴더 {len(raw_days)}개" if raw_days else "날짜 폴더 없음",
                "gb": gb(RAW) if os.path.isdir(RAW) else None, "pick": True})

    ds = date_dirs()
    out.append({"key": "root", "name": "학습셋 (전처리·라벨)", "path": os.path.abspath(ROOT),
                "exists": os.path.isdir(ROOT),
                "note": (f"촬영일 {len(ds)}일 · 캡처 {sum(d['captures'] for d in ds)}장 · "
                         f"라벨 {sum(d['done'] for d in ds)}장") if ds else "자료 없음",
                "gb": gb(ROOT) if os.path.isdir(ROOT) else None})

    ml = model_list()
    out.append({"key": "models", "name": "모델 (학습 결과)", "path": ml["dir"],
                "exists": os.path.isdir(MODELS),
                "note": (f"체크포인트 {len(ml['models'])}개" if ml.get("models")
                         else (ml.get("error") or "없음")),
                "gb": gb(MODELS) if os.path.isdir(MODELS) else None})
    return out


def reveal(path):
    """탐색기로 연다. **아는 폴더 아래**만 — 창을 여는 것도 바깥에서 시키면 안 된다."""
    if not path:
        return {"ok": False, "error": "경로가 없다"}
    tgt = os.path.abspath(path)
    ok = any(tgt == os.path.abspath(r) or tgt.startswith(os.path.abspath(r) + os.sep)
             for r in [RAW, ROOT, MODELS, REPORT] + ROOTS)
    if not ok:
        return {"ok": False, "error": "아는 폴더가 아니다"}
    if not os.path.isdir(tgt):
        return {"ok": False, "error": "폴더가 아직 없다"}
    try:
        if sys.platform == "win32":
            os.startfile(tgt)                                   # noqa: S606
        else:
            import subprocess
            subprocess.Popen(["xdg-open", tgt])
        return {"ok": True}
    except OSError as e:
        return {"ok": False, "error": str(e)}


def model_list():
    """고를 수 있는 체크포인트 목록. 실패해도 '왜' 를 반드시 같이 돌려준다.

    여기서 원인을 안 붙이면 앱에는 '모델 없음'만 뜨고, 폴더 문제인지 torch 문제인지
    체크포인트 문제인지 알 길이 없다. found 는 스캔에서 눈에 띈 파일 목록이다.
    """
    import glob as _glob
    found = sorted(os.path.relpath(f, MODELS).replace("\\", "/")
                   for f in _glob.glob(os.path.join(MODELS, "*", "best.pt"))
                   + _glob.glob(os.path.join(MODELS, "*.pt")))
    base = {"models": [], "dir": os.path.abspath(MODELS), "found": found}
    if not os.path.isdir(MODELS):
        return {**base, "error": f"모델 폴더가 없다: {os.path.abspath(MODELS)}"}
    if not found:
        return {**base, "error": (
            f"{os.path.abspath(MODELS)} 안에 <이름>/best.pt 가 없다. "
            f"학습 결과 zip 을 이 아래에 풀 것.")}
    try:
        sys.path.insert(0, HERE)
        import ai_prefill as ap
        return {**base, "models": ap.list_models(MODELS), "device": ap.device_name()}
    except ImportError as e:
        return {**base, "error": (
            f"AI 추론에 필요한 패키지가 없다 ({e}).  "
            f"명령창에서:  pip install torch opencv-python")}
    except Exception as e:
        import traceback
        traceback.print_exc()             # 서버 콘솔에는 전체 스택을 남긴다
        return {**base, "error": f"{type(e).__name__}: {e}"}


def ai_status(date):
    with _ai_lock:
        j = _aijobs.get(date)
        if not j:
            return {"state": "idle"}
        out = {k: v for k, v in j.items() if k != "cancel"}
        if out.get("state") == "queued":
            out["queue_pos"] = next((i for i, x in enumerate(_ai_queue, 1)
                                     if x[0] == date), 0)
            out["msg"] = "대기 %d번째" % out["queue_pos"] if out["queue_pos"] else "대기 중"
        return out


def clear_ai(date):
    """그 촬영일의 AI 사전 라벨 자국을 걷어낸다. 사람이 칠한 것은 남는다.

    다시 깔 때 반경·모델을 바꿔 보려면 먼저 이걸로 비우는 편이 결과가 깨끗하다.
    """
    import greenalgae.learn.ai_prefill as ap
    with _ai_lock:
        j = _aijobs.get(date)
        if j and j.get("state") in ("running", "queued"):
            return {"state": "busy", "msg": f"{date} AI 사전 라벨이 진행 또는 대기 중이다."}
    p = os.path.join(date_root(date), date)
    if not os.path.isdir(p):
        return {"error": f"촬영일 폴더가 없다: {date}"}
    thresh = _date_thresh(date)
    n = {"edit": 0, "label": 0, "ai": 0}
    for cid in _caps_in(p):
        r = ap.clear_capture(p, cid, thresh)
        for k in n:
            n[k] += r[k]
    with _lock:
        for k in list(_cache):
            if k[0] == date:
                _cache.pop(k, None)
    return {"ok": True, "cleared": n["ai"], "edit": n["edit"], "label": n["label"],
            "msg": f"AI 사전 라벨 {n['ai']}장 제거"}


def ai_cancel(date):
    with _ai_lock:
        j = _aijobs.get(date)
        if j and j.get("state") == "queued":
            _ai_queue[:] = [x for x in _ai_queue if x[0] != date]
            j.update(state="idle", msg="대기 취소", error=None)
            return {k: v for k, v in j.items() if k != "cancel"}
        if j and j.get("state") == "running":
            j["cancel"] = True
            j["msg"] = "취소하는 중…"
    return ai_status(date)


def start_ai(date, opts):
    """촬영일 전체(또는 캡처 하나)에 AI 사전 라벨을 백그라운드로 깐다."""
    with _ai_lock:
        j = _aijobs.get(date)
        if j and j.get("state") == "running":
            return ai_status(date)
        for d, other in _aijobs.items():      # GPU 한 장을 여럿이 쓰면 서로 느려진다
            if d != date and other.get("state") == "running":
                if not any(x[0] == date for x in _ai_queue):
                    _ai_queue.append((date, dict(opts)))
                _aijobs[date] = {"state": "queued", "done": 0, "total": 0,
                                 "msg": "대기 중", "error": None, "cancel": False}
                return dict(_aijobs[date], queue_pos=len(_ai_queue),
                            msg="대기 %d번째" % len(_ai_queue))
        _aijobs[date] = {"state": "running", "done": 0, "total": 0,
                         "msg": "모델 올리는 중…", "error": None, "cancel": False}

    ckpt = str(opts.get("model") or "")
    thresh = float(opts.get("thresh", NDCI_THRESH))
    # 테두리 제외 폭 — 기본 16px. 경계는 모델도 사람도 몇 화소씩 틀리는 자리라
    # 넉넉히 빼는 편이 낫다 (2026-08-30 사용자 결정 · 예전 기본 5px).
    radius = max(0, int(opts.get("radius", 16)))
    only_cid = opts.get("cid") or None
    save_label = bool(opts.get("save_label", False))
    tau_ov = opts.get("tau", None)
    # 덮어쓰기: 사람이 칠한 라벨을 AI 결과로 교체한다. 이미 라벨된 캡처를 노리고
    # 쓰는 기능이라 '완료된 건 건너뛴다'와 동시에 켤 수 없다 — 켜면 아무것도 안 한다.
    overwrite = bool(opts.get("overwrite", False))
    # AI 우선 — 사람이 칠한 「학습 제외」만 지키고 나머지는 AI 결과로 (ai_prefill.merge_edit_ai_first)
    ai_first = bool(opts.get("ai_first", False)) and not overwrite
    skip_done = bool(opts.get("skip_done", True)) and not overwrite

    def fail(msg):
        with _ai_lock:
            _aijobs[date].update(state="error", error=str(msg))

    def run():
        try:
            sys.path.insert(0, HERE)
            import ai_prefill as ap                     # 지연 임포트 (torch·cv2)

            p = os.path.join(date_root(date), date)
            if not os.path.isdir(p):
                return fail(f"촬영일 폴더가 없다: {p}")
            if not os.path.isfile(ckpt):
                return fail(f"모델 파일이 없다: {ckpt}")

            bundle = ap.load_model(ckpt)
            if tau_ov is not None:
                bundle = (*bundle[:3], float(tau_ov), bundle[4], bundle[5])

            caps = [only_cid] if only_cid else ap.captures_in(p)
            if skip_done and not only_cid:
                caps = [c for c in caps
                        if not os.path.exists(os.path.join(p, f"IMG_{c}_label.npy"))]
            with _ai_lock:
                _aijobs[date].update(total=len(caps),
                                     msg=(f"{bundle[4]}  τ={bundle[3]:.2f}  "
                                          f"({ap.device_name()})"
                                          + ("  · 경계 제외만" if ai_first and bundle[5] <= 1 else "")))
            if not caps:
                with _ai_lock:
                    _aijobs[date].update(state="done", msg="새로 깔 캡처가 없다 (전부 라벨 완료)")
                return

            n_back = 0
            for i, cid in enumerate(caps, 1):
                with _ai_lock:
                    if _aijobs[date].get("cancel"):
                        _aijobs[date].update(state="done", msg=f"취소됨 — {i - 1}/{len(caps)}장 처리")
                        return
                had_label = os.path.exists(os.path.join(p, f"IMG_{cid}_label.npy"))
                r = ap.prefill_capture(p, cid, bundle, thresh, radius,
                                       overwrite=overwrite, ai_first=ai_first)
                n_back += len(r["backed_up"])
                # 덮어쓰기인데 이미 label.npy 가 있던 캡처는 label 도 다시 만든다.
                # 안 그러면 '라벨 완료'로 뜨는 캡처의 label 이 옛 사람 편집인 채로 남아
                # edit 과 어긋난다 — 학습에 그 옛 라벨이 그대로 들어간다.
                if save_label or ((overwrite or ai_first) and had_label):
                    save_capture(date, cid, r["edit"], thresh)
                with _lock:
                    _cache.pop((date, cid), None)       # 다음에 열 때 새 edit 을 읽도록
                with _ai_lock:
                    _aijobs[date].update(
                        done=i, msg=f"IMG_{cid}  육지 {r['no']:,}  제외 {r['ignore']:,}")

            with _ai_lock:
                _aijobs[date].update(state="done", msg=(
                    f"{len(caps)}장 완료" + (f"  ·  원본 {n_back}개 백업(.orig.npy)"
                                            if n_back else "")))
        except ImportError as e:
            fail(f"AI 추론에 필요한 패키지가 없다 ({e}).  "
                 f"명령창에서:  pip install torch opencv-python")
        except Exception as e:
            import traceback
            traceback.print_exc()
            fail(e)
        finally:
            _start_next_ai()

    threading.Thread(target=run, daemon=True).start()
    return ai_status(date)


def _start_next_ai():
    """방금 AI 사전 라벨이 끝났으면 대기열 첫 촬영일을 이어서 시작한다."""
    with _ai_lock:
        if any(j.get("state") == "running" for j in _aijobs.values()) or not _ai_queue:
            return
        date, opts = _ai_queue.pop(0)
        _aijobs.pop(date, None)
    start_ai(date, opts)


def suspects_list():
    """라벨 의심 캡처 목록. '수정됨'은 label.npy 가 CSV 생성 이후에 저장됐는지로 판단."""
    if not os.path.isfile(SUSPECTS):
        return {"available": False, "items": []}
    import csv as _csv
    csv_mt = os.path.getmtime(SUSPECTS)
    items = []
    with open(SUSPECTS, newline="", encoding="utf-8") as f:
        for r in _csv.DictReader(f):
            cid = r["capture"].replace("IMG_", "")
            lp = os.path.join(date_root(r["date"]), r["date"], f"IMG_{cid}_label.npy")
            items.append({
                "date": r["date"], "cid": cid, "kind": r["kind"],
                "split": r.get("split", ""),
                "agree": float(r.get("model_agree", 0) or 0),
                "score": float(r.get("suspect_score", 0) or 0),
                "fixed": os.path.exists(lp) and os.path.getmtime(lp) > csv_mt,
            })
    items.sort(key=lambda v: -v["score"])
    return {"available": True, "items": items}


def _ndci(x):
    """원본 반사율 (5,H,W) [B,G,R,RE,NIR] → NDCI (H,W). NDWI 안 씀."""
    R, RE = x[2], x[3]
    den = RE + R
    out = np.zeros_like(den, np.float32)
    m = np.abs(den) > 1e-9
    out[m] = (RE[m] - R[m]) / den[m]
    return np.clip(out, -1.0, 1.0)


# ────────────────────────── 데이터 ──────────────────────────
def date_dirs():
    """ROOTS 전부에서 촬영일을 모은다. 같은 날짜가 겹치면 앞쪽 ROOTS 가 이긴다."""
    out, seen = [], set()
    for root in ROOTS:
        if not os.path.isdir(root):
            continue
        for d in sorted(os.listdir(root)):
            p = os.path.join(root, d)
            if d in seen or not os.path.isdir(p):
                continue
            caps = _caps_in(p)
            if not caps:
                continue
            seen.add(d)
            done = ai = wait = 0
            for c in caps:
                has_lab = os.path.exists(os.path.join(p, f"IMG_{c}_label.npy"))
                has_ai = os.path.exists(os.path.join(p, f"IMG_{c}_ai.npy"))
                done += has_lab
                ai += has_ai
                # AI 가 깔아 놨는데 사람이 아직 저장하지 않은 것 = 검토 대기.
                # 화면이 「AI 는 했고 사람 손이 남았다」를 숫자로 보여줘야 다음 할 일이 보인다.
                wait += has_ai and not has_lab
            pct, tag = ALGAE.get(d, (0.0, "?"))
            lab = _labels_summary(d)
            out.append({"date": d, "captures": len(caps), "done": done, "ai": ai,
                        "ai_wait": wait,
                        "labelers": lab["labelers"], "last": lab["last"],
                        "algae": pct, "algae_tag": tag,
                        # 어느 폴더에서 왔는지 — 앱에서 학습셋/대기를 구분해 보여준다
                        "root": os.path.basename(os.path.normpath(root))})
    # 날짜순(오래된 것부터). 칸 나누기(원본·진행·완료)는 화면이 done/captures 로 하므로
    # 여기서 굳이 완료를 뒤로 밀 필요가 없다 — 칠하는 사람은 촬영일 순서로 훑는 것이 편하다.
    out.sort(key=lambda r: r["date"])
    return out


def capture_list(date):
    p = os.path.join(date_root(date), date)
    caps = sorted(f[4:-6] for f in os.listdir(p)
                  if f.startswith("IMG_") and f.endswith("_x.npy"))
    out = []
    meta = _labels_meta(date)
    for c in caps:
        st = os.path.join(p, f"IMG_{c}")
        done = os.path.exists(st + "_label.npy")
        n_edit = 0
        if os.path.exists(st + "_edit.npy"):
            e = np.load(st + "_edit.npy", mmap_mode="r")
            n_edit = int((np.asarray(e) > 0).sum())
        # AI 사전 라벨이 깔린 캡처 — 목록에서 'AI' 배지로 구분한다
        who = meta.get(c) or {}
        out.append({"cid": c, "done": done, "edited": n_edit,
                    "ai": os.path.exists(st + "_ai.npy"),
                    "by": who.get("by") or "", "at": who.get("at") or ""})
    return out


def load_capture(date, cid):
    key = (date, cid)
    with _lock:
        if key in _cache:
            return _cache[key]
    st = os.path.join(date_root(date), date, f"IMG_{cid}")
    x = np.load(st + "_x.npy").astype(np.float32)            # (5,H,W) 반사율
    valid = np.load(st + "_valid.npy")
    H, W = valid.shape

    # 사람이 칠한 편집 상태 (있으면 이어서). 없으면 전부 '자동(0)'.
    edit = np.zeros((H, W), np.uint8)
    if os.path.exists(st + "_edit.npy"):
        edit = np.load(st + "_edit.npy").astype(np.uint8)

    # 배경 표시용 밴드별 스트레치 (p2/p98). 감마·밝기 보정 없음.
    #
    # ★ 유한한 값만 넣는다. 전처리가 반사율을 float16 으로 저장하는데 범위를 넘으면
    #   +inf 가 되고(preprocess.py 의 가드 참조), np.percentile 은 그때 NaN 을 낸다.
    #   그 NaN 이 그대로 응답에 실려 화면이 죽었다 — 이제 서버가 NaN 을 안 내보내지만
    #   (web/api/server.py:_json) 여기서 애초에 만들지 않는 것이 맞다.
    v = valid.astype(bool)
    st_lo, st_hi, n_ok = [], [], 0
    for i in range(5):
        a = x[i][v]
        a = a[np.isfinite(a)]
        n_ok = max(n_ok, a.size)
        lo, hi = (np.percentile(a, [2, 98]) if a.size else (0.0, 1.0))
        st_lo.append(float(lo)); st_hi.append(float(hi))

    meta = {}
    mp = os.path.join(date_root(date), date, "_meta.json")
    if os.path.exists(mp):
        meta = json.load(open(mp, encoding="utf-8"))
    br = meta.get("brush", {})

    rec = {
        "x": np.clip(x / BAND_SCALE, 0, 65535).astype("<u2"),   # (5,H,W) uint16
        # 0/255 로 보낸다. 셰이더 uValid 는 R8(UNORM)이라 바이트 1은 1/255=0.004 로 읽혀
        # `valid < 0.5` 에 걸려 유효 픽셀까지 30%로 어두워졌다(전체 화면이 어둡던 원인).
        # 255 로 보내면 유효=1.0, 무효=0.0 로 정확히 구분된다.
        "valid": (valid.astype(np.uint8) * 255),
        "edit": edit,
        "info": {
            "date": date, "cid": cid, "w": int(W), "h": int(H),
            "bandScale": BAND_SCALE, "stretchLo": st_lo, "stretchHi": st_hi,
            # 쓸 수 있는 화소가 하나도 없는 캡처 — 원본 XMP 에 방사보정 정보가 없어
            # 반사율이 통째로 +inf 가 된 것들이다 (20230814·20230816 전량 · 여러 날의
            # 첫 프레임). 화면은 이걸 보고 「왜 안 보이는지」를 말한다.
            "broken": bool(n_ok == 0),
            # 촬영일별 NDCI 임계. 메타에 없으면 데이터셋 공통값으로 연다 — 여기 기본값이
            # 실제 라벨과 다르면, 한 캡처만 저장해도 그 날짜 라벨이 통째로 이 값 기준으로
            # 다시 만들어진다. 오류 없이 조용히 어긋나므로 절대 임의 값을 두면 안 된다.
            "threshold": br.get("threshold", NDCI_THRESH),
            "alpha": br.get("alpha", 0.65),             # 라벨 오버레이 진하기 (0·1·255 3색)
            "saved": os.path.exists(st + "_label.npy"),
            # AI 결과(6패널: RGB·정답·예측 2·오차맵 2)가 있으면 앱에 'AI 결과' 버튼이 뜬다
            "ai": os.path.isfile(os.path.join(REPORT, "full", f"{date}_IMG_{cid}.jpg")),
        },
    }
    with _lock:
        if len(_cache) > 6:
            _cache.pop(next(iter(_cache)))
        _cache[key] = rec
    return rec


def _labels_path(date):
    return os.path.join(date_root(date), date, "_labels.json")


def _labels_meta(date):
    """캡처별 누가 언제 라벨했나 — {cid: {"by": 이름, "at": 시각}}. 파일이 없으면 빈 dict."""
    try:
        with open(_labels_path(date), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _labels_summary(date):
    """이름별 라벨 수 + 마지막 작성자 — 랜딩 카드 · ⋯ 메뉴가 쓴다."""
    m = _labels_meta(date)
    by = {}
    last = None
    for cid, v in m.items():
        who = (v.get("by") or "").strip() or "(이름 없음)"
        by[who] = by.get(who, 0) + 1
        if v.get("at") and (last is None or v["at"] > last["at"]):
            last = {"by": who, "at": v["at"]}
    return {"labelers": sorted(by.items(), key=lambda kv: -kv[1]), "last": last}


def save_capture(date, cid, edit, thresh, user=None):
    """edit + NDCI 임계값 → label.npy (uint8 {0,1,2,3,255}) + edit.npy.

    코드 매핑은 `greenalgae/learn/codes.py` 한 곳에만 있다 — 맨숫자를 여기 적지 않는다.
    누가 했는지는 `_labels.json` 에.
    """
    st = os.path.join(date_root(date), date, f"IMG_{cid}")
    x = np.load(st + "_x.npy").astype(np.float32)
    valid = np.load(st + "_valid.npy").astype(bool)
    ndci = _ndci(x)

    label = (ndci > thresh).astype(np.uint8)     # 자동: 임계 위 = 녹조
    codes.apply_edit(label, edit)                 # 사람이 칠한 것을 덮는다 (물·녹조·육지·그림자·제외)
    label[~valid] = codes.IGNORE                  # 무효 → 제외
    # 검사에 valid 를 같이 준다 — 무효 화소는 칠했어도 제외로 덮이는 것이 정상이다.
    # (안 주면 가장자리에 육지를 칠할 때마다 터진다. codes.check 머리말)
    codes.check(label, edit, valid)               # 조용히 깨진 라벨을 학습까지 보내지 않는다

    np.save(st + "_label.npy", label.astype(np.uint8))
    np.save(st + "_edit.npy", edit.astype(np.uint8))
    _persist_threshold(date, thresh)
    codes.stamp_schema(os.path.join(date_root(date), date))
    try:
        import datetime as _dt
        m = _labels_meta(date)
        m[cid] = {"by": (user or "").strip(), "at": _dt.datetime.now().replace(microsecond=0).isoformat()}
        with open(_labels_path(date), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
    with _lock:
        _cache.pop((date, cid), None)
    return {"ok": True, "counts": {
        "yes": int((label == codes.LABEL_ALGAE).sum()),
        "no": int((label == codes.LABEL_WATER).sum()),
        "land": int((label == codes.LABEL_LAND).sum()),
        "shadow": int((label == codes.LABEL_SHADOW).sum()),
        "ig": int((label == codes.IGNORE).sum())}}


def _date_thresh(date, default=NDCI_THRESH):
    """그 촬영일 _meta.json 에 저장된 NDCI 임계값 (없으면 기본)."""
    mp = os.path.join(date_root(date), date, "_meta.json")
    try:
        return float(json.load(open(mp, encoding="utf-8"))
                     .get("brush", {}).get("threshold", default))
    except Exception:
        return float(default)


def _persist_threshold(date, thresh):
    """조절한 임계값을 그 촬영일 _meta.json 에 저장 → 다음에 열 때 그대로 (촬영일별)."""
    mp = os.path.join(date_root(date), date, "_meta.json")
    try:
        meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
        meta.setdefault("brush", {})["threshold"] = round(float(thresh), 4)
        json.dump(meta, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except Exception:
        pass


# ────────────────────────── HTTP ──────────────────────────
# ── 라우팅 — 녹조누리 서버가 부른다 ──────────────────────────────────
# `req` 는 web/api/server.py 의 Handler 다. 여기서 쓰는 것은 둘뿐이다:
#     req._send(code, bytes, ctype)     req._json(code, obj)
# 경로는 원래 모양(/api/…)으로 들어온다 — 화면 JS 가 'api/label/…' 로 부르면 서버가
# 'label/' 을 떼고 넘긴다. 그래서 아래 정규식은 독립 서버 시절과 한 글자도 다르지 않다.

def _jsonable(obj):
    return json.loads(json.dumps(obj, ensure_ascii=False, default=float))


def dispatch(req, method, p, query, body=None):
    """`/api/…` 하나를 처리한다. 처리했으면 True, 모르는 경로면 False."""
    def J(obj, code=200):
        req._json(code, _jsonable(obj))
        return True

    def raw(code, data, ctype):
        req._send(code, data, ctype)
        return True

    if method == "GET":
        if p == "/api/dates":
            return J(date_dirs())
        if p == "/api/raw":
            return J(raw_dates())
        if p == "/api/config":
            return J({"raw": RAW, "root": ROOT, "roots": ROOTS,
                      "raw_exists": os.path.isdir(RAW), "stride": PRE_STRIDE})
        if p == "/api/folders":
            return J(folders())
        if p == "/api/suspects":
            return J(suspects_list())
        if p == "/api/models":
            r = model_list()
            # 서버 콘솔(검은 창)에도 결과를 남긴다 — F12 를 안 여는 사람도 원인을 본다
            if r.get("error"):
                print(f"  [AI 모델] !! {r['error']}", flush=True)
            else:
                for m in r["models"]:
                    print(f"  [AI 모델] {m['name']:12s} {m['arch']:8s} "
                          + (f"IoU {m['iou']}  τ {m['tau']}" if not m.get("error")
                             else f"!! {m['error']}"), flush=True)
            return J(r)

        ma = re.fullmatch(r"/api/aijob/(\d+)", p)
        if ma:
            return J(ai_status(ma.group(1)))

        m = re.fullmatch(r"/api/aiimg/(\d+)/(\w+)", p)
        if m:
            path = os.path.join(REPORT, "full", f"{m.group(1)}_IMG_{m.group(2)}.jpg")
            if not os.path.isfile(path):
                return raw(404, b"no ai result", "text/plain")
            with open(path, "rb") as f:
                return raw(200, f.read(), "image/jpeg")

        mj = re.fullmatch(r"/api/job/(\d+)", p)
        if mj:
            return J(job_status(mj.group(1)))

        m = re.fullmatch(r"/api/captures/(\d+)", p)
        if m:
            return J(capture_list(m.group(1)))

        m = re.fullmatch(r"/api/cap/(\d+)/(\w+)/(info|bands|valid|edit)", p)
        if m:
            date, cid, what = m.groups()
            rec = load_capture(date, cid)
            if what == "info":
                return J(rec["info"])
            return raw(200, rec[{"bands": "x"}.get(what, what)].tobytes(),
                       "application/octet-stream")
        return False

    if method != "POST":
        return False

    def obj():
        try:
            return json.loads(body or b"{}")
        except Exception:
            return {}

    mp = re.fullmatch(r"/api/preprocess/(\d+)", p)
    if mp:
        o = obj()
        try:
            st = max(1, min(12, int(o.get("stride", PRE_STRIDE))))
        except (TypeError, ValueError):
            st = PRE_STRIDE
        return J(start_job(mp.group(1), st))

    ma = re.fullmatch(r"/api/ai/(\d+)", p)     # AI 사전 라벨 시작
    if ma:
        return J(start_ai(ma.group(1), obj()))

    mx = re.fullmatch(r"/api/ai/(\d+)/clear", p)   # AI 사전 라벨 제거
    if mx:
        return J(clear_ai(mx.group(1)))

    mc = re.fullmatch(r"/api/aijob/(\d+)/cancel", p)
    if mc:
        return J(ai_cancel(mc.group(1)))

    if p == "/api/reveal":                     # 탐색기로 폴더 열기
        return J(reveal(obj().get("path")))
    if p == "/api/browse":                     # OS 폴더 선택 창
        return J(browse_folder())
    if p == "/api/raw":                        # 원본 폴더 바꾸기 (앱에서 고름)
        return J(set_raw(obj().get("path", "")))

    m = re.fullmatch(r"/api/cap/(\d+)/(\w+)/save", p)
    if not m:
        return False
    date, cid = m.groups()
    thresh = 0.10
    tq = (query or {}).get("thresh")
    if tq:
        try:
            thresh = float(tq[0])
        except ValueError:
            pass
    buf = body or b""
    try:
        info = load_capture(date, cid)["info"]
        H_, W_ = info["h"], info["w"]
        edit = np.frombuffer(buf[:H_ * W_], np.uint8).reshape(H_, W_)
        return J(save_capture(date, cid, edit.copy(), thresh, user=req._user()))
    except Exception as ex:
        import traceback
        traceback.print_exc()
        return raw(500, str(ex).encode(), "text/plain")


# ── 작업 목록 — 녹조누리 「진행 중」 표시가 읽는다 (web/api/registry.py) ─────
def jobs_all():
    """전처리·AI 사전 라벨 작업을 한 모양으로. 끝난 것도 남긴다 (화면이 「끝남」을 보여야 한다)."""
    out = []
    with _job_lock:
        for d, j in _jobs.items():
            pos = next((i for i, x in enumerate(_job_queue, 1) if x[0] == d), 0)
            state = "busy" if j.get("state") == "queued" else j.get("state")
            out.append({"id": "pre:" + d, "kind": "pre", "label": "전처리", "target": d,
                        "state": state, "done": j.get("done", 0),
                        "total": j.get("total", 0),
                        "msg": ("대기 %d번째" % pos) if pos else
                               (j.get("error") or j.get("msg") or j.get("stage") or ""),
                        "page": "label", "cancel": j.get("state") == "queued"})
    with _ai_lock:
        for d, j in _aijobs.items():
            pos = next((i for i, x in enumerate(_ai_queue, 1) if x[0] == d), 0)
            state = "busy" if j.get("state") == "queued" else j.get("state")
            out.append({"id": "ai:" + d, "kind": "ai", "label": "AI 사전 라벨", "target": d,
                        "state": state, "done": j.get("done", 0),
                        "total": j.get("total", 0),
                        "msg": ("대기 %d번째" % pos) if pos else
                               (j.get("error") or j.get("msg") or ""),
                        "page": "label", "cancel": j.get("state") in ("running", "queued")})
    return out


def cancel(job_id):
    if job_id.startswith("ai:"):
        return ai_cancel(job_id[3:])
    if job_id.startswith("pre:"):
        date = job_id[4:]
        with _job_lock:
            j = _jobs.get(date)
            if j and j.get("state") == "queued":
                _job_queue[:] = [x for x in _job_queue if x[0] != date]
                j.update(state="idle", msg="대기 취소", error=None)
                return {"ok": True, "removed": date}
            if j and j.get("state") == "running":
                return {"error": "진행 중인 전처리는 중단할 수 없습니다 — 대기 중인 작업만 뺄 수 있습니다"}
    return {"error": "중단 불가 · 전처리는 끝날 때까지 대기"}


# ── 설정 — 녹조누리 serve.py 가 한 번 부른다 ───────────────────────────
def init(roots=None, raw=None, suspects=None, report=None, models=None, log=print):
    """독립 서버 시절 main() 이 하던 일. 읽을 폴더·원본 폴더·모델 폴더를 정한다."""
    global ROOT, ROOTS, RAW, SUSPECTS, REPORT, MODELS
    # 폴더를 안 주면 있는 폴더를 알아서 다 읽는다. 데이터가 셋으로 갈려 있는데
    # 기본값이 dataset/ 하나뿐이면, 나머지 촬영일이 목록에서 통째로 사라진다.
    rs = roots or [d for d in ("./dataset", "./dataset_pending", "./dataset_archive")
                   if os.path.isdir(d)] or ["./dataset"]
    ROOTS = [os.path.normpath(r) for r in rs]
    ROOT = ROOTS[0]                       # 새 전처리 결과를 쓸 곳
    if suspects:
        SUSPECTS = suspects
    if report:
        REPORT = report
    if models:
        MODELS = models
    os.makedirs(ROOT, exist_ok=True)

    # 원본 폴더: 명시하면 그게 우선, 아니면 앱에서 고른 걸 기억(_labeler.json).
    cfg = _load_config()
    if raw:
        RAW = raw
    elif cfg.get("raw") and os.path.isdir(cfg["raw"]):
        RAW = cfg["raw"]

    ds, rw = date_dirs(), raw_dates()
    sus = suspects_list()
    if sus["available"]:
        left = sum(1 for s in sus["items"] if not s["fixed"])
        log(f"  [라벨 의심] {len(sus['items'])}개  (미수정 {left})")
    log("  [라벨링] 촬영일 %d일 · 전처리 필요 %d일 · 읽는 폴더 %s"
        % (len(ds), sum(1 for r in rw if not r["preprocessed"]), ", ".join(ROOTS)))
    import glob as _glob
    cks = sorted(n for n in (os.path.basename(os.path.dirname(f))
                             for f in _glob.glob(os.path.join(MODELS, "*", "best.pt")))
                 if not n.startswith("_"))
    if cks:
        log(f"  [AI 사전 라벨] 모델 {len(cks)}개  ({', '.join(cks)})")
    else:
        log(f"  [AI 사전 라벨] 모델 없음 — {os.path.abspath(MODELS)} 아래 <이름>/best.pt 를 둘 것")
