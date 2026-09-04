# -*- coding: utf-8 -*-
"""설치 마법사 — 이 PC 에 무엇이 깔려 있고 무엇이 빠졌나, 빠진 것을 pip 로 넣는다.

    GET  /api/setup                  환경(파이썬 · pip · GPU · 디스크 · 인터넷) + 묶음별 설치 상태
    POST /api/setup/install          {group | packages[], variant} → 작업(jobs.py) 하나로 pip 실행
    POST /api/setup/verify           {packages[]} → 실제 import 시험 (torch 는 CUDA 까지)

## 경계

파이썬 자체는 웹이 못 깐다. `설치.bat` 이 「파이썬 찾기 → .venv → numpy 하나」까지 하고
녹조누리를 띄우면, 나머지(rasterio · torch · opencv …)는 이 화면이 한다. 서버가 뜨는 데
필요한 것은 numpy 뿐이라 그것이 가능하다 (무거운 것은 전부 지연 임포트).

## 꾸러미의 진실은 pyproject.toml 하나

묶음(map · viz · tools · hub)은 `[project.optional-dependencies]` 를 tomllib 로 읽는다.
여기에는 **묶음의 뜻과 순서**만 있다 — 목록을 두 벌 두면 갈린다.

## torch 판

GPU 가 있으면 CUDA 판, 없으면 CPU 판. `nvidia-smi` 가 알려 주는 CUDA 버전으로 고른다:
12.4 이상 → cu124 · 12.1 이상 → cu121 · 그 밖 → cpu. 사람이 바꿀 수 있다.
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import time
try:
    import tomllib
except ModuleNotFoundError:            # Python 3.10 — 표준 tomllib 이 없다. 백포트로 대체.
    import tomli as tomllib

from web.api import jobs
from web.paths import ROOT

PYPROJECT = os.path.join(ROOT, "pyproject.toml")

# 묶음 — 뜻 · 순서 · 어느 extra 인가. 목록 자체는 pyproject 에서 읽는다.
GROUPS = (
    {"id": "server", "label": "서버 (기본)", "why": "서버 · 라벨링",
     "extra": None, "packages": ["numpy"], "required": True},
    {"id": "map", "label": "판정 · 산출", "why": "정사영상 · 지수 · 색인 · 뷰어",
     "extra": "map", "required": False},
    {"id": "torch", "label": "학습 · AI 판정", "why": "학습 · AI 판정 · AI 사전 라벨",
     "extra": None, "packages": ["torch"], "required": False, "variant": True},
    {"id": "viz", "label": "시각화", "why": "PNG · 스컴 편집기",
     "extra": "viz", "required": False},
    {"id": "tools", "label": "데이터 처리", "why": "TIFF 전처리",
     "extra": "tools", "required": False},
    {"id": "hub", "label": "Hub (선택)", "why": "Hugging Face",
     "extra": "hub", "required": False},
)

# 배포 이름 → import 이름 (다른 것만)
IMPORT_NAME = {"opencv-python": "cv2", "pillow": "PIL", "huggingface_hub": "huggingface_hub",
               "opencv-python-headless": "cv2"}

TORCH_INDEX = {"cu128": "https://download.pytorch.org/whl/cu128",
               "cu126": "https://download.pytorch.org/whl/cu126",
               "cu124": "https://download.pytorch.org/whl/cu124",
               "cu121": "https://download.pytorch.org/whl/cu121",
               "cpu": "https://download.pytorch.org/whl/cpu"}
# 2026-09-05 — cu126·cu128 을 더했다. Blackwell(RTX 50 계열)은 cu124 로는 안 돈다.
# 실측: RTX 5070 Ti Laptop 은 torch 2.11.0+cu128 에서만 cuda True 였다.

# 구성 — 화면의 「전부 · 라벨링만 · 판정·산출만」
PROFILES = (
    {"id": "all", "label": "전부", "groups": ["server", "map", "torch", "viz", "tools"],
     "why": "권장 · 5~15분"},
    {"id": "label", "label": "라벨링만", "groups": ["server", "tools"],
     "why": "1~2분"},
    {"id": "ops", "label": "판정 · 산출만", "groups": ["server", "map", "torch"],
     "why": "torch 포함"},
)


def _norm(spec):
    """'opencv-python>=4' → ('opencv-python', 'opencv-python>=4')"""
    name = re.split(r"[<>=!~\[; ]", spec.strip(), 1)[0].lower().replace("_", "-")
    return name, spec.strip()


def extras():
    try:
        with open(PYPROJECT, "rb") as f:
            proj = tomllib.load(f)["project"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return {}, []
    return proj.get("optional-dependencies", {}), proj.get("dependencies", [])


def groups():
    ex, deps = extras()
    out = []
    for g in GROUPS:
        specs = list(ex.get(g["extra"], [])) if g.get("extra") else list(g.get("packages", []))
        if g["id"] == "torch":
            specs = [s for s in deps if _norm(s)[0] == "torch"] or ["torch>=2.2"]
        pk = []
        for sp in specs:
            name, spec = _norm(sp)
            ver = installed_version(name)
            pk.append({"name": name, "spec": spec, "import": IMPORT_NAME.get(name, name.replace("-", "_")),
                       "installed": ver is not None, "version": ver})
        n_ok = sum(1 for p in pk if p["installed"])
        out.append(dict(g, packages=pk, n=len(pk), n_ok=n_ok,
                        state="ok" if n_ok == len(pk) else "none" if n_ok == 0 else "part"))
    return out


def installed_version(dist):
    """배포 메타데이터만 본다 — import 하지 않는다 (torch 는 import 에 몇 초)."""
    for cand in (dist, dist.replace("-", "_")):
        try:
            return importlib.metadata.version(cand)
        except importlib.metadata.PackageNotFoundError:
            continue
    # 메타데이터가 없어도 모듈은 있을 수 있다 (개발 설치 등)
    name = IMPORT_NAME.get(dist, dist.replace("-", "_"))
    try:
        return "?" if importlib.util.find_spec(name) else None
    except (ImportError, ValueError):
        return None


# ── 환경 ─────────────────────────────────────────────────────────────
_CACHE = {"t": 0, "env": None}


def _run(cmd, timeout=6):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""


def gpu():
    rc, out = _run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"])
    if rc != 0 or not out.strip():
        return {"present": False, "name": None, "driver": None, "vram_gb": None, "cuda": None, "variant": "cpu",
                "note": "NVIDIA GPU 없음 · CPU 빌드"}
    parts = [p.strip() for p in out.strip().splitlines()[0].split(",")]
    name, driver = parts[0], parts[1] if len(parts) > 1 else None
    vram = None
    if len(parts) > 2:
        m = re.search(r"(\d+)", parts[2])
        vram = round(int(m.group(1)) / 1024, 1) if m else None
    rc2, head = _run(["nvidia-smi"])
    # 드라이버 610 계열은 머리글을 "CUDA UMD Version:" 으로 찍는다 (실측 2026-09-05).
    # 예전 정규식은 그것을 못 읽어 GPU 가 있는데도 CPU 판을 권했다.
    m = re.search(r"CUDA(?:\s+UMD)?\s+Version:\s*([\d.]+)", head or "")
    cuda = m.group(1) if m else None
    variant = "cpu"
    try:
        v = float(cuda) if cuda else 0
        variant = ("cu128" if v >= 12.8 else "cu126" if v >= 12.6
                   else "cu124" if v >= 12.4 else "cu121" if v >= 12.1 else "cpu")
    except ValueError:
        pass
    return {"present": True, "name": name, "driver": driver, "vram_gb": vram, "cuda": cuda, "variant": variant,
            "note": ("CUDA %s → torch %s" % (cuda, variant)) if variant != "cpu"
                    else "CUDA %s · 드라이버 갱신 권장 · CPU 빌드" % cuda}


def internet():
    import urllib.request
    try:
        req = urllib.request.Request("https://pypi.org/simple/pip/", method="HEAD")
        urllib.request.urlopen(req, timeout=3)
        return True
    except Exception:
        return False


def env(force=False):
    if not force and _CACHE["env"] and time.time() - _CACHE["t"] < 60:
        return _CACHE["env"]
    py = jobs.python()
    venv = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
    rc, pipv = _run([py, "-m", "pip", "--version"], timeout=15)
    m = re.search(r"pip (\S+)", pipv or "")
    du = shutil.disk_usage(ROOT)
    e = {
        "python": {"exe": py, "version": "%d.%d.%d" % sys.version_info[:3], "venv": os.path.exists(venv),
                   "ok": sys.version_info >= (3, 10),
                   "note": "3.10 이상 필요" if sys.version_info < (3, 10) else (".venv" if os.path.exists(venv) else "시스템 Python")},
        "pip": {"version": m.group(1) if m else None, "ok": bool(m)},
        "gpu": gpu(),
        "disk": {"free_gb": round(du.free / (1 << 30), 1), "ok": du.free > 8 * (1 << 30),
                 "note": "약 6 GB 필요"},
        "internet": internet(),
        "root": ROOT,
    }
    _CACHE.update(t=time.time(), env=e)
    return e


def status(force=False, quick=False):
    """quick=True 면 환경 검사(nvidia-smi · pip · 인터넷 3초)를 건너뛴다 — 부팅 띠용."""
    gs = groups()
    missing_required = [p["name"] for g in gs if g["required"] for p in g["packages"] if not p["installed"]]
    job = jobs.status()
    out = {"groups": gs, "profiles": list(PROFILES), "variants": list(TORCH_INDEX),
           "missing_required": missing_required,
           "missing_groups": [g["label"] for g in gs if g["state"] != "ok" and g["id"] != "hub"],
           "all_ok": all(g["state"] == "ok" for g in gs if g["id"] != "hub"),
           "job": job,
           "hint": hint(job["log"][-40:]) if job.get("kind") == "pip" and job.get("state") == "error" else None}
    if not quick:
        out["env"] = env(force)
    return out


# ── 설치 — pip 를 작업 러너로 (한 번에 하나 · 로그 스트리밍 · 레일 「진행」에 표시) ───
def _installed_variant():
    """지금 깔린 torch 가 어느 판인가 — "2.14.0+cpu" → "cpu", "2.11.0+cu128" → "cu128".
    로컬 버전 꼬리표가 없으면(PyPI 기본 판) "cpu" 로 본다."""
    v = installed_version("torch")
    if not v:
        return None
    return v.split("+")[1] if "+" in v else "cpu"


def install(body):
    gid = body.get("group")
    pkgs = body.get("packages")
    variant = body.get("variant") or "cpu"
    gs = {g["id"]: g for g in groups()}
    if gid and gid in gs:
        g = gs[gid]
        specs = [p["spec"] for p in g["packages"]]
        label = "설치 · " + g["label"]
    elif isinstance(pkgs, list) and pkgs:
        specs = [str(p) for p in pkgs if re.fullmatch(r"[A-Za-z0-9_.\-\[\]<>=!~ ,]+", str(p))]
        label = "설치 · " + ", ".join(_norm(s)[0] for s in specs)
        gid = "pkg"
    else:
        return {"error": "group 또는 packages 필요"}
    if not specs:
        return {"error": "설치할 것 없음"}
    args = ["install", "--upgrade"] + specs
    if any(_norm(s)[0] == "torch" for s in specs) and variant in TORCH_INDEX:
        args += ["--index-url", TORCH_INDEX[variant]]
        label += " (" + variant + ")"
        # ★ --upgrade 만으로는 판이 안 바뀐다 (2026-09-05 실측).
        #   PyPI 의 CPU 판(2.14.0)이 CUDA 인덱스의 최신(2.6.0+cu124)보다 버전이 높아서
        #   pip 이 "이미 최신"으로 보고 아무것도 안 한다 — 작업은 "끝"으로 뜨는데 그대로 CPU 다.
        #   판을 바꾸는 것은 올리는 것이 아니라 갈아 끼우는 것이므로 강제 재설치가 맞다.
        if _installed_variant() != variant:
            args += ["--force-reinstall", "--no-cache-dir"]
    _CACHE["env"] = None
    return jobs.start_cmd("pip", label, gid, _pip_cmd(args))


def _has_pip():
    rc, out = _run([jobs.python(), "-c", "import pip"], timeout=20)
    return rc == 0


def _pip_cmd(args):
    """pip 가 없는 .venv(실측: 이 PC 의 .venv 가 그랬다)면 ensurepip 로 먼저 넣고 잇는다 —
    한 작업 안에서, 출력은 그대로 흘려보낸다."""
    py = jobs.python()
    if _has_pip():
        return [py, "-m", "pip"] + args
    driver = ("import subprocess, sys; "
              "print('  pip 없음 · ensurepip 설치', flush=True); "
              "r = subprocess.call([sys.executable, '-m', 'ensurepip', '--upgrade']); "
              "sys.exit(r or subprocess.call([sys.executable, '-m', 'pip'] + sys.argv[1:]))")
    return [py, "-c", driver] + args


def verify(names):
    """실제 import — 하위 프로세스에서 (서버 프로세스에 torch 를 올리지 않는다)."""
    code = r"""
import importlib, json, sys, time
out = {}
for n in sys.argv[1:]:
    t = time.time()
    try:
        m = importlib.import_module(n)
        r = {"ok": True, "version": getattr(m, "__version__", None), "sec": round(time.time() - t, 1)}
        if n == "torch":
            r["cuda"] = bool(m.cuda.is_available())
            r["device"] = m.cuda.get_device_name(0) if r["cuda"] else "cpu"
        out[n] = r
    except Exception as e:
        out[n] = {"ok": False, "error": str(e)[:300]}
print(json.dumps(out))
"""
    names = [n for n in names if re.fullmatch(r"[A-Za-z0-9_.]+", n)]
    if not names:
        return {}
    rc, out = _run([jobs.python(), "-c", code] + names, timeout=180)
    try:
        import json
        return json.loads(out.strip().splitlines()[-1])
    except Exception:
        return {n: {"ok": False, "error": "검증 실행 실패 · " + (out or "")[-300:]} for n in names}


def hint(log_tail):
    """pip 로그 끝부분에서 사유를 짚는다 — 사람이 다음에 무엇을 할지 알아야 한다."""
    t = "\n".join(log_tail or [])
    if re.search(r"No module named pip", t, re.I):
        return "pip 없음 · ensurepip 자동 시도"
    if re.search(r"No matching distribution|Could not find a version", t, re.I):
        return "이 Python 버전용 wheel 없음 · Python 3.10~3.12 권장 · torch 빌드(cu/cpu) 확인"
    if re.search(r"Could not fetch URL|Connection|timed out|Temporary failure|SSL|proxy", t, re.I):
        return "인터넷 연결 안 됨 또는 프록시 · 프록시 설정 후 다시 (오프라인: pip install <wheel 파일>)"
    if re.search(r"WinError 5|Permission denied|Access is denied", t, re.I):
        return "파일 잠김 · 다른 Python 프로그램을 닫고 다시"
    if re.search(r"No space left|disk", t, re.I):
        return "디스크 부족 · 6 GB 이상 필요"
    if re.search(r"error: Microsoft Visual C\+\+", t, re.I):
        return "C++ 빌드 도구 필요 · wheel 이 있는 버전으로"
    return None
