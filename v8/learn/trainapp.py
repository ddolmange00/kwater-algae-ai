# -*- coding: utf-8 -*-
r"""학습 웹앱 — 서버 (docs/DESIGN.md §5·§8).

    녹조누리 서버가 /api/train/<…> 를 이 모듈의 dispatch() 에 넘긴다 (v9/api/server.py).
    2026-08-26 까지는 독립 서버(:8770 · 학습.bat)였다 — 앱 넷을 한 서버·한 화면으로
    합치면서 HTTP 껍데기(Handler·main)를 걷고 라우팅 함수만 남겼다.

## 왜 앱인가 — 학습이 서버에 묶여 있었다

라벨링은 앱이었고(`webapp.py`), 굽기·판정·서비스는 실행기(`.bat`)였는데 **학습만
사람이 터미널에서 인자 열두 개를 쳐서** 돌렸다. 그 자리가 연구실 서버였다.

    python v8/learn/train.py --data ./dataset --arch unet \
        --val-dates 20220920 --test-dates 20220831 --out runs/v1 ...

수자원공사에서는 그 서버가 없다 — 사무실 PC 의 GPU 한 장이 전부다. 그러면 학습은
`nvidia-smi` 를 아는 사람만 돌릴 수 있는 작업이 되고, 라벨을 더 칠해도 모델은 그대로다.
이 앱은 그 한 칸을 메운다. **칠하고 → 누르고 → 갈아끼운다** 가 한 화면에서 끝난다.

## 화면 셋

    ① 준비   이 PC 의 GPU · 촬영일별 라벨 현황 · 검증/시험 날짜 고르기 · 프리셋
    ② 진행   에폭 진행바 · val IoU 곡선 · 실시간 로그 · 중지
    ③ 완료   지금 쓰는 모델과 나란히 비교 → [판정에 적용]

학습 자체는 `train.py` 를 **그대로 하위 프로세스로** 부른다. 학습 코드를 앱 안으로
가져오면 터미널로 돌린 결과와 앱으로 돌린 결과가 갈릴 수 있다 — 같은 파일이어야 한다.

## 날짜 단위 분리는 앱이 강제한다

검증·시험 날짜를 화소가 아니라 **촬영일 통째로** 뺀다(`dataset.split_by_date`). 같은 날의
옆 화소가 학습과 검증에 같이 들어가면 성능이 부풀기 때문인데, 터미널에서는 인자를 잘못
주면 그냥 돌아가 버린다. 앱은 겹치면 시작 버튼을 잠근다.

torch 는 GPU 를 물어볼 때만 지연 임포트한다 — 라벨링만 하는 PC 에서도 화면은 뜬다.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

TRAIN_PY = os.path.join(HERE, "train.py")
RUNS = os.path.join(ROOT, "runs")
ACTIVE = os.path.join(RUNS, "active.txt")     # 판정이 읽는 체크포인트 (v8/paths.py:CKPT)

# 촬영일별 녹조 강도 — webapp.py 와 같은 표(K-water greenalgae.tif 로 잰 값).
# 검증 날짜를 고를 때 "녹조가 아예 없는 날만 검증셋"이 되는 사고를 막으려고 같이 보여준다.
ALGAE = {
    "20220920": (37.8, "심함"), "20220916": (36.3, "심함"), "20220831": (26.3, "보통"),
    "20221013": (12.0, "보통"), "20221011": (11.3, "보통"), "20221015": (10.1, "보통"),
    "20221019": (8.9, "약함"), "20221005": (5.7, "약함"), "20220819": (2.0, "약함"),
    "20221021": (0.7, "없음"), "20220812": (0.3, "없음"), "20221017": (0.1, "없음"),
}

# 프리셋 — 인자 열두 개를 셋으로 줄인다. 값은 runs/unet2 (지금 쓰는 모델) 설정 기준이다.
PRESETS = {
    "quick": {"label": "빠르게", "epochs": 12, "patience": 6, "ppi": 4, "bs": 8,
              "note": "라벨 소폭 수정 후 · 경향 확인용"},
    "normal": {"label": "기본", "epochs": 40, "patience": 10, "ppi": 8, "bs": 8,
               "note": "촬영일 한 날을 새로 칠했을 때"},
    "full": {"label": "정밀", "epochs": 80, "patience": 14, "ppi": 8, "bs": 8,
             "note": "라벨 기준 변경 시 · 처음부터 재학습"},
}

DATA_ROOTS = ["./data/dataset_v3", "./dataset", "./dataset_pending", "./dataset_archive"]


# ── 데이터셋 훑기 ────────────────────────────────────────────────────
def _roots():
    return [r for r in DATA_ROOTS if os.path.isdir(r)]


def dates_in(root):
    """`<root>/YYYYMMDD/` 안의 촬영일 — 캡처 수와 **라벨 유무**를 같이 센다.

    학습에 쓸 수 있는 날은 `IMG_*_x.npy` 와 `IMG_*_label.npy` 가 **짝으로** 있는 날뿐이다.
    라벨링 앱이 저장하기 전의 날(`draft.npy` 만 있는 날)을 목록에 섞으면, 고른 뒤에야
    train.py 가 죽는다.
    """
    out = []
    if not os.path.isdir(root):
        return out
    for d in sorted(os.listdir(root), reverse=True):
        p = os.path.join(root, d)
        if not (len(d) == 8 and d.isdigit() and os.path.isdir(p)):
            continue
        xs = glob.glob(os.path.join(p, "IMG_*_x.npy"))
        ls = glob.glob(os.path.join(p, "IMG_*_label.npy"))
        if not xs:
            continue
        mt = max((os.path.getmtime(f) for f in (ls or xs)), default=0)
        algae, tag = ALGAE.get(d, (None, ""))
        out.append({"date": d, "root": root, "captures": len(xs), "labeled": len(ls),
                    "ready": len(ls) > 0, "mtime": mt,
                    "algae": algae, "algae_tag": tag})
    return out


def runs_list():
    """`runs/<이름>/best.json` — 지금까지 학습한 모델들 (최신 먼저)."""
    out = []
    for f in sorted(glob.glob(os.path.join(RUNS, "*", "best.json"))):
        name = os.path.basename(os.path.dirname(f))
        if name.startswith("_"):
            continue
        try:
            with open(f, encoding="utf-8") as fp:
                b = json.load(fp)
        except Exception:
            continue
        ck = os.path.join(os.path.dirname(f), "best.pt")
        out.append({"name": name, "epoch": b.get("epoch"),
                    "iou": b.get("iou"), "dice": b.get("dice"),
                    "precision": b.get("precision"), "recall": b.get("recall"),
                    "ckpt": ck, "exists": os.path.exists(ck),
                    "mtime": os.path.getmtime(f),
                    "active": os.path.normpath(ck) == os.path.normpath(active_ckpt())})
    out.sort(key=lambda x: -x["mtime"])
    return out


def active_ckpt():
    """판정이 지금 쓰는 체크포인트 — `runs/active.txt` 없으면 기본값(v8/paths.py)."""
    if os.path.exists(ACTIVE):
        try:
            with open(ACTIVE, encoding="utf-8") as f:
                p = f.read().strip()
            if p and os.path.exists(p):
                return p
        except Exception:
            pass
    return os.path.join(RUNS, "unet2", "best.pt")


# ── GPU — 지연 임포트, 한 번만 ────────────────────────────────────────
_ENV = {"state": "idle"}
_ENV_LOCK = threading.Lock()


def _probe_env():
    """torch 를 여기서만 임포트한다 (몇 초 걸린다). 앱은 그 전에 이미 떠 있다."""
    info = {"state": "done", "torch": None, "cuda": False, "device": "cpu",
            "name": "CPU", "vram_gb": None, "note": ""}
    try:
        import torch
        info["torch"] = torch.__version__
        info["cuda"] = bool(torch.cuda.is_available())
        if info["cuda"]:
            info["device"] = "cuda"
            info["name"] = torch.cuda.get_device_name(0)
            info["vram_gb"] = round(
                torch.cuda.get_device_properties(0).total_memory / 1024 ** 3, 1)
            info["bf16"] = bool(torch.cuda.is_bf16_supported())
        else:
            info["note"] = "GPU 를 못 찾았습니다 — CPU 로도 돌지만 촬영일 하나에 몇 시간 걸립니다."
    except Exception as ex:
        info["state"] = "error"
        info["note"] = "torch 가 없습니다 — 설치.bat 을 먼저 실행하십시오. (%s)" % ex
    with _ENV_LOCK:
        _ENV.clear()
        _ENV.update(info)


def env_info():
    with _ENV_LOCK:
        if _ENV.get("state") == "idle":
            _ENV["state"] = "probing"
            threading.Thread(target=_probe_env, daemon=True).start()
        return dict(_ENV)


# ── 학습 — train.py 를 하위 프로세스로 ────────────────────────────────
class Job:
    """돌고 있는 학습 하나. 로그는 메모리에 쌓고 파일에도 같이 쓴다.

    앱을 닫아도 학습은 계속 돈다(프로세스가 따로다). 다시 열면 `runs/<이름>/metrics.csv`
    를 읽어 진행을 그대로 잇는다 — 몇 시간짜리 작업이라 창을 띄워 두게 만들면 안 된다.
    """

    def __init__(self, cmd, out_dir, total_epochs, name):
        self.cmd, self.out_dir, self.total, self.name = cmd, out_dir, total_epochs, name
        self.lines, self.lock = [], threading.Lock()
        self.t0 = time.time()
        self.rc = None
        self.stopping = False
        os.makedirs(out_dir, exist_ok=True)
        self.logf = open(os.path.join(out_dir, "train.log"), "a", encoding="utf-8")
        self._say("$ " + " ".join(shlex.quote(c) for c in cmd))
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        self.p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, bufsize=1,
                                  universal_newlines=True, encoding="utf-8",
                                  errors="replace")
        threading.Thread(target=self._pump, daemon=True).start()

    def _say(self, s):
        with self.lock:
            self.lines.append(s)
            if len(self.lines) > 4000:
                del self.lines[:1000]
        try:
            self.logf.write(s + "\n")
            self.logf.flush()
        except Exception:
            pass

    def _pump(self):
        for line in self.p.stdout:
            self._say(line.rstrip("\n"))
        self.rc = self.p.wait()
        self._say("[종료 코드 %s]" % self.rc)
        try:
            self.logf.close()
        except Exception:
            pass

    def stop(self):
        self.stopping = True
        self._say("[중지 요청 — 지금 에폭까지만 마치고 멈춥니다]")
        try:
            self.p.terminate()
        except Exception:
            pass

    def tail(self, frm=0):
        with self.lock:
            return self.lines[frm:], len(self.lines)

    @property
    def running(self):
        return self.p.poll() is None


JOB = {"cur": None}


def metrics_rows(out_dir):
    """`metrics.csv` 를 그대로 읽는다 — 진행 그래프의 출처가 학습 기록 그 자체여야 한다."""
    path = os.path.join(out_dir, "metrics.csv")
    if not os.path.exists(path):
        return []
    rows = []
    try:
        import csv
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                def num(k):
                    try:
                        return float(r[k])
                    except Exception:
                        return None
                rows.append({"epoch": int(float(r["epoch"])), "loss": num("train_loss"),
                             "iou": num("val_iou"), "dice": num("val_dice"),
                             "precision": num("val_precision"), "recall": num("val_recall"),
                             "tau": num("tau"), "lr": num("lr"), "sec": num("sec")})
    except Exception:
        pass
    return rows


def status():
    j = JOB["cur"]
    if j is None:
        return {"running": False, "state": "idle"}
    rows = metrics_rows(j.out_dir)
    done = len(rows)
    secs = [r["sec"] for r in rows if r["sec"]]
    per = (sum(secs[-5:]) / len(secs[-5:])) if secs else None
    best = max(rows, key=lambda r: (r["iou"] or -1)) if rows else None
    st = "running" if j.running else ("stopped" if j.stopping else
                                      ("done" if j.rc == 0 else "error"))
    return {"running": j.running, "state": st, "name": j.name, "out": j.out_dir,
            "total": j.total, "done": done, "elapsed": time.time() - j.t0,
            "eta": (per * max(j.total - done, 0)) if per else None,
            "per_epoch": per, "rows": rows, "best": best, "rc": j.rc}


def start(body):
    if JOB["cur"] is not None and JOB["cur"].running:
        raise RuntimeError("이미 학습이 돌고 있습니다.")
    root = body.get("root") or (_roots() or ["./dataset"])[0]
    val = list(body.get("val_dates") or [])
    test = list(body.get("test_dates") or [])
    if not val:
        raise RuntimeError("검증 날짜를 하나 이상 고르십시오.")
    if not test:
        raise RuntimeError("시험 날짜를 하나 이상 고르십시오 — 학습 중에는 열지 않습니다.")
    if set(val) & set(test):
        raise RuntimeError("검증과 시험에 같은 날짜를 둘 수 없습니다.")
    avail = {d["date"] for d in dates_in(root) if d["ready"]}
    if not (avail - set(val) - set(test)):
        raise RuntimeError("학습에 쓸 날짜가 남지 않습니다 — 검증·시험을 줄이십시오.")

    pre = PRESETS.get(body.get("preset") or "normal", PRESETS["normal"])
    name = (body.get("name") or time.strftime("run_%m%d_%H%M")).strip()
    name = re.sub(r"[^0-9A-Za-z가-힣_.-]", "_", name) or "run"
    out_dir = os.path.join(RUNS, name)
    arch = body.get("arch") or "unet"
    epochs = int(body.get("epochs") or pre["epochs"])

    cmd = [sys.executable, "-u", TRAIN_PY, "--data", root, "--arch", arch,
           "--val-dates", *val, "--test-dates", *test,
           "--epochs", str(epochs), "--patience", str(pre["patience"]),
           "--ppi", str(pre["ppi"]), "--bs", str(pre["bs"]),
           "--out", out_dir]
    JOB["cur"] = Job(cmd, out_dir, epochs, name)
    return {"ok": True, "name": name, "out": out_dir}


def apply_model(name):
    """이 모델을 판정에 쓴다 — `runs/active.txt` 한 줄. 되돌리기도 한 줄이다."""
    ck = os.path.join(RUNS, name, "best.pt")
    if not os.path.exists(ck):
        raise RuntimeError("best.pt 가 없습니다: %s" % ck)
    os.makedirs(RUNS, exist_ok=True)
    with open(ACTIVE, "w", encoding="utf-8") as f:
        f.write(os.path.abspath(ck))
    return {"ok": True, "ckpt": os.path.abspath(ck)}


# ── 라우팅 — 녹조누리 서버가 부른다 ──────────────────────────────────
# `req` 는 v9/api/server.py 의 Handler (req._json(code, obj) 만 쓴다).
# 경로는 원래 모양(/api/…)으로 들어온다 — 화면 JS 가 'api/train/…' 로 부르면 서버가
# 'train/' 을 떼고 넘긴다.

def _jsonable(obj):
    return json.loads(json.dumps(obj, ensure_ascii=False, default=float))


def dispatch(req, method, p, query, body=None):
    """`/api/…` 하나를 처리한다. 처리했으면 True, 모르는 경로면 False."""
    def J(obj, code=200):
        req._json(code, _jsonable(obj))
        return True

    q = query or {}
    if method == "GET":
        if p == "/api/env":
            return J(env_info())
        if p == "/api/dates":
            roots = _roots()
            return J({"roots": roots, "dates": {r: dates_in(r) for r in roots}})
        if p == "/api/runs":
            return J({"runs": runs_list(), "active": active_ckpt()})
        if p == "/api/presets":
            return J({"presets": PRESETS})
        if p == "/api/status":
            st = status()
            j = JOB["cur"]
            frm = int((q.get("from") or ["0"])[0])
            if j is not None:
                lines, n = j.tail(frm)
                st["log"] = lines
                st["log_n"] = n
            return J(st)
        return False

    if method != "POST":
        return False
    try:
        b = json.loads(body or b"{}")
    except Exception:
        b = {}
    try:
        if p == "/api/start":
            return J(start(b))
        if p == "/api/stop":
            if JOB["cur"] is not None:
                JOB["cur"].stop()
            return J({"ok": True})
        if p == "/api/apply":
            return J(apply_model(b.get("name") or ""))
    except Exception as ex:
        return J({"error": str(ex)}, 400)
    return False


# ── 작업 목록 — 녹조누리 「진행 중」 표시가 읽는다 (v9/api/registry.py) ─────
def jobs_all():
    j = JOB["cur"]
    if j is None:
        return []
    st = status()
    best = st.get("best") or {}
    msg = ("%d/%d epoch" % (st["done"], st["total"])
           + (" · IoU %.3f" % best["iou"] if best.get("iou") is not None else ""))
    if st["state"] == "error":
        msg = "실패 · 종료 코드 %s" % st.get("rc")
    elif st["state"] == "stopped":
        msg = "중지됨"
    return [{"id": "train:" + j.name, "kind": "train", "label": "학습", "target": j.name,
             "state": st["state"], "done": st["done"], "total": st["total"],
             "msg": msg, "eta": st.get("eta"), "page": "train",
             "cancel": bool(st["running"])}]


def cancel(job_id):
    j = JOB["cur"]
    if j is None or not j.running:
        return {"error": "돌고 있는 학습 없음"}
    j.stop()
    return {"ok": True}


# ── 설정 — 녹조누리 serve.py 가 한 번 부른다 ───────────────────────────
def init(roots=None, log=print):
    global DATA_ROOTS
    if roots:
        DATA_ROOTS = [os.path.normpath(r) for r in roots]
    for r in _roots():
        ds = dates_in(r)
        ready = [d for d in ds if d["ready"]]
        log("  [학습] %s  촬영일 %d일 · 학습 가능 %d일 · 캡처 %d장"
            % (r, len(ds), len(ready), sum(d["captures"] for d in ds)))
    rs = runs_list()
    if rs:
        log("  [모델] %d개  (지금 판정이 쓰는 것: %s)"
            % (len(rs), os.path.relpath(active_ckpt(), ROOT)))
