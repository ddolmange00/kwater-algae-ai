# -*- coding: utf-8 -*-
"""지역 프로필 — 어느 수역의 어느 폴더를 읽고 쓰는가.

    config/regions.json          이 PC 의 지역 목록 · 활성 지역 (추적 안 함 — 경로가 PC 마다 다르다)
    config/regions.example.json  본보기 (추적)

2026-08-26 이전에는 대청호 회남수역 하나뿐이라 경로가 `greenalgae/paths.py` 에 박혀 있었다.
낙동강 등 다른 수역이 들어오면 원본·자세·산출·색인·학습셋이 수역마다 갈려야 한다.
이 모듈이 **활성 지역 하나**의 경로를 내주고, `greenalgae/paths.py` 가 그것으로 상수를 채운다.
지역을 바꾸면 서버를 다시 띄운다 — 경로가 import 시점 상수라서다 (web/serve.py 감독 루프).

    {
      "regions_root": "regions",                ← 자동 배치 지역의 뿌리
      "active": "daecheong_hoenam",
      "regions": [
        { "id": "daecheong_hoenam", "name": "대청호 회남수역", "mode": "custom",
          "raw": "data/raw_kwater/daecheong_hoenam_2022", "sfm": "sfm", "out": "greenalgae/out",
          "data": "greenalgae/data", "dataset": ["dataset", "dataset_pending", "dataset_archive"],
          "fixed": "greenalgae/scum/fixed/daecheong_hoenam",
          "center": [36.436, 127.579], "zoom": 14, "algae": { "20221013": [12.0, "보통"] } },
        { "id": "nakdong_x", "name": "낙동강 …", "mode": "auto" }   ← regions/nakdong_x/{raw,sfm,out,data,dataset}
      ]
    }

    mode = auto    <regions_root>/<id>/raw · sfm · out · data · dataset  — 폴더만 만들면 알아서
    mode = custom  raw · sfm · out · data · dataset[] · fixed 를 직접 적는다
    환경변수 ALGAE_REGION=<id> 가 있으면 active 보다 우선한다 (실험용).

상대경로는 저장소 뿌리 기준이다. 이 모듈은 `greenalgae/paths.py` 보다 먼저 읽히므로 paths 를 import 하지 않는다.
"""
from __future__ import annotations

import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONFIG_DIR = os.path.join(ROOT, "config")
FILE = os.path.join(CONFIG_DIR, "regions.json")
EXAMPLE = os.path.join(CONFIG_DIR, "regions.example.json")

KEYS = ("raw", "sfm", "out", "data", "dataset", "fixed")
ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")

# 대청호 회남수역 — 2026-08-26 까지 코드에 박혀 있던 값 그대로 (폴더 이사 없음)
DAECHEONG = {
    "id": "daecheong_hoenam", "name": "대청호 회남수역", "mode": "custom",
    "raw": "data/raw_kwater/daecheong_hoenam_2022", "sfm": "sfm", "out": "greenalgae/out",
    "data": "greenalgae/data", "dataset": ["dataset", "dataset_pending", "dataset_archive"],
    "fixed": "greenalgae/scum/fixed/daecheong_hoenam",
    "center": [36.436, 127.579], "zoom": 14,
    # K-water greenalgae.tif 로 잰 촬영일별 녹조 강도 (참고용) — 라벨링·학습 화면이 보여 준다
    "algae": {
        "20220920": [37.8, "심함"], "20220916": [36.3, "심함"], "20220831": [26.3, "보통"],
        "20221013": [12.0, "보통"], "20221011": [11.3, "보통"], "20221015": [10.1, "보통"],
        "20221019": [8.9, "약함"], "20221005": [5.7, "약함"], "20220819": [2.0, "약함"],
        "20221021": [0.7, "없음"], "20220812": [0.3, "없음"], "20221017": [0.1, "없음"],
    },
}
DEFAULT = {"regions_root": "regions", "active": "daecheong_hoenam", "regions": [DAECHEONG]}


def _abs(p):
    p = os.path.expanduser(str(p or ""))
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(ROOT, p))


def load():
    """파일이 없으면 기본(대청호 하나). 깨져 있어도 기본으로 뜬다 — 화면이 비면 고칠 수 없다."""
    cfg = None
    try:
        with open(FILE, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = None
    if not isinstance(cfg, dict) or not isinstance(cfg.get("regions"), list) or not cfg["regions"]:
        cfg = json.loads(json.dumps(DEFAULT))
    cfg.setdefault("regions_root", "regions")
    ids = [r.get("id") for r in cfg["regions"]]
    if cfg.get("active") not in ids:
        cfg["active"] = ids[0]
    return cfg


def save(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, FILE)


def ensure():
    """첫 실행 — config/regions.json 이 없으면 기본(대청호 하나)을 써 두고, regions_root 폴더를
    만든다. 설치.bat · 녹조누리.bat 둘 다 서버를 띄우므로 여기 한 곳이면 된다 (web/serve.py)."""
    cfg = load()
    if not os.path.exists(FILE):
        try:
            save(cfg)
        except OSError:
            pass
    try:
        os.makedirs(_abs(cfg.get("regions_root", "regions")), exist_ok=True)
    except OSError:
        pass
    return cfg


def validate(cfg):
    """저장 전 검사. 문제가 있으면 문장으로 돌려준다 (없으면 None)."""
    if not isinstance(cfg.get("regions"), list) or not cfg["regions"]:
        return "지역이 하나 이상 필요"
    seen = set()
    for r in cfg["regions"]:
        rid = str(r.get("id") or "")
        if not ID_RE.match(rid):
            return "id 는 영문 소문자로 시작 · 소문자·숫자·_ 만 (2~32자): %r" % rid
        if rid in seen:
            return "id 중복: " + rid
        seen.add(rid)
        if not str(r.get("name") or "").strip():
            return rid + " · 이름 필요"
        if r.get("mode", "auto") not in ("auto", "custom"):
            return rid + " · mode 는 auto 또는 custom"
        if r.get("mode") == "custom":
            for k in ("raw", "sfm", "out", "data"):
                if not str(r.get(k) or "").strip():
                    return rid + " · 직접 지정 지역은 " + k + " 경로 필요"
        c = r.get("center")
        if c is not None and not (isinstance(c, list) and len(c) == 2
                                  and all(isinstance(x, (int, float)) for x in c)):
            return rid + " · center 는 [위도, 경도]"
    if cfg.get("active") not in seen:
        return "활성 지역이 목록에 없음"
    return None


def resolve(r, cfg=None):
    """지역 하나 → 절대경로 묶음. auto 는 regions_root/<id>/… 로 편다."""
    cfg = cfg or load()
    rid = r["id"]
    if r.get("mode", "auto") == "auto":
        base = os.path.join(_abs(cfg.get("regions_root") or "regions"), rid)
        paths = {"raw": os.path.join(base, "raw"), "sfm": os.path.join(base, "sfm"),
                 "out": os.path.join(base, "out"), "data": os.path.join(base, "data"),
                 "dataset": [os.path.join(base, "dataset")],
                 "fixed": _abs(r.get("fixed") or os.path.join("greenalgae", "scum", "fixed", rid)),
                 "base": base}
    else:
        ds = r.get("dataset") or ["dataset"]
        if isinstance(ds, str):
            ds = [ds]
        paths = {"raw": _abs(r.get("raw")), "sfm": _abs(r.get("sfm")), "out": _abs(r.get("out")),
                 "data": _abs(r.get("data")), "dataset": [_abs(d) for d in ds],
                 "fixed": _abs(r.get("fixed") or os.path.join("greenalgae", "scum", "fixed", rid)),
                 "base": None}
    out = dict(r)
    out.update(paths)
    out.setdefault("center", [36.436, 127.579])
    out.setdefault("zoom", 14)
    out.setdefault("algae", {})
    out["mode"] = r.get("mode", "auto")
    return out


def active_id(cfg=None):
    cfg = cfg or load()
    env = os.environ.get("ALGAE_REGION")
    if env and any(r.get("id") == env for r in cfg["regions"]):
        return env
    return cfg["active"]


def active(cfg=None):
    cfg = cfg or load()
    rid = active_id(cfg)
    r = next(x for x in cfg["regions"] if x.get("id") == rid)
    return resolve(r, cfg)


def algae(cfg=None):
    """촬영일 → (강도 %, 이름표). 라벨링·학습 화면의 참고 표시."""
    a = active(cfg).get("algae") or {}
    return {d: (float(v[0]), str(v[1])) for d, v in a.items()
            if isinstance(v, (list, tuple)) and len(v) == 2}


def set_active(rid):
    cfg = load()
    if not any(r.get("id") == rid for r in cfg["regions"]):
        raise ValueError("모르는 지역: " + rid)
    cfg["active"] = rid
    save(cfg)
    return cfg


def set_path(rid, key, path):
    """라벨링 화면의 「원본 폴더 변경」 같은 한 칸 수정. auto 지역이면 custom 으로 바뀐다."""
    cfg = load()
    r = next((x for x in cfg["regions"] if x.get("id") == rid), None)
    if r is None or key not in KEYS:
        return None
    if r.get("mode", "auto") == "auto":
        full = resolve(r, cfg)
        r.update({"mode": "custom", "raw": full["raw"], "sfm": full["sfm"], "out": full["out"],
                  "data": full["data"], "dataset": full["dataset"], "fixed": full["fixed"]})
    r[key] = path
    save(cfg)
    return r


def _dates_in(base):
    try:
        return sorted(x for x in os.listdir(base)
                      if len(x) == 8 and x.isdigit() and os.path.isdir(os.path.join(base, x)))
    except OSError:
        return []


def stats(r, cfg=None, primary="ndci"):
    """폴더에서 그대로 센다 — 화면의 지역 피커와 설정 표가 먹는다."""
    full = resolve(r, cfg)
    raw = _dates_in(full["raw"])
    sfm = [d for d in _dates_in(full["sfm"]) if os.path.exists(os.path.join(full["sfm"], d, "poses.npz"))]
    out = _dates_in(full["out"])
    idx_dir = os.path.join(full["data"], primary, "index")
    try:
        idx = sorted(f[:-5] for f in os.listdir(idx_dir) if f.endswith(".json") and f[:-5].isdigit())
    except OSError:
        idx = []
    ds = sum(len(_dates_in(d)) for d in full["dataset"])
    return {"raw": len(raw), "sfm": len(sfm), "out": len(out), "index": len(idx), "dataset": ds,
            "exists": {k: (any(os.path.isdir(d) for d in full[k]) if k == "dataset"
                           else os.path.isdir(full[k])) for k in KEYS}}


def listing(primary="ndci"):
    """화면용 — 전부 + 통계 + 활성."""
    cfg = load()
    act = active_id(cfg)
    rows = []
    for r in cfg["regions"]:
        full = resolve(r, cfg)
        rows.append(dict(full, stats=stats(r, cfg, primary), active=(r["id"] == act)))
    return {"active": act, "regions_root": cfg.get("regions_root", "regions"),
            "regions_root_abs": _abs(cfg.get("regions_root", "regions")),
            "regions_root_exists": os.path.isdir(_abs(cfg.get("regions_root", "regions"))),
            "env_override": os.environ.get("ALGAE_REGION") or None,
            "file": FILE, "regions": rows}


def scaffold(r, cfg=None):
    """auto 지역의 폴더를 만든다 — 만들어 두면 원본만 넣으면 된다."""
    full = resolve(r, cfg)
    if full.get("base"):
        for k in ("raw", "sfm", "out", "data"):
            os.makedirs(full[k], exist_ok=True)
        for d in full["dataset"]:
            os.makedirs(d, exist_ok=True)
    return full
