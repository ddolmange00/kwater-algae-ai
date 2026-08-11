# -*- coding: utf-8 -*-
"""판정 레지스트리 — **폴더에 넣으면 화면에 뜬다.**

    map/판정/
    ├── 10_ndci.py            판정식  (파이썬 파일)
    ├── 20_chla_kwater.py     판정식
    ├── 30_unet/              모델    (폴더 + best.pt + 판정.json)
    └── 40_attunet/           모델

    from algae_ortho.registry import discover
    for e in discover():
        print(e.id, e.label, e.kind, e.source)

왜 이런 구조인가
================
새 알고리즘이나 새로 학습한 모델을 붙일 때마다 파이프라인 코드를 고치면,
고치는 사람이 파이프라인 전체를 알아야 하고 실수하면 다른 판정까지 깨진다.
**넣기만 하면 되게** 만들어 두면 팀원이 자기 산출물을 스스로 붙일 수 있다.

판정식 파일 규약
----------------
    LABEL  = "NDCI"          화면에 뜰 이름  (없으면 파일명)
    UNIT   = ""              단위           (예 "µg/L")
    SOURCE = "raw"           입력 스케일     raw | interim   (아래 ⚠ 참조)
    RAMP   = "algae"         색 눈금        algae | chla
    RANGE  = None            색 범위 고정    (lo, hi) 또는 None(그날 분위수)

    def score(b):
        \"\"\"b = (5, h, w) float32 · [Blue, Green, Red, RedEdge, NIR] → (h, w)\"\"\"

모델 폴더 규약
--------------
    best.pt          가중치.  `map/models/algae_unet.py` 구조(5채널) 또는 smp U-Net
    판정.json        {"label": "U-Net 1차", "source": "interim", "range": [0, 1]}
                     없으면 폴더 이름과 기본값을 쓴다

⚠ SOURCE 가 왜 필요한가 (2026-08-11 실측)
    같은 촬영일이라도 **판정마다 필요한 입력 스케일이 다르다.**
      · 규칙식(NDCI·K-water 원래식)은 `raw` — 보정된 반사율이라 밴드 비율이 맞다.
        보정 이전 프레임을 넣으면 K-water 원래식이 0 µg/L 로 붕괴한다.
      · 1차 학습 모델은 `interim` — `mean`/`std` 가 고정 절대값이라 학습 때와 같은
        스케일이어야 한다. raw 를 넣으면 표준화 후 전 화소가 −1.35~−0.70 에 갇혀
        **양성이 0% 나온다**.
    보정된 반사율로 재학습하면 전부 `raw` 로 통일된다. 그때까지의 사실이다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from dataclasses import dataclass, field

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(os.path.dirname(_HERE))
# 판정 폴더는 이 패키지 옆(map/판정)에 둔다 — 도구 하나로 자체 완결시키기 위해.
DIR = os.environ.get("ALGAE_JUDGE_DIR",
                     os.path.join(os.path.dirname(_HERE), "판정"))
SOURCES = ("raw", "interim")


@dataclass
class Entry:
    id: str                     # 화면·파일에서 쓰는 짧은 이름 (밴드 이름이 된다)
    label: str                  # 사람이 읽는 이름
    kind: str                   # "식" | "모델"
    source: str                 # raw | interim
    path: str
    unit: str = ""
    ramp: str = "algae"
    range: tuple | None = None
    order: int = 999
    note: str = ""
    _fn: object = field(default=None, repr=False)

    def build(self, device=None):
        """(5,h,w) → (h,w) 판정 함수. 못 만들면 예외를 그대로 올린다."""
        if self._fn is not None:
            return self._fn
        self._fn = (_load_formula(self) if self.kind == "식"
                    else _load_model(self, device))
        return self._fn

    def to_dict(self):
        return {"id": self.id, "label": self.label, "kind": self.kind,
                "source": self.source, "unit": self.unit, "ramp": self.ramp,
                "range": list(self.range) if self.range else None,
                "order": self.order, "note": self.note}


# ══════════════════════════════════════════════════════════════════════
def _clean(name: str) -> tuple:
    """`30_unet` → (30, 'unet'). 숫자 앞머리는 표시 순서일 뿐 이름이 아니다."""
    m = re.match(r"^(\d+)[_\-\s]+(.+)$", name)
    return (int(m.group(1)), m.group(2)) if m else (999, name)


def discover(directory: str = None) -> list:
    """등록된 판정을 전부 찾는다. 잘못된 항목은 **건너뛰지 않고 사유와 함께** 남긴다."""
    d = directory or DIR
    out = []
    if not os.path.isdir(d):
        return out
    for name in sorted(os.listdir(d)):
        p = os.path.join(d, name)
        if name.startswith((".", "_")) or name.lower().endswith((".md", ".txt")):
            continue
        if os.path.isfile(p) and name.endswith(".py"):
            order, base = _clean(name[:-3])
            out.append(_read_formula_meta(p, base, order))
        elif os.path.isdir(p):
            order, base = _clean(name)
            e = _read_model_meta(p, base, order)
            if e:
                out.append(e)
    out.sort(key=lambda e: (e.order, e.id))
    return out


def _read_formula_meta(path, base, order):
    mod = _import(path, f"_judge_{base}")
    src = str(getattr(mod, "SOURCE", "raw")).lower()
    rng = getattr(mod, "RANGE", None)
    return Entry(id=str(getattr(mod, "ID", base)),
                 label=str(getattr(mod, "LABEL", base)),
                 kind="식",
                 source=src if src in SOURCES else "raw",
                 path=path,
                 unit=str(getattr(mod, "UNIT", "")),
                 ramp=str(getattr(mod, "RAMP", "algae")),
                 range=tuple(rng) if rng else None,
                 order=order,
                 note=str(getattr(mod, "NOTE", "")))


def _read_model_meta(path, base, order):
    ck = os.path.join(path, "best.pt")
    if not os.path.isfile(ck):
        return None
    cfg = {}
    for fn in ("판정.json", "judge.json"):
        fp = os.path.join(path, fn)
        if os.path.isfile(fp):
            try:
                cfg = json.load(open(fp, encoding="utf-8"))
            except Exception:
                pass
            break
    src = str(cfg.get("source", "interim")).lower()
    rng = cfg.get("range", [0.0, 1.0])
    return Entry(id=str(cfg.get("id", base)),
                 label=str(cfg.get("label", base)),
                 kind="모델",
                 source=src if src in SOURCES else "interim",
                 path=path,
                 unit=str(cfg.get("unit", "")),
                 ramp=str(cfg.get("ramp", "algae")),
                 range=tuple(rng) if rng else None,
                 order=order,
                 note=str(cfg.get("note", "")))


def _import(path, mod_name):
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_formula(e: Entry):
    mod = _import(e.path, f"_judge_{e.id}")
    fn = getattr(mod, "score", None)
    if not callable(fn):
        raise AttributeError(f"{os.path.basename(e.path)} 에 score(b) 가 없다")

    def run(b):
        return np.asarray(fn(b), np.float32)
    return run


def _load_model(e: Entry, device=None):
    import torch
    dev = device or ("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(os.path.join(e.path, "best.pt"), map_location="cpu",
                    weights_only=False)

    # ① 팀 1차 구조 (map/models/algae_unet.py · 5채널 · mean/std 동봉)
    if "arch" in ck and "mean" in ck:
        _map = os.path.dirname(_HERE)
        if _map not in sys.path:
            sys.path.insert(0, _map)
        from models.load import load_model
        M = load_model(os.path.basename(e.path), "best", dev,
                       root=os.path.dirname(e.path))
        e.note = (e.note or f"epoch {M.epoch} · 검증 IoU {M.val_iou:.4f} · tau {M.tau}")

        def run(b):
            return M.predict_prob(M.normalize(b), dev)
        return run

    # ② smp U-Net (args 에 channels·encoder·attention)
    import segmentation_models_pytorch as smp
    a = ck.get("args", {})
    ch = int(a.get("channels", 6))
    model = smp.Unet(a.get("encoder", "resnet34"), encoder_weights=None,
                     decoder_attention_type=(a.get("attention") or None),
                     in_channels=ch, classes=1).to(dev)
    model.load_state_dict(ck["model"])
    model.eval()
    e.note = e.note or f"smp {a.get('encoder', '?')} · {ch}채널"

    def run(b):
        x = np.asarray(b, np.float32)
        v = np.isfinite(x).all(0)
        mu = x[:, v].mean(1)[:, None, None]
        sd = x[:, v].std(1)[:, None, None] + 1e-6
        xs = (x - mu) / sd
        if ch > 5:                       # 학습 규약: 6번째는 NDCI 원값
            d = x[3] + x[2]
            nc = np.zeros_like(d)
            m = np.abs(d) > 1e-9
            nc[m] = (x[3][m] - x[2][m]) / d[m]
            xs = np.concatenate([xs, np.clip(nc, -1, 1)[None]], 0)
        xs = np.nan_to_num(xs[:ch], nan=0.0, posinf=0.0, neginf=0.0)
        c, h, w = xs.shape
        ph, pw = (-h) % 32, (-w) % 32
        if ph or pw:
            xs = np.pad(xs, ((0, 0), (0, ph), (0, pw)), mode="reflect")
        with torch.no_grad():
            p = torch.sigmoid(model(torch.from_numpy(xs[None]).to(dev)))
        return p.squeeze().float().cpu().numpy()[:h, :w]
    return run


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    es = discover()
    print(f"판정 폴더 : {DIR}")
    print(f"등록 {len(es)}개\n")
    print(f"{'id':<10}{'종류':<6}{'입력':<9}{'단위':<7}{'이름'}")
    print("-" * 70)
    for e in es:
        print(f"{e.id:<10}{e.kind:<6}{e.source:<9}{e.unit or '-':<7}{e.label}")
        if e.note:
            print(f"{'':<32}{e.note}")
