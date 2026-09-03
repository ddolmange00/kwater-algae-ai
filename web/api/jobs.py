# -*- coding: utf-8 -*-
"""오래 걸리는 작업 — 산출 · AI 판정 · 색인 · 스컴 후처리.

화면이 눌러서 시작하고, 진행을 물어보고, 끝나면 색인이 새로 구워져 있게 한다.

## 왜 화면에 붙였나

예전에는 스컴 후처리만 화면에서 돌릴 수 있었고, 산출(`greenalgae/build.py`)·AI 판정
(`greenalgae/detect/infer.py`)·색인(`greenalgae/index.py`)은 명령창이었다. 현장 PC 에서는 촬영일
폴더를 넣은 사람이 그 자리에서 산출까지 돌려야 한다 — 명령창을 따로 열게 하면
그 순간에 안 돌린다. 그래서 넷을 같은 자리(사이드바 「산출 › 촬영일」)에서 돌린다.

## 무엇을 하는가 — 스크립트를 **하위 프로세스로 그대로** 부른다

    sfm       greenalgae/pose/sfm.py <날짜> --raw <원본> --out <sfm> --dataset <학습셋>
                                    ⓪ 자세 (poses.npz · 약 1분 · torch GPU/CPU)
                                    --dataset 은 render 단계가 읽는 전처리 캡처 폴더 (dataset_caps)
    build     greenalgae/build.py <날짜>            ① 산출 (정사영상 · 지수 · 보기용 RGB)
    rgbview   greenalgae/compose/rgbview.py <날짜>   ①' 보기용 RGB 만 다시 (기존 산출물에 없을 때 · 3~5분)
    infer     greenalgae/detect/infer.py <날짜>     ② AI 판정
    index     greenalgae/index.py <날짜>            ③ 색인 · 경보
    scum      greenalgae/scum/apply.py <날짜>       ④ 스컴 후처리 (색인 재빌드 포함)
    restore   greenalgae/scum/apply.py <날짜> --restore

로직을 여기로 옮기지 않는다 — 명령창으로 돌린 결과와 화면으로 돌린 결과가 갈리면
안 되기 때문이다 (학습앱이 `train.py` 를 하위 프로세스로 부르는 것과 같은 태도).
주 판정(`ALGAE_PRIMARY`)은 환경변수로 하위 프로세스에 그대로 내려간다.

## 원클릭 (`auto`) — 없는 단계만 골라 순서대로 (2026-08-27)

    plan(date)   →  ["sfm", "build", "infer", "index", "scum"] 중 필요한 것
                    sfm 이 없으면 sfm 부터 · 앞 단계를 새로 하면 뒤 단계도 다시
                    AI 판정은 **모델이 있을 때만** · 스컴 후처리는 **물 마스크가 있을 때만** 끼운다
    start(kind, date)  같은 러너에서 하위 프로세스를 차례로 — 하나가 실패하면 그 날짜는 거기서 멈춘다

## 한 번에 하나 · 나머지는 대기열 (2026-08-31)

산출·색인이 같은 파일을 만지므로 **동시에 두 개가 돌면 산출이 섞인다.** 그래서 도는
것은 늘 하나다. 예전에는 도는 동안 누른 것을 「진행 중 · 끝난 뒤 실행」 오류로 돌려
보냈고, 사람이 끝나기를 지켜보다 다시 눌러야 했다 — 촬영일 24개를 처리하는 일이 24번의
기다림이 됐다.

지금은 뒤에 **대기열**을 둔다:

    _JOB       지금 도는 것 (또는 마지막으로 끝난 것)
    _QUEUE     차례를 기다리는 것들 — 앞이 끝나면 같은 러너 스레드가 이어서 꺼낸다
    _HIST      먼저 끝난 것들 (최근 %d개) — 배치 도중 3번째가 실패한 것을 잃지 않게

대기열은 화면(`/api/pipeline` · `/api/jobs`)에 그대로 나가고, **대기 중인 것은 뺄 수
있다.** 도는 것은 못 뺀다 — 산출 도중 중단하면 반쯤 쓰인 `score.tif` 가 남아 다음 표에
「합성 ✓」로 보인다.

## 못 돌릴 것은 **누르기 전에** 막는다 (`why_not`)

AI 모델이 없는 PC 에서 「AI 판정」을 누르면 예전에는 `torch.load` 가 파일 없음으로
죽어 로그 맨 아래에 파이썬 역추적이 남았다. 무엇을 해야 하는지는 거기 없다. 지금은
전제(원본 폴더 · SfM · 합성 · 모델 · 물 마스크)를 먼저 보고, 없으면 **무엇이 없고
어디로 가야 하는지**를 한 줄로 돌려준다.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading

from greenalgae import paths
from greenalgae.paths import RAW_ROOT, SFM_DIR
from web.paths import ROOT

KINDS = {
    "sfm":     ("SfM 자세",      ("greenalgae", "pose", "sfm.py")),
    "build":   ("합성",          ("greenalgae", "build.py")),
    "rgbview": ("보기용 RGB",     ("greenalgae", "compose", "rgbview.py")),
    "infer":   ("AI 판정",       ("greenalgae", "detect", "infer.py")),
    "index":   ("색인",          ("greenalgae", "index.py")),
    "scum":    ("스컴 보정",     ("greenalgae", "scum", "apply.py")),
    "restore": ("스컴 되돌리기", ("greenalgae", "scum", "apply.py")),
}

AUTO_ORDER = ("sfm", "build", "infer", "index", "scum")
STEP_NOTE = {                                    # 화면 확인 창에 쓰는 소요 시간
    "sfm":   "SfM 자세 — 특징점 매칭 · 번들조정 · 확인용 지도 (약 1분 · GPU 있으면 GPU, 없어도 비슷)",
    "build": "합성 — 정사영상 · 지수 · 보기용 RGB (수십 분)",
    "infer": "AI 판정 (1.5~3분 · GPU)",
    "index": "색인 · 경보 (수 초)",
    "scum":  "스컴 후처리 — 물 마스크로 흰 스컴 되찾기 (수 초 ~ 1분)",
}

_MAX_LOG = 400
_MAX_HIST = 12

_LOCK = threading.Lock()
_JOB = {"state": "idle", "kind": None, "label": None, "date": None, "id": None,
        "log": [], "rc": None, "steps": [], "step": 0}
_QUEUE = []          # 차례를 기다리는 작업 명세
_HIST = []           # 먼저 끝난 작업 (요약만)
_CUR = [None]        # 러너 스레드가 지금 붙들고 있는 명세
_SEQ = [0]


def python():
    """설치.bat 이 만든 .venv 가 있으면 그것 — torch·rasterio 가 거기 들어 있다."""
    v = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
    return v if os.path.exists(v) else sys.executable


def active_ckpt():
    """지금 판정에 쓰는 체크포인트. **매번** 읽는다 — 학습 화면이 「판정에 적용」을
    누르면 서버가 살아 있는 채로 바뀌기 때문이다 (greenalgae/paths.CKPT 는 임포트 때 한 번).
    순서는 환경변수 > runs/active.txt > runs/unet2/best.pt."""
    p = os.environ.get("ALGAE_CKPT")
    if p:
        return p
    mark = os.path.join(ROOT, "runs", "active.txt")
    try:
        with open(mark, encoding="utf-8") as f:
            q = f.read().strip()
        if q and os.path.exists(q):
            return q
    except OSError:
        pass
    return os.path.join(ROOT, "runs", "unet2", "best.pt")


def has_model():
    """AI 판정을 돌릴 체크포인트가 실제로 있나 — 없으면 판정 단계를 아예 안 끼운다."""
    return os.path.exists(active_ckpt())


def has_mask():
    """활성 지역의 물 마스크가 있나 — 스컴 후처리의 전제."""
    return os.path.exists(paths.mask_tif("lake"))


_CAPS = {}          # (폴더, 날짜) → (폴더 mtime, 캡처 수) — /api/pipeline 이 1.5초마다 물어본다


def dataset_caps(date):
    """이 촬영일의 **전처리 캡처**가 실제로 있는 학습셋 폴더와 장수 (없으면 (None, 0)).

    라벨링 전처리(`greenalgae/learn/preprocess.py`)가 생성하는 `IMG_*_x.npy` 다. 라벨링 재료인데
    **SfM 도 이것을 읽는다** — `pose/sfm.py:render_plane` 의 확인용 NDCI 지도가 값 맵을
    여기서 가져오고, 하나도 없으면 `SystemExit` 로 죽는다.

    그런데 `poses.npz` 는 render **이전**(solve)에 저장된다. 그래서 캡처가 없으면
    「SfM 자세 실패」로 남는데 촬영일 표에는 「SfM ✓」가 찍히는, 앞뒤 안 맞는 상태가 된다.
    그래서 실행 전에 여기서 보고 막는다 (`why_not`), 있으면 그 폴더를 `--dataset` 으로 준다.

    폴더는 여럿이다 (dataset_all · dataset · dataset_pending · dataset_archive). 앞에서부터
    **실제로 캡처가 있는** 첫 폴더를 쓴다 — 라벨링(`webapp.date_root`)과 같은 규칙이다.
    sfm.py 의 `--dataset` 기본값은 `./dataset` 하나뿐이라, 안 주면 dataset_all 에만 있는
    촬영일(2026-08-31 실측: 20231012 · 20231009 · 20231006)에서 죽는다.
    """
    for r in paths.REGION_DATASET:
        d = os.path.join(r, date)
        try:
            mt = os.stat(d).st_mtime
        except OSError:
            continue
        key = (r, date)
        hit = _CAPS.get(key)
        if not hit or hit[0] != mt:
            try:
                n = sum(1 for f in os.listdir(d) if f.endswith("_x.npy"))
            except OSError:
                n = 0
            hit = _CAPS[key] = (mt, n)
        if hit[1]:
            return r, hit[1]
    return None, 0


# ── 상태 읽기 ────────────────────────────────────────────────────────

def _pub(q):
    """대기 줄 하나 — 명령줄(`seq`)은 빼고 화면이 쓸 것만."""
    return {"id": q["id"], "kind": q["kind"], "label": q["label"],
            "target": q["target"], "steps": list(q["steps"])}


def _status_locked():
    j = dict(_JOB)
    j["log"] = list(_JOB["log"])
    j["queue"] = [_pub(q) for q in _QUEUE]
    j["history"] = [dict(h) for h in _HIST]
    return j


def status():
    with _LOCK:
        return _status_locked()


def queued():
    with _LOCK:
        return [_pub(q) for q in _QUEUE]


def history():
    with _LOCK:
        return [dict(h) for h in _HIST]


def _push(line):
    with _LOCK:
        _JOB["log"].append(line)
        if len(_JOB["log"]) > _MAX_LOG:
            del _JOB["log"][:len(_JOB["log"]) - _MAX_LOG]


# ── 무엇을 돌릴까 ────────────────────────────────────────────────────

def command(kind, date):
    label, rel = KINDS[kind]
    cmd = [python(), os.path.join(ROOT, *rel), date]
    if kind == "restore":
        cmd.append("--restore")
    if kind == "sfm":
        # sfm.py 의 기본 경로(./sfm · ./dataset · mosaic.DEFAULT_RAW)는 지역 프로필을 모른다 —
        # 활성 지역 것을 준다. --dataset 은 render 단계의 값 맵(전처리 캡처)이 있는 폴더다.
        cmd += ["--raw", RAW_ROOT, "--out", SFM_DIR]
        root, _ = dataset_caps(date)
        if root:
            cmd += ["--dataset", root]
    return label, cmd


def _have(date):
    o = os.path.join(paths.OUT_DIR, date)
    return {
        "raw":   os.path.isdir(os.path.join(RAW_ROOT, date)),
        "sfm":   os.path.exists(os.path.join(SFM_DIR, date, "poses.npz")),
        "build": os.path.exists(os.path.join(o, "score.tif")),
        "infer": os.path.exists(os.path.join(o, "ai.tif")),
        "index": os.path.exists(paths.index_json(date)),
        "scum":  os.path.exists(os.path.join(o, "ai_orig.tif")),
    }


def why_not(kind, date):
    """이 단계를 지금 돌릴 수 없는 이유 — 없으면 None.

    한 줄에 **무엇이 없고 어디로 가야 하는지**를 같이 적는다. 화면은 이 문장을 그대로
    띄우고, 표는 같은 문장을 단추의 `title` 로 쓴다.
    """
    if not date:
        return "촬영일이 필요합니다"
    h = _have(date)
    if kind in ("sfm", "build") and not h["raw"]:
        return "%s — 원본 폴더가 없습니다 (설정 › 폴더·포트에서 원본 경로 확인)" % date
    if kind == "sfm" and not dataset_caps(date)[1]:
        # render 단계가 값 맵을 못 찾아 죽는다 — poses.npz 만 남고 표엔 「SfM ✓」가 찍힌다
        return "%s — 전처리 캡처가 없습니다 (모델 › 라벨링에서 전처리 먼저)" % date
    if kind == "build" and not h["sfm"]:
        return "%s — SfM 자세가 없습니다 (먼저 「SfM 자세」)" % date
    if kind in ("infer", "index", "rgbview") and not h["build"]:
        return "%s — 합성이 없습니다 (먼저 「합성」)" % date
    if kind == "infer" and not has_model():
        return "AI 모델이 없습니다 — 모델 › 학습에서 만든 뒤 실행 (또는 모델 › 모델 목록에서 「판정에 적용」)"
    if kind == "scum":
        if not h["infer"]:
            return "%s — AI 판정이 없습니다 (먼저 「AI 판정」)" % date
        if not has_mask():
            return "물 마스크가 없습니다 — 모델 › 물 마스킹에서 만든 뒤 「보정」"
    if kind == "restore" and not h["scum"]:
        return "%s — 되돌릴 후처리 흔적(ai_orig.tif)이 없습니다" % date
    return None


def plan(date):
    """원클릭이 돌릴 단계 — 없는 것만, 순서대로. 앞 단계를 새로 하면 그 뒤도 다시 한다.

    돌릴 수 없는 단계(모델 없음 · 물 마스크 없음)는 **빼고** 짠다 — 화면이 그 사유를
    표 위 안내줄로 따로 알린다.
    """
    have = _have(date)
    steps, redo = [], False
    for k in ("sfm", "build", "infer"):
        if k == "infer" and (paths.PRIMARY != "ai" or not has_model()):
            continue
        if redo or not have[k]:
            steps.append(k); redo = True
    steps.append("index")                              # 색인은 늘 다시 — 수 초다
    if paths.PRIMARY == "ai" and has_mask() and has_model() and (redo or not have["scum"]):
        if have["infer"] or "infer" in steps:
            steps.append("scum")
    return steps


def _new_id(kind, target):
    _SEQ[0] += 1
    return "pipe:%d:%s:%s" % (_SEQ[0], kind or "", target or "")


def _spec(kind, target):
    """작업 하나 — 무엇을 어떤 순서로 돌릴지. `auto` 는 plan() 의 단계를 이어 붙인다."""
    if kind == "auto":
        steps = plan(target)
        seq = [(KINDS[k][0], command(k, target)[1]) for k in steps]
        label = "원클릭 " + " → ".join(KINDS[k][0] for k in steps)
    else:
        label, cmd = command(kind, target)
        steps, seq = [kind], [(label, cmd)]
    return {"id": _new_id(kind, target), "kind": kind, "label": label,
            "target": target, "steps": steps, "seq": seq}


# ── 시작 · 대기열 ────────────────────────────────────────────────────

def start(kind, date, queue=False):
    """산출 작업 시작. `queue=True` 면 돌고 있을 때 오류 대신 대기열에 넣는다."""
    if kind == "auto":
        return start_auto(date, queue=queue)
    if kind not in KINDS:
        return dict(status(), error="모르는 작업 — %s" % kind)
    why = why_not(kind, date)
    if why:
        return dict(status(), error=why)
    return _submit(_spec(kind, date), queue=queue)


def start_auto(date, queue=False):
    """원클릭 — plan(date) 의 단계를 한 러너에서 차례로."""
    if not os.path.isdir(os.path.join(RAW_ROOT, date)):
        return dict(status(), error="%s — 원본 폴더가 없습니다 (설정 › 폴더·포트)" % date)
    spec = _spec("auto", date)
    if not spec["steps"]:
        return dict(status(), error="%s — 할 일이 없습니다 (모든 단계가 이미 있습니다)" % date)
    why = why_not(spec["steps"][0], date)        # 첫 단계가 막혀 있으면 시작도 안 한다
    if why:
        return dict(status(), error=why)
    return _submit(spec, queue=queue)


def start_many(kind, dates):
    """여러 촬영일을 한꺼번에 — 첫 번째는 바로 돌고 나머지는 대기열로.

    하나가 전제를 못 갖췄어도(원본 없음 등) 나머지는 넣는다. 못 넣은 것은 `errors` 로
    돌려주고 화면이 한꺼번에 알린다.
    """
    ok, errs = [], []
    for d in dates:
        r = start(kind, d, queue=True)
        if r.get("error"):
            errs.append(r["error"])
        else:
            ok.append(d)
    return dict(status(), queued=ok, errors=errs)


def start_cmd(kind, label, target, cmd, steps=None):
    """임의 명령을 같은 러너로 — 설치 마법사의 pip · 마스크 배경 생성이 쓴다.

    `cmd` 가 [(라벨, 명령), …] 이면 차례로 돌린다. 하나가 실패하면 거기서 멈춘다.
    이 길은 대기열을 쓰지 않는다 — 부르는 쪽이 「진행 중이면 안 함」을 먼저 본다.
    """
    seq = cmd if (cmd and isinstance(cmd[0], (tuple, list))) else [(label, cmd)]
    return _submit({"id": _new_id(kind, target), "kind": kind, "label": label,
                    "target": target, "steps": list(steps or []), "seq": seq})


def _same(spec, kind, target):
    return spec and spec.get("kind") == kind and spec.get("target") == target


def _install_locked(spec):
    """_JOB 을 이 명세로 갈아 끼운다. 나가는 작업은 이력으로 민다."""
    if _JOB["state"] not in ("idle", None):
        _HIST.append({"id": _JOB["id"], "kind": _JOB["kind"], "label": _JOB["label"],
                      "target": _JOB["date"], "state": _JOB["state"], "rc": _JOB["rc"],
                      "msg": next((l for l in reversed(_JOB["log"]) if l.strip()), "")})
        if len(_HIST) > _MAX_HIST:
            del _HIST[:len(_HIST) - _MAX_HIST]
    _CUR[0] = spec
    _JOB.update(state="running", kind=spec["kind"], label=spec["label"], date=spec["target"],
                id=spec["id"], log=[], rc=None, steps=list(spec["steps"]), step=0)


def _submit(spec, queue=False):
    with _LOCK:
        if _JOB["state"] == "running":
            if not queue:
                return dict(_status_locked(),
                            error="%s %s 진행 중 · 끝난 뒤 실행" % (_JOB["date"], _JOB["label"]))
            if _same(_CUR[0], spec["kind"], spec["target"]) \
               or any(_same(q, spec["kind"], spec["target"]) for q in _QUEUE):
                return dict(_status_locked(), error="%s — 이미 진행 중이거나 대기 중" % spec["target"])
            _QUEUE.append(spec)
            return _status_locked()
        _install_locked(spec)
    threading.Thread(target=_run, daemon=True).start()
    return status()


def cancel(job_id):
    """대기 중인 것만 뺀다. 실행 중인 것은 못 뺀다 — 산출 도중 중단하면 불완전한 산출물이 남는다."""
    with _LOCK:
        for i, q in enumerate(_QUEUE):
            if q["id"] == job_id:
                del _QUEUE[i]
                return {"ok": True, "removed": q["target"], "queue": [_pub(x) for x in _QUEUE]}
        if _JOB["id"] == job_id and _JOB["state"] == "running":
            return {"error": "도는 중에는 못 멈춥니다 — 반쯤 쓰인 산출이 남습니다 (대기 중인 것은 뺄 수 있습니다)"}
    return {"error": "그런 대기 작업이 없습니다"}


def clear_queue():
    with _LOCK:
        n = len(_QUEUE)
        del _QUEUE[:]
    return {"ok": True, "cleared": n}


# ── 러너 ─────────────────────────────────────────────────────────────

def _run_spec(spec):
    """명세 하나를 하위 프로세스로 차례차례. 종료 코드를 돌려준다."""
    seq = spec["seq"]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    rc = 0
    for si, (lb, c) in enumerate(seq, 1):
        if len(seq) > 1:
            _push("")
            _push("━━ %d/%d %s ━━" % (si, len(seq), lb))
            with _LOCK:
                _JOB.update(step=si, label="%d/%d %s" % (si, len(seq), lb))
        _push("$ " + " ".join(os.path.relpath(x, ROOT) if os.path.isabs(x) and x.startswith(ROOT) else x
                              for x in c))
        p = subprocess.Popen(c, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", bufsize=1)
        for line in p.stdout:
            _push(line.rstrip())
        rc = p.wait()
        _push("끝 · 종료 코드 %d" % rc if rc else "끝")
        if rc:
            if len(seq) > 1:
                _push("⚠ %s 실패 — 뒤 단계(%s)는 돌리지 않는다"
                      % (lb, " → ".join(x[0] for x in seq[si:]) or "없음"))
            break
    return rc


def _run():
    """러너 스레드 하나가 대기열이 빌 때까지 이어서 돈다.

    한 촬영일이 실패해도 **다음 촬영일은 돈다** — 날짜끼리는 서로 상관이 없다. 한
    촬영일 안의 단계는 실패하면 거기서 멈춘다(`_run_spec`).
    """
    while True:
        spec = _CUR[0]
        try:
            rc = _run_spec(spec)
        except Exception as e:                      # 화면이 영영 「진행 중」에 머물지 않게
            _push("실행 실패 — %s" % e)
            rc = -1
        with _LOCK:
            _JOB.update(state="done" if rc == 0 else "error", rc=rc)
            if not _QUEUE:
                _CUR[0] = None
                return
            _install_locked(_QUEUE.pop(0))


def scummable(dates, index_of):
    """스컴을 돌릴 수 있는 촬영일 — **AI 판정이 있어야 한다.**

    후처리는 `ai.tif` 의 흰 구멍을 채우는 일이라, AI 판정 산출물이 아직 없는 날에는
    채울 대상이 없다. 화면이 그 사유를 그대로 보여 준다.
    """
    from web.paths import OUT_DIR
    out = []
    for d in dates:
        idx = index_of(d) or {}
        has_ai = os.path.exists(os.path.join(OUT_DIR, d, "ai.tif"))
        done = os.path.exists(os.path.join(OUT_DIR, d, "ai_orig.tif"))
        out.append({
            "date": d,
            "can": has_ai,
            "done": done,
            "why": None if has_ai else "AI 판정 미산출 (산출 › 촬영일 에서 실행)",
        })
    return out
