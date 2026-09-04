# -*- coding: utf-8 -*-
r"""학습 웹앱 — 서버 (docs/DESIGN.md §5·§8).

    녹조누리 서버가 /api/train/<…> 를 이 모듈의 dispatch() 에 넘긴다 (web/api/server.py).
    2026-08-26 까지는 독립 서버(:8770 · 학습.bat)였다 — 앱 넷을 한 서버·한 화면으로
    합치면서 HTTP 껍데기(Handler·main)를 걷고 라우팅 함수만 남겼다.

## 왜 앱인가 — 학습이 서버에 묶여 있었다

라벨링은 앱이었고(`webapp.py`), 굽기·판정·서비스는 실행기(`.bat`)였는데 **학습만
사람이 터미널에서 인자 열두 개를 쳐서** 돌렸다. 그 자리가 연구실 서버였다.

    python greenalgae/learn/train.py --data ./dataset --arch unet \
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
ACTIVE = os.path.join(RUNS, "active.txt")     # 판정이 읽는 체크포인트 (greenalgae/paths.py:CKPT)

# 촬영일별 녹조 강도 — 지역 프로필에서 (webapp.py 와 같은 표)
from greenalgae import regions as _regions   # noqa: E402
from greenalgae.learn import codes        # noqa: E402  라벨 코드·스키마의 유일한 진실
ALGAE = _regions.algae()

# ── 이 PC 실측 (2026-08-31 · RTX 3060 Ti 8GB · i5-12400F 6C/12T · bf16 · unet base=32)
#
#   patch 512 · bs  8  →  0.25 초/step · VRAM 최대 5.99 GB   ← 이 카드의 상한
#   patch 512 · bs 12  →  VRAM 8.93 GB 로 넘쳐 8.10 초/step   ← **31배 느려진다**
#   patch 384 · bs 12  →  0.35 초/step (5.00 Mpx/초) — 512·bs8 (8.10 Mpx/초) 보다 못하다
#   검증(880×1200 통짜)   0.098 초/캡처
#   표준화 통계           0.058 초/캡처 — 학습 시작 때 한 번 (24일이면 약 4분)
#   읽기                  workers 6 에서 17.2 배치/초 = GPU(3.9)의 4.4배 → 병목이 아니다
#   클래스 수는 속도와 무관 — 이진 0.248초 · 4클래스 0.251초
#
# 그래서 bs·patch·workers 는 고정이고, 프리셋이 바꾸는 것은 **한 캡처에서 패치를 몇 장
# 뽑는가(ppi)** 와 epoch 수뿐이다. bs 를 올리는 선택지는 두지 않는다 — 이 카드에서는
# 반드시 느려진다.
SEC_STEP, SEC_VAL, SEC_STAT = 0.25, 0.098, 0.058
BS, PATCH, WORKERS = 8, 512, 6

PRESETS = {
    "quick": {"label": "빠르게", "epochs": 12, "patience": 6, "ppi": 2, "bs": BS,
              "note": "라벨 소폭 수정 후 · 경향 확인용"},
    "normal": {"label": "기본", "epochs": 40, "patience": 10, "ppi": 4, "bs": BS,
               "note": "촬영일 한 날을 새로 칠했을 때"},
    "full": {"label": "정밀", "epochs": 60, "patience": 14, "ppi": 8, "bs": BS,
             "note": "라벨 기준 변경 시 · 처음부터 재학습"},
}


def estimate(n_train, n_val, ppi, epochs, bs=BS):
    """이 PC 에서 얼마나 걸리나 — 누르기 전에 알아야 밤에 걸지 낮에 걸지 정한다."""
    steps = max(1, int(n_train * ppi / max(bs, 1)))
    per = steps * SEC_STEP + n_val * SEC_VAL
    return {"sec_per_epoch": round(per, 1),
            "sec_total": round(per * epochs + n_train * SEC_STAT, 1),
            "steps_per_epoch": steps}

DATA_ROOTS = _regions.active()["dataset"]   # 지역 프로필의 학습셋 폴더들 (config/regions.json)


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
        # 라벨 스키마를 여기서 같이 읽는다 — 학습 시작이 클래스 수를 이 값으로 정하고,
        # 화면도 「이 날은 몇 클래스 라벨인가」를 보여줄 수 있어야 한다.
        schema = codes.schema_of(p)
        out.append({"date": d, "root": root, "captures": len(xs), "labeled": len(ls),
                    "ready": len(ls) > 0, "mtime": mt,
                    "label_schema": schema, "classes": SCHEMA_CLASSES.get(schema),
                    "algae": algae, "algae_tag": tag})
    return out


def _schema_of_dates(root):
    """[(촬영일, 스키마)] — `_meta.json` 의 label_schema. 표시가 없으면 옛 2-클래스."""
    return [(d["date"], codes.schema_of(os.path.join(root, d["date"])))
            for d in dates_in(root) if d["ready"]]


SCHEMA_CLASSES = {codes.SCHEMA_OLD: 2, codes.SCHEMA_V2: 3, codes.SCHEMA: 4}


def classes_in(root, dates=None):
    """학습에 들어갈 촬영일의 라벨 스키마를 확인하고 클래스 수를 돌려준다.

    값만 보고는 2/3/4 클래스를 안전하게 구분할 수 없으므로 `_meta.json` 만 믿는다.
    서로 다른 스키마가 섞인 채 학습하면 같은 숫자의 의미가 달라지므로 시작을 막는다.

    2026-09-05 — 이것이 없어서 화면이 클래스 수를 안 보내면 `classes = ... or 2` 로
    떨어졌다. **4클래스 라벨셋에 2클래스 학습이 시작되어 육지·그림자가 뭉개진다.**
    """
    wanted = set(dates or [])
    rows = [(d, s) for d, s in _schema_of_dates(root) if not wanted or d in wanted]
    if not rows:
        raise RuntimeError("학습 가능한 라벨 촬영일이 없습니다")
    unknown = sorted({s for _, s in rows if s not in SCHEMA_CLASSES})
    if unknown:
        raise RuntimeError("알 수 없는 라벨 스키마: " + ", ".join(unknown))
    schemas = sorted({s for _, s in rows})
    if len(schemas) != 1:
        detail = ", ".join("%s=%s" % (d, s) for d, s in rows)
        raise RuntimeError("라벨 스키마가 섞여 있어 학습할 수 없습니다: " + detail)
    return SCHEMA_CLASSES[schemas[0]], schemas[0]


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
    """판정이 지금 쓰는 체크포인트 — `runs/active.txt` 없으면 기본값(greenalgae/paths.py)."""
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
            info["note"] = "GPU 없음 · CPU 실행 가능 · 촬영일당 수 시간"
    except Exception as ex:
        info["state"] = "error"
        info["note"] = "torch 없음 · 정보 › 설치 마법사 (%s)" % ex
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
        raise RuntimeError("학습 진행 중 · 끝난 뒤 시작")
    root = body.get("root") or (_roots() or ["./dataset"])[0]
    val = list(body.get("val_dates") or [])
    test = list(body.get("test_dates") or [])
    if not val:
        raise RuntimeError("검증 촬영일 1일 이상 필요")
    if not test:
        raise RuntimeError("시험 촬영일 1일 이상 필요")
    if set(val) & set(test):
        raise RuntimeError("검증 · 시험에 같은 촬영일 불가")
    avail = {d["date"] for d in dates_in(root) if d["ready"]}
    if not (avail - set(val) - set(test)):
        raise RuntimeError("학습 촬영일 없음 · 검증 · 시험 축소 필요")

    pre = PRESETS.get(body.get("preset") or "normal", PRESETS["normal"])
    name = (body.get("name") or time.strftime("run_%m%d_%H%M")).strip()
    name = re.sub(r"[^0-9A-Za-z가-힣_.-]", "_", name) or "run"
    out_dir = os.path.join(RUNS, name)
    arch = body.get("arch") or "unet"
    epochs = max(1, min(int(body.get("epochs") or pre["epochs"]), 500))
    patience = max(0, min(int(body.get("patience") or pre["patience"]), epochs))

    # 클래스 수 — **라벨셋이 정한다.** 화면이 값을 보내면 그것을 쓰되, 없으면 2 로
    # 떨어지던 옛 동작은 폐기했다(2026-09-05): 4-클래스 라벨셋에 2-클래스 학습이
    # 시작되어 육지·그림자가 「그 외」로 뭉개졌다. 이제 라벨의 `_meta.json` 을 읽는다.
    detected, schema = classes_in(root)
    classes = int(body["classes"]) if body.get("classes") else detected
    if classes not in (2, 3, 4):
        raise RuntimeError("클래스는 2 · 3 · 4 중 하나")
    if classes >= 3:
        old_dates = [d for d in _schema_of_dates(root)
                     if d[1] == codes.SCHEMA_OLD and d[0] not in set(val) | set(test)]
        if old_dates:
            raise RuntimeError(
                "%d-클래스인데 옛 2-클래스 라벨인 촬영일이 있다: %s · "
                "재라벨링하거나 클래스를 2 로 두라"
                % (classes, " ".join(d[0] for d in old_dates[:5])))

    cmd = [sys.executable, "-u", TRAIN_PY, "--data", root, "--arch", arch,
           "--val-dates", *val, "--test-dates", *test,
           "--epochs", str(epochs), "--patience", str(patience),
           "--ppi", str(pre["ppi"]), "--bs", str(pre["bs"]),
           "--patch", str(PATCH), "--workers", str(WORKERS),
           "--classes", str(classes), "--out", out_dir]
    # 가중치를 안 주면 train.py 가 빈도 역수로 채운다 (auto_class_weight).
    pw = body.get("pos_weight") or body.get("class_weight")
    if pw:
        pw = [float(x) for x in pw]
        if classes >= 3 and len(pw) != classes:
            raise RuntimeError("클래스 %d 인데 가중치를 %d개 줬다" % (classes, len(pw)))
        if classes == 2 and len(pw) != 1:
            raise RuntimeError("이진에는 가중치 하나만 준다")
        cmd += ["--pos-weight", *["%g" % x for x in pw]]
    JOB["cur"] = Job(cmd, out_dir, epochs, name)
    # 무엇으로 학습을 시작했는지 부르는 쪽이 확인할 수 있게 같이 돌려준다 —
    # 클래스 수가 라벨 스키마와 어긋나면 여기서 드러난다.
    return {"ok": True, "name": name, "out": out_dir,
            "classes": classes, "label_schema": schema}


def apply_model(name):
    """이 모델을 판정에 쓴다 — `runs/active.txt` 한 줄. 되돌리기도 한 줄이다."""
    ck = os.path.join(RUNS, name, "best.pt")
    if not os.path.exists(ck):
        raise RuntimeError("best.pt 없음: %s" % ck)
    os.makedirs(RUNS, exist_ok=True)
    with open(ACTIVE, "w", encoding="utf-8") as f:
        f.write(os.path.abspath(ck))
    return {"ok": True, "ckpt": os.path.abspath(ck)}


# ── 라우팅 — 녹조누리 서버가 부른다 ──────────────────────────────────
# `req` 는 web/api/server.py 의 Handler (req._json(code, obj) 만 쓴다).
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
            return J({"presets": PRESETS,
                      "bench": {"sec_step": SEC_STEP, "sec_val": SEC_VAL,
                                "sec_stat": SEC_STAT, "bs": BS, "patch": PATCH,
                                "workers": WORKERS,
                                "gpu": "RTX 3060 Ti 8GB 실측 (2026-08-31)"}})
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


# ── 작업 목록 — 녹조누리 「진행 중」 표시가 읽는다 (web/api/registry.py) ─────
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
