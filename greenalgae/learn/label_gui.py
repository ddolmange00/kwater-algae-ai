# -*- coding: utf-8 -*-
r"""라벨링 앱 — 수식 초안을 사람이 육안으로 고친다 (docs/DESIGN.md §3).

    python greenalgae/learn/label_gui.py --data ./dataset/20221011

입력   IMG_XXXX_x.npy / _draft.npy / _valid.npy      (greenalgae/learn/preprocess.py)
출력   IMG_XXXX_label.npy / _edit.npy                (학습 정답)

────────────────────────────────────────────────────────────────────────────
사람이 하는 일은 딱 두 가지다.

  ❌ "여긴 녹조가 아니다"        → 지운다        (나무·정반사·콘크리트·그림자)
  🎨 "여긴 녹조다. 이만큼 진하다" → 진하기를 정한다
────────────────────────────────────────────────────────────────────────────

★ 진하기를 올리는 건 곱하기가 아니라 **더하기**다.
  NDCI 는 부호가 있어 곱하면 음수 구간에서 반대로 간다.
  농도가 NDCI 의 지수함수라 `농도 ×k` = `NDCI + ln(k)/a` 가 된다.
  → 오프셋 더하기. 초안의 공간 텍스처가 그대로 보존된다.

조작
  휠 확대(커서 기준)   가운데드래그/Ctrl+드래그 이동   \ 꾹: 오버레이 끄기
  좌드래그 칠하기      Ctrl+Z 되돌리기                ←→ 이전/다음 (자동저장)
  E 지우기  R 초안  1 2 3 진하기  S 스컴  I 판단불가   [ ] 붓 크기   F 전체보기
"""
import argparse
import glob
import json
import os
import sys
import tkinter as tk

import numpy as np
from PIL import Image, ImageTk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import ui
from ui import (BG, BLUE, CARD, CARD2, F_B, F_L, F_M, F_MONO, F_S, F_XL, GRAY, GREEN,
                      ORANGE, PINK, RED, TEAL, TXT, TXT2, TXT3, YELLOW)

EDIT_NONE, EDIT_ERASED, EDIT_RESTORED, EDIT_IGNORE = 0, 1, 2, 3

# 판정 붓:  key → (단축키, 버튼글자, 색, 설명)
BRUSHES = {
    "erase": ("E", "녹조 아님", RED,
              "여긴 녹조가 아니다 → 지운다.  나무 · 정반사 · 콘크리트 · 그림자."),
    "reset": ("R", "초안 그대로", GRAY,
              "수식 초안 값을 그대로 쓴다 (편집 취소)."),
    "off1": ("1", "＋ 조금", GREEN,
             "녹조인데 초안이 약하다 → 지수를 조금 올린다."),
    "off2": ("2", "＋＋ 많이", YELLOW,
             "녹조인데 초안이 많이 약하다 → 지수를 더 올린다."),
    "off3": ("3", "＋＋＋ 매우", ORANGE,
             "짙은 녹조인데 초안이 한참 약하다 → 크게 올린다."),
    "scum": ("S", "스컴 (최대)", PINK,
             "하얀 스컴 = 가장 짙은 녹조. 수식이 '물이 아니다'라며 지운 곳을 되살린다."),
    "ignore": ("I", "판단 불가", TXT3,
               "애매해서 못 정하겠다 → 학습·평가에서 아예 제외한다."),
}
NEG = ["erase"]
POS = ["reset", "off1", "off2", "off3", "scum"]
UNK = ["ignore"]

TINT = {EDIT_ERASED: (255, 69, 58), EDIT_RESTORED: (255, 159, 10), EDIT_IGNORE: (142, 142, 147)}

VIEWS = {"수식 초안": "draft", "내 라벨": "label", "자연색": "rgb",
         "위색 (NIR)": "fc", "NIR": "nir", "NDCI 전체": "ndci"}
SHAPES = ["■", "●", "▭"]          # 네모붓 / 원붓 / 영역드래그
GRIDS = ["끔", "4", "8", "16"]


# ────────────────────────── 색 / 영상 ──────────────────────────
def _jet(n=256):
    x = np.linspace(0, 1, n)
    r = np.clip(1.5 - np.abs(4 * x - 3), 0, 1)
    g = np.clip(1.5 - np.abs(4 * x - 2), 0, 1)
    b = np.clip(1.5 - np.abs(4 * x - 1), 0, 1)
    return (np.stack([r, g, b], 1) * 255).astype(np.uint8)


JET = _jet()


def _st(a):
    v = a[np.isfinite(a)]
    if v.size == 0:
        return np.zeros(a.shape, np.uint8)
    p1, p2 = np.percentile(v, [2, 98])
    return (np.clip(np.nan_to_num((a - p1) / max(p2 - p1, 1e-9)), 0, 1) * 255).astype(np.uint8)


def _natural(bands, gamma=0.8):
    """자연색: 세 밴드를 공통 스케일로 편다 (따로 펴면 색이 뒤틀린다)."""
    s = np.stack(bands, -1).astype(np.float32)
    v = s[np.isfinite(s)]
    p1, p2 = (np.percentile(v, [2, 98]) if v.size else (0.0, 1.0))
    t = np.clip(np.nan_to_num((s - p1) / max(p2 - p1, 1e-9)), 0, 1) ** gamma
    return (t * 255).astype(np.uint8)


def _blur(a, k):
    """NaN 무시 박스 평균. **표시 전용** — 저장되는 label 은 원본 그대로다."""
    if k <= 1:
        return a
    m = np.isfinite(a)
    x = np.where(m, a, 0.0).astype(np.float64)
    cs = np.pad(np.cumsum(np.cumsum(x, 0), 1), ((1, 0), (1, 0)))
    cn = np.pad(np.cumsum(np.cumsum(m.astype(np.float64), 0), 1), ((1, 0), (1, 0)))
    H, W = a.shape
    r = k // 2
    y0 = np.clip(np.arange(H) - r, 0, H); y1 = np.clip(np.arange(H) + r + 1, 0, H)
    x0 = np.clip(np.arange(W) - r, 0, W); x1 = np.clip(np.arange(W) + r + 1, 0, W)

    def win(c):
        return c[np.ix_(y1, x1)] - c[np.ix_(y0, x1)] - c[np.ix_(y1, x0)] + c[np.ix_(y0, x0)]

    s, n = win(cs), win(cn)
    return np.where(n > 0, s / np.maximum(n, 1e-9), np.nan).astype(np.float32)


# ────────────────────────── 캡처 ──────────────────────────
class Capture:
    def __init__(self, stem):
        self.stem = stem
        self.x = np.load(stem + "_x.npy").astype(np.float32)
        self.draft = np.load(stem + "_draft.npy").astype(np.float32)
        self.valid = np.load(stem + "_valid.npy")
        self.H, self.W = self.draft.shape

        lp, ep = stem + "_label.npy", stem + "_edit.npy"
        if os.path.exists(lp) and os.path.exists(ep):
            self.label = np.load(lp).astype(np.float32)
            self.edit = np.load(ep).astype(np.uint8)
            self.saved = True
        else:
            self.label = self.draft.copy()
            self.edit = np.zeros((self.H, self.W), np.uint8)
            self.saved = False
        self.dirty = False
        self._c = {}

    def drop(self):
        for k in [k for k in self._c if k[0] in ("label", "tint")]:
            del self._c[k]

    def rgb(self, kind):
        key = ("rgb", kind)
        if key in self._c:
            return self._c[key]
        B, G, R, RE, NIR = self.x
        if kind == "fc":
            img = _natural([NIR, R, G])
        elif kind == "nir":
            g = _st(NIR)
            img = np.stack([g, g, g], -1)
        elif kind == "ndci":
            d = RE.astype(np.float64) + R
            nd = np.divide(RE - R, d, out=np.zeros_like(d), where=np.abs(d) > 1e-9)
            img = JET[np.clip((nd + 0.4) * 255, 0, 255).astype(np.uint8)]
        else:
            img = _natural([R, G, B])
        self._c[key] = img
        return img

    def heat(self, kind, vmin, vmax, sm, alpha):
        key = (kind, vmin, vmax, sm, alpha)
        if key in self._c:
            return self._c[key]
        a = self.draft if kind == "draft" else self.label
        a = _blur(a, sm) if sm > 1 else a
        t = np.clip((np.nan_to_num(a) - vmin) / max(vmax - vmin, 1e-9), 0, 1)
        rgba = np.zeros((self.H, self.W, 4), np.uint8)
        rgba[..., :3] = JET[(t * 255).astype(np.uint8)]
        rgba[..., 3] = np.where(np.isfinite(a), alpha, 0)
        self._c[key] = rgba
        return rgba

    def tint(self):
        """내가 편집한 자리를 색으로 (히트맵 위에 덧칠)."""
        if ("tint", 0) in self._c:
            return self._c[("tint", 0)]
        rgba = np.zeros((self.H, self.W, 4), np.uint8)
        for code, col in TINT.items():
            m = self.edit == code
            if m.any():
                rgba[m, 0], rgba[m, 1], rgba[m, 2] = col
                rgba[m, 3] = 105
        self._c[("tint", 0)] = rgba
        return rgba

    def dim(self):
        """정합 가장자리 등 valid=False 영역을 어둡게 죽인다. **붓이 안 닿는 곳**이다."""
        if ("dim", 0) in self._c:
            return self._c[("dim", 0)]
        rgba = np.zeros((self.H, self.W, 4), np.uint8)
        rgba[..., 3] = np.where(self.valid, 0, 190)
        self._c[("dim", 0)] = rgba
        return rgba

    def counts(self):
        return {c: int((self.edit == c).sum()) for c in (1, 2, 3)}

    def save(self):
        np.save(self.stem + "_label.npy", self.label.astype(np.float32))
        np.save(self.stem + "_edit.npy", self.edit.astype(np.uint8))
        self.dirty, self.saved = False, True


# ────────────────────────── 앱 ──────────────────────────
class App:
    def __init__(self, root, data_dir):
        self.root = root
        self.stems = sorted(p[: -len("_x.npy")]
                            for p in glob.glob(os.path.join(data_dir, "IMG_*_x.npy")))
        if not self.stems:
            tk.messagebox.showerror("오류", f"캡처가 없다:\n{data_dir}")
            root.destroy()
            return
        self.date = os.path.basename(os.path.normpath(data_dir))

        mp = os.path.join(data_dir, "_meta.json")
        meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
        br = meta.get("brush", {})
        self.offsets = br.get("offsets", [0.05, 0.10, 0.15])
        self.base_level = br.get("base_level", 0.0)
        self.scum_level = br.get("scum_level", 0.30)
        self.vmin = round(br.get("vmin", -0.2), 3)
        self.vmax = round(br.get("vmax", 0.3), 3)

        self.i = 0
        self.brush = "erase"
        self.shape = 0            # 0=■ 1=● 2=▭
        self.grid = 1
        self.radius = 16
        self.scale, self.cx, self.cy = 1.0, 0.5, 0.5
        self.peek = self.panning = False
        self._snap = None
        self._mx = self._my = self._mcv = None
        self._rect = None
        self.undo = []
        self.cap = None

        self._build()
        self._load(0)

    # ═══════════════ UI ═══════════════
    def _build(self):
        r = self.root
        r.title("녹조 라벨링")
        r.configure(bg=BG)

        # ── 네비게이션 바 ──
        nav = tk.Frame(r, bg=CARD, height=56)
        nav.pack(fill="x")
        nav.pack_propagate(False)

        lft = tk.Frame(nav, bg=CARD)
        lft.pack(side="left", padx=16)
        self.l_name = tk.Label(lft, text="", bg=CARD, fg=TXT, font=F_XL, anchor="w")
        self.l_name.pack(anchor="w")
        self.l_sub = tk.Label(lft, text="", bg=CARD, fg=TXT2, font=F_S, anchor="w")
        self.l_sub.pack(anchor="w")

        ui.Pill(nav, "◀", BLUE, self.prev, w=40, h=32).pack(side="left", padx=(14, 3), pady=12)
        ui.Pill(nav, "▶", BLUE, self.next, w=40, h=32).pack(side="left", padx=3)

        rgt = tk.Frame(nav, bg=CARD)
        rgt.pack(side="right", padx=16)
        self.b_save = ui.Pill(rgt, "저장  ⌘S", BLUE, self.save, w=92, h=32)
        self.b_save.pack(side="right", padx=4)
        ui.Pill(rgt, "되돌리기  ⌘Z", GRAY, self.do_undo, w=104, h=32).pack(side="right", padx=4)
        self.l_prog = tk.Label(rgt, text="", bg=CARD, fg=TEAL, font=F_B)
        self.l_prog.pack(side="right", padx=14)

        # ── 뷰어 ──
        vw = tk.Frame(r, bg=BG)
        vw.pack(fill="both", expand=True, padx=10, pady=(8, 0))

        self.c1, self.v_l = self._pane(vw, "수식 초안", left=True)
        self.c2, self.v_r = self._pane(vw, "내 라벨", left=False)

        # ── 하단 컨트롤 ──
        ctl = tk.Frame(r, bg=CARD)
        ctl.pack(fill="x", padx=10, pady=8)

        # 1행: 도구 · 격자 · 슬라이더
        row1 = tk.Frame(ctl, bg=CARD)
        row1.pack(fill="x", padx=14, pady=(10, 4))

        self._cap_label(row1, "도구")
        self.seg_shape = ui.Segmented(row1, SHAPES, self._on_shape, sel=0, w_each=42)
        self.seg_shape.pack(side="left", padx=(0, 4))
        tk.Label(row1, text="네모 / 원 / 영역드래그", bg=CARD, fg=TXT3, font=F_S).pack(side="left")

        self._cap_label(row1, "격자", pad=(22, 6))
        self.seg_grid = ui.Segmented(row1, GRIDS, self._on_grid, sel=0, w_each=40)
        self.seg_grid.pack(side="left")

        sl = tk.Frame(row1, bg=CARD)
        sl.pack(side="right")
        self.s_vmax = self._sl(sl, "색 상한 (녹조)", 0.04, 0.40, self.vmax, YELLOW, "{:.2f}",
                               step=0.01)
        self.s_alpha = self._sl(sl, "히트맵 진하기", 0, 255, 140, PINK, "{:.0f}")
        self.s_off = self._sl(sl, "올리는 양", 0.0, 0.4, self.offsets[0], GREEN, "+{:.3f}",
                              step=0.005)
        self.s_rad = self._sl(sl, "붓 크기", 1, 80, 16, BLUE, "{:.0f} px")

        # 2행: 판정 붓
        row2 = tk.Frame(ctl, bg=CARD)
        row2.pack(fill="x", padx=14, pady=(2, 10))
        self.btn = {}
        self._group(row2, "녹조가 아니다", RED, NEG)
        self._group(row2, "녹조다 · 얼마나 진한가", GREEN, POS)
        self._group(row2, "모르겠다", TXT3, UNK)

        # ── 상태 바 ──
        st = tk.Frame(r, bg=BG)
        st.pack(fill="x", padx=14, pady=(0, 4))
        self.l_desc = tk.Label(st, text="", bg=BG, fg=TXT, font=F_B, anchor="w")
        self.l_desc.pack(fill="x")
        self.l_cur = tk.Label(st, text="", bg=BG, fg=TEAL, font=F_MONO, anchor="w")
        self.l_cur.pack(fill="x", pady=(2, 0))
        self.l_stat = tk.Label(st, text="", bg=BG, fg=TXT3, font=F_S, anchor="w")
        self.l_stat.pack(fill="x")

        self._bind()
        self.set_brush("erase")

    def _pane(self, parent, default, left):
        f = tk.Frame(parent, bg=CARD)
        f.pack(side="left", fill="both", expand=True, padx=(0, 5) if left else (5, 0))
        hd = tk.Frame(f, bg=CARD, height=38)
        hd.pack(fill="x")
        hd.pack_propagate(False)
        tk.Label(hd, text="BEFORE" if left else "AFTER", bg=CARD,
                 fg=TXT3 if left else TEAL, font=F_S).pack(side="left", padx=(14, 8))

        dd = ui.Dropdown(hd, list(VIEWS), default, lambda _o: self.draw(), w=120, h=28, bg=CARD)
        dd.pack(side="left", pady=5)

        if not left:
            self.sw_tint = ui.Switch(hd, True, lambda v: self.draw(), bg=CARD)
            self.sw_tint.pack(side="right", padx=(6, 14), pady=6)
            tk.Label(hd, text="편집한 곳", bg=CARD, fg=TXT2, font=F_S).pack(side="right")
            ui.Pill(hd, "전체보기  F", GRAY, self.fit, w=86, h=26, bg=CARD
                    ).pack(side="right", padx=10, pady=6)
            self.cbar = ui.ColorBar(hd, JET, self.vmin, self.vmax, w=150, h=30, bg=CARD)
            self.cbar.pack(side="right", padx=6)

        cv = tk.Canvas(f, bg="#0A0A0C", highlightthickness=0, cursor="none")
        cv.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        return cv, dd

    def _cap_label(self, parent, text, pad=(0, 6)):
        tk.Label(parent, text=text, bg=CARD, fg=TXT2, font=F_B).pack(side="left", padx=pad)

    def _sl(self, parent, name, lo, hi, val, color, fmt, step=None):
        f = tk.Frame(parent, bg=CARD)
        f.pack(side="right", padx=8)
        tk.Label(f, text=name, bg=CARD, fg=TXT2, font=F_S).pack()
        s = ui.Slider(f, lo, hi, val, self._on_slide, w=126, h=32, step=step, fmt=fmt,
                      accent=color, bg=CARD)
        s.pack()
        return s

    def _group(self, parent, title, color, keys):
        f = tk.Frame(parent, bg=CARD2)
        f.pack(side="left", padx=(0, 10), ipady=2)
        tk.Label(f, text=title, bg=CARD2, fg=color, font=F_S).pack(anchor="w", padx=10, pady=(4, 0))
        row = tk.Frame(f, bg=CARD2)
        row.pack(padx=6, pady=(2, 6))
        for k in keys:
            acc, text, col, _ = BRUSHES[k]
            b = ui.Pill(row, f"{text}  {acc}", col, lambda kk=k: self.set_brush(kk),
                        h=30, bg=CARD2)
            b.pack(side="left", padx=3)
            self.btn[k] = b

    def _bind(self):
        for c in (self.c1, self.c2):
            c.bind("<MouseWheel>", self.on_wheel)
            c.bind("<ButtonPress-1>", self.on_press)
            c.bind("<B1-Motion>", self.on_drag)
            c.bind("<ButtonRelease-1>", self.on_release)
            c.bind("<ButtonPress-2>", self.on_pan_start)
            c.bind("<B2-Motion>", self.on_pan)
            c.bind("<Motion>", self.on_move)
            c.bind("<Leave>", self.on_leave)
            c.bind("<Configure>", lambda e: self.draw())
        r = self.root
        r.bind("<Left>", lambda e: self.prev())
        r.bind("<Right>", lambda e: self.next())
        r.bind("<Control-s>", lambda e: self.save())
        r.bind("<Control-z>", lambda e: self.do_undo())
        r.bind("<KeyPress-backslash>", lambda e: self._set_peek(True))
        r.bind("<KeyRelease-backslash>", lambda e: self._set_peek(False))
        r.bind("<bracketleft>", lambda e: self.s_rad.set(self.s_rad.get() - 4) or self._on_slide(0))
        r.bind("<bracketright>", lambda e: self.s_rad.set(self.s_rad.get() + 4) or self._on_slide(0))
        r.bind("f", lambda e: self.fit())
        for k, (acc, *_x) in BRUSHES.items():
            r.bind(acc.lower(), lambda e, kk=k: self.set_brush(kk))
        r.protocol("WM_DELETE_WINDOW", self.quit)

    # ═══════════════ 상태 ═══════════════
    def _on_shape(self, _o, i):
        self.shape = i
        self._status()

    def _on_grid(self, o, _i):
        self.grid = 1 if o == "끔" else int(o)
        self._status()

    def _on_slide(self, _v=None):
        self.radius = int(self.s_rad.get())
        if hasattr(self, "cbar"):
            self.cbar.set_range(self.vmin, round(float(self.s_vmax.get()), 3))
        self.draw()

    def _set_peek(self, on):
        if self.peek != on:
            self.peek = on
            self.draw()

    def set_brush(self, k):
        self.brush = k
        for kk, b in self.btn.items():
            b.set_selected(kk == k)
        if k in ("off1", "off2", "off3"):
            self.s_off.set(self.offsets[int(k[-1]) - 1])
        _acc, text, col, desc = BRUSHES[k]
        self.l_desc.config(text=f"{text}   —   {desc}", fg=col)
        self._status()

    def fit(self):
        self.scale, self.cx, self.cy = 1.0, 0.5, 0.5
        self.draw()

    def _load(self, i):
        self.i = i % len(self.stems)
        self.cap = Capture(self.stems[self.i])
        self.undo.clear()
        self.fit()

    def prev(self):
        self._autosave()
        self._load(self.i - 1)

    def next(self):
        self._autosave()
        self._load(self.i + 1)

    def _autosave(self):
        if self.cap and self.cap.dirty:
            self.cap.save()

    def save(self):
        if self.cap:
            self.cap.save()
            self._status()

    def quit(self):
        from tkinter import messagebox
        if self.cap and self.cap.dirty:
            a = messagebox.askyesnocancel("저장", "저장하지 않은 편집이 있다. 저장할까?")
            if a is None:
                return
            if a:
                self.cap.save()
        self.root.destroy()

    # ═══════════════ 좌표 ═══════════════
    def _view(self, cv):
        cw, ch = max(cv.winfo_width(), 10), max(cv.winfo_height(), 10)
        H, W = self.cap.H, self.cap.W
        z = min(cw / W, ch / H) * self.scale
        return z, self.cx * W - cw / z / 2, self.cy * H - ch / z / 2, cw, ch

    def to_img(self, cv, sx, sy):
        z, left, top, _, _ = self._view(cv)
        return int(left + sx / z), int(top + sy / z)

    def to_scr(self, cv, ix, iy):
        z, left, top, _, _ = self._view(cv)
        return (ix - left) * z, (iy - top) * z

    # ═══════════════ 그리기 ═══════════════
    def draw(self):
        if not self.cap:
            return
        self._one(self.c1, VIEWS[self.v_l.get()], False)
        self._one(self.c2, VIEWS[self.v_r.get()], True)
        self._status()

    def _one(self, cv, kind, is_right):
        cap = self.cap
        z, left, top, cw, ch = self._view(cv)
        H, W = cap.H, cap.W
        sx0, sy0 = max(int(np.floor(left)), 0), max(int(np.floor(top)), 0)
        sx1 = min(int(np.ceil(left + cw / z)) + 1, W)
        sy1 = min(int(np.ceil(top + ch / z)) + 1, H)
        cv.delete("all")
        if sx1 <= sx0 or sy1 <= sy0:
            return
        sl = (slice(sy0, sy1), slice(sx0, sx1))

        if kind in ("draft", "label"):
            im = Image.fromarray(cap.rgb("rgb")[sl]).convert("RGBA")
            if not self.peek:
                al = int(self.s_alpha.get())
                vmax = round(float(self.s_vmax.get()), 3)
                if al > 0:
                    im = Image.alpha_composite(
                        im, Image.fromarray(cap.heat(kind, self.vmin, vmax, 1, al)[sl]))
                if is_right and self.sw_tint.get():
                    im = Image.alpha_composite(im, Image.fromarray(cap.tint()[sl]))
        else:
            im = Image.fromarray(cap.rgb(kind)[sl]).convert("RGBA")

        im = Image.alpha_composite(im, Image.fromarray(cap.dim()[sl]))   # 신뢰불가 = 어둡게

        ow, oh = max(1, int((sx1 - sx0) * z)), max(1, int((sy1 - sy0) * z))
        im = im.resize((ow, oh), Image.NEAREST if z >= 1.5 else Image.BILINEAR)
        cv._img = ImageTk.PhotoImage(im)
        cv.create_image(int((sx0 - left) * z), int((sy0 - top) * z), anchor="nw", image=cv._img)

        # 격자 — 셀이 화면에서 12px 이상일 때만 (안 그러면 화면이 선으로 덮인다)
        if self.grid > 1 and z * self.grid >= 12:
            g = self.grid
            for gx in range(sx0 - sx0 % g, sx1 + g, g):
                x = (gx - left) * z
                cv.create_line(x, 0, x, ch, fill="#8E8E93", stipple="gray12")
            for gy in range(sy0 - sy0 % g, sy1 + g, g):
                y = (gy - top) * z
                cv.create_line(0, y, cw, y, fill="#8E8E93", stipple="gray12")

        # 커서 / 영역 미리보기
        col = BRUSHES[self.brush][2]
        if self._rect and cv is self._mcv:
            (ax, ay), (bx, by) = self._rect
            t, b, l, r = self._snap_rect(ay, by, ax, bx)
            x0, y0 = self.to_scr(cv, l, t)
            x1, y1 = self.to_scr(cv, r, b)
            cv.create_rectangle(x0, y0, x1, y1, outline=col, width=2, dash=(4, 3))
        elif self._mx is not None and cv is self._mcv and self.shape < 2:
            rr = self.radius * z
            if self.shape == 0:
                cv.create_rectangle(self._mx - rr, self._my - rr, self._mx + rr, self._my + rr,
                                    outline=col, width=2)
            else:
                cv.create_oval(self._mx - rr, self._my - rr, self._mx + rr, self._my + rr,
                               outline=col, width=2)

    def _status(self):
        cap = self.cap
        if not cap:
            return
        c = cap.counts()
        done = sum(1 for s in self.stems if os.path.exists(s + "_label.npy"))
        self.l_name.config(text=os.path.basename(cap.stem))
        mark = "● 저장 안 됨" if cap.dirty else ("저장됨" if cap.saved else "새 라벨")
        self.l_sub.config(text=f"{self.date}   ·   {self.i+1} / {len(self.stems)}   ·   {mark}",
                          fg=ORANGE if cap.dirty else TXT2)
        self.l_prog.config(text=f"완료 {done} / {len(self.stems)}")
        gtxt = f"격자 {self.grid}px" if self.grid > 1 else "격자 없음"
        self.l_stat.config(
            text=f"지움 {c[1]:,}   진하기 {c[2]:,}   판단불가 {c[3]:,}       "
                 f"{SHAPES[self.shape]} {self.radius}px · {gtxt} · 확대 {self.scale:.1f}× · "
                 f"되돌리기 {len(self.undo)}       "
                 f"스컴 {self.scum_level:+.3f} · 색범위 [{self.vmin:+.2f} ~ "
                 f"{float(self.s_vmax.get()):+.2f}]  (0=맑은물, 상한=짙은녹조)")

    def _cur_text(self, ix, iy):
        cap = self.cap
        if not (0 <= ix < cap.W and 0 <= iy < cap.H):
            return ""
        d, l, e = cap.draft[iy, ix], cap.label[iy, ix], int(cap.edit[iy, ix])
        ds = "녹조 아님" if not np.isfinite(d) else f"{d:+.3f}"
        ls = "녹조 아님" if not np.isfinite(l) else f"{l:+.3f}"
        tag = {0: "", 1: "   ← 지움", 2: "   ← 진하기 조정", 3: "   ← 판단 불가"}[e]
        v = "" if cap.valid[iy, ix] else "   ⚠ 신뢰불가 (붓이 안 닿음)"
        return f"({ix:4d}, {iy:4d})    초안 {ds:>10s}  →  내 라벨 {ls:>10s}{tag}{v}"

    # ═══════════════ 마우스 ═══════════════
    def on_move(self, e):
        self._mx, self._my, self._mcv = e.x, e.y, e.widget
        ix, iy = self.to_img(e.widget, e.x, e.y)
        self.l_cur.config(text=self._cur_text(ix, iy))
        self.draw()

    def on_leave(self, e):
        self._mx = self._my = None
        self.l_cur.config(text="")
        self.draw()

    def on_wheel(self, e):
        z, left, top, _, _ = self._view(e.widget)
        ix, iy = left + e.x / z, top + e.y / z
        self.scale = float(np.clip(self.scale * (1.25 if e.delta > 0 else 0.8), 1.0, 60.0))
        z2, _, _, cw, ch = self._view(e.widget)
        self.cx = float(np.clip((ix - (e.x - cw / 2) / z2) / self.cap.W, 0, 1))
        self.cy = float(np.clip((iy - (e.y - ch / 2) / z2) / self.cap.H, 0, 1))
        self.draw()

    def on_pan_start(self, e):
        self._pan = (e.x, e.y, self.cx, self.cy)

    def on_pan(self, e):
        if not hasattr(self, "_pan"):
            return
        z, *_ = self._view(e.widget)
        x0, y0, cx0, cy0 = self._pan
        self.cx = float(np.clip(cx0 - (e.x - x0) / z / self.cap.W, 0, 1))
        self.cy = float(np.clip(cy0 - (e.y - y0) / z / self.cap.H, 0, 1))
        self.draw()

    def on_press(self, e):
        if e.state & 0x000C:                     # Ctrl/Alt = 이동
            self.on_pan_start(e)
            self.panning = True
            return
        self.panning = False
        self._mcv = e.widget
        self._snap = (self.cap.label.copy(), self.cap.edit.copy())
        ix, iy = self.to_img(e.widget, e.x, e.y)
        if self.shape == 2:                      # ▭ 영역 드래그
            self._rect = [(ix, iy), (ix, iy)]
        else:
            self.paint(ix, iy)
        self.draw()

    def on_drag(self, e):
        if self.panning:
            self.on_pan(e)
            return
        self._mx, self._my, self._mcv = e.x, e.y, e.widget
        ix, iy = self.to_img(e.widget, e.x, e.y)
        if self.shape == 2 and self._rect:
            self._rect[1] = (ix, iy)
        else:
            self.paint(ix, iy)
        self.l_cur.config(text=self._cur_text(ix, iy))
        self.draw()

    def on_release(self, e):
        if self.panning:
            self.panning = False
            self._snap = None
            return
        if self.shape == 2 and self._rect:       # ▭ 놓는 순간 채운다
            (ax, ay), (bx, by) = self._rect
            self._rect = None
            self.fill_rect(*self._snap_rect(ay, by, ax, bx))
            self.draw()
        self._commit_undo()

    def _commit_undo(self):
        if self._snap is None:
            return
        lab0, ed0 = self._snap
        self._snap = None
        ch = (self.cap.edit != ed0) | \
             (np.isfinite(self.cap.label) != np.isfinite(lab0)) | \
             (np.nan_to_num(self.cap.label) != np.nan_to_num(lab0))
        if not ch.any():
            return
        ys, xs = np.nonzero(ch)
        t, b, l, r = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        self.undo.append((t, b, l, r, lab0[t:b, l:r].copy(), ed0[t:b, l:r].copy()))
        if len(self.undo) > 40:
            self.undo.pop(0)
        self.cap.dirty = True
        self._status()

    def do_undo(self):
        if not self.undo:
            return
        t, b, l, r, lab, ed = self.undo.pop()
        self.cap.label[t:b, l:r] = lab
        self.cap.edit[t:b, l:r] = ed
        self.cap.dirty = True
        self.cap.drop()
        self.draw()

    # ═══════════════ 붓 ═══════════════
    def _snap_rect(self, y0, y1, x0, x1):
        t, b = min(y0, y1), max(y0, y1) + 1
        l, r = min(x0, x1), max(x0, x1) + 1
        g = self.grid
        if g > 1:                                # 격자에 맞춘다
            t, l = (t // g) * g, (l // g) * g
            b, r = -(-b // g) * g, -(-r // g) * g
        H, W = self.cap.H, self.cap.W
        return max(t, 0), min(b, H), max(l, 0), min(r, W)

    def _disk(self, ix, iy):
        """붓 모양 마스크. 격자가 켜져 있으면 **셀 단위로** 칠한다 (그물망)."""
        cap = self.cap
        r, g = self.radius, self.grid
        t, b = max(0, iy - r), min(cap.H, iy + r + 1)
        l, rr = max(0, ix - r), min(cap.W, ix + r + 1)
        if g > 1:
            t, l = (t // g) * g, (l // g) * g
            b, rr = min(-(-b // g) * g, cap.H), min(-(-rr // g) * g, cap.W)
        if t >= b or l >= rr:
            return None
        ys = np.arange(t, b)[:, None]
        xs = np.arange(l, rr)[None, :]
        if g > 1:                                # 셀 중심이 붓 안이면 셀 전체
            ys = (ys // g) * g + g // 2
            xs = (xs // g) * g + g // 2
        dy, dx = ys - iy, xs - ix
        m = (np.abs(dy) <= r) & (np.abs(dx) <= r) if self.shape == 0 \
            else (dy * dy + dx * dx) <= r * r
        return t, b, l, rr, m

    def paint(self, ix, iy):
        d = self._disk(ix, iy)
        if d is None:
            return
        t, b, l, r, m = d
        self._apply(t, b, l, r, m)

    def fill_rect(self, t, b, l, r):
        if t >= b or l >= r:
            return
        self._apply(t, b, l, r, np.ones((b - t, r - l), bool))

    def _apply(self, t, b, l, r, m):
        cap = self.cap
        m = m & cap.valid[t:b, l:r]              # 신뢰불가 픽셀은 안 건드린다
        if not m.any():
            return
        lab, ed, dr = cap.label[t:b, l:r], cap.edit[t:b, l:r], cap.draft[t:b, l:r]
        k = self.brush

        if k == "erase":                          # 녹조 아님 → 지운다
            lab[m] = np.nan
            ed[m] = EDIT_ERASED
        elif k == "reset":                        # 초안 그대로
            lab[m] = dr[m]
            ed[m] = EDIT_NONE
        elif k in ("off1", "off2", "off3"):       # 진하기 올리기 — '더하기'
            off = float(self.s_off.get())
            base = np.where(np.isfinite(dr), dr, self.base_level)
            lab[m] = (base + off)[m]
            ed[m] = EDIT_RESTORED
        elif k == "scum":                         # 스컴 = 상한 고정 (광학적으로 포화)
            lab[m] = self.scum_level
            ed[m] = EDIT_RESTORED
        elif k == "ignore":                       # 판단 불가 → 학습·평가에서 제외
            ed[m] = EDIT_IGNORE
        cap.dirty = True
        cap.drop()


# ────────────────────────── 촬영일 고르기 ──────────────────────────
# K-water greenalgae.tif 로 잰 촬영일별 녹조 강도 (DATA.md ⑨).
# 녹조가 실제로 있어야 사람이 고칠 게 있다.
ALGAE = {
    "20220920": (37.8, "★ 심함"), "20220916": (36.3, "★ 심함"), "20220831": (26.3, "보통"),
    "20221013": (12.0, "보통"), "20221011": (11.3, "보통"), "20221015": (10.1, "보통"),
    "20221019": (8.9, "약함"), "20221005": (5.7, "약함"), "20220819": (2.0, "약함"),
    "20221021": (0.7, "없음"), "20220812": (0.3, "없음"), "20221017": (0.1, "없음"),
}


def scan_dates(root_dir):
    out = []
    for d in sorted(glob.glob(os.path.join(root_dir, "*"))):
        if not os.path.isdir(d):
            continue
        n = len(glob.glob(os.path.join(d, "IMG_*_x.npy")))
        if not n:
            continue
        done = len(glob.glob(os.path.join(d, "IMG_*_label.npy")))
        out.append((os.path.basename(d), d, n, done))
    return out


class Picker:
    """촬영일 선택 화면. 녹조 강한 날짜부터 라벨링하도록 유도한다."""

    def __init__(self, root, dates, on_pick):
        self.root, self.on_pick = root, on_pick
        root.title("녹조 라벨링 — 촬영일 선택")
        root.configure(bg=BG)
        root.geometry("560x%d" % (150 + 56 * len(dates)))

        tk.Label(root, text="촬영일 선택", bg=BG, fg=TXT, font=F_XL).pack(anchor="w", padx=24,
                                                                        pady=(20, 2))
        tk.Label(root, text="녹조가 실제로 있는 날짜부터 라벨링하는 게 좋다.",
                 bg=BG, fg=TXT2, font=F_S).pack(anchor="w", padx=24, pady=(0, 14))

        # 녹조 강한 순
        dates = sorted(dates, key=lambda t: -ALGAE.get(t[0], (0, ""))[0])
        for name, path, n, done in dates:
            pct, tag = ALGAE.get(name, (0.0, "?"))
            col = RED if pct >= 25 else (ORANGE if pct >= 8 else (GRAY if pct >= 1 else TXT3))
            card = tk.Frame(root, bg=CARD)
            card.pack(fill="x", padx=18, pady=3)
            L = tk.Frame(card, bg=CARD)
            L.pack(side="left", padx=14, pady=9)
            tk.Label(L, text=name, bg=CARD, fg=TXT, font=F_L).pack(anchor="w")
            tk.Label(L, text=f"{n}캡처   ·   라벨 완료 {done}", bg=CARD,
                     fg=TEAL if done else TXT3, font=F_S).pack(anchor="w")
            tk.Label(card, text=f"녹조 {pct:.1f}%  {tag}", bg=CARD, fg=col,
                     font=F_B).pack(side="left", padx=16)
            ui.Pill(card, "열기", BLUE, lambda p=path: self._go(p), w=70, h=32, bg=CARD
                    ).pack(side="right", padx=14)

    def _go(self, path):
        for w in self.root.winfo_children():
            w.destroy()
        self.root.geometry("1720x980")
        self.root.minsize(1280, 800)
        self.on_pick(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=None, help="촬영일 폴더. 생략하면 고르는 화면이 뜬다")
    ap.add_argument("--root", default="./dataset", help="전처리 출력 루트")
    a = ap.parse_args()

    root = tk.Tk()
    if a.data:
        root.geometry("1720x980")
        root.minsize(1280, 800)
        App(root, a.data)
    else:
        dates = scan_dates(a.root)
        if not dates:
            from tkinter import messagebox
            root.withdraw()
            messagebox.showerror(
                "데이터 없음",
                f"{os.path.abspath(a.root)} 에 전처리된 촬영일이 없다.\n\n"
                f"먼저 전처리를 돌릴 것:\n"
                f"    python greenalgae/learn/preprocess.py 20220920 --stride 4")
            return
        if len(dates) == 1:
            root.geometry("1720x980")
            root.minsize(1280, 800)
            App(root, dates[0][1])
        else:
            Picker(root, dates, lambda p: App(root, p))
    root.mainloop()


if __name__ == "__main__":
    main()
