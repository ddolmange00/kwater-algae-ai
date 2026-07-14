# -*- coding: utf-8 -*-
r"""라벨링 앱 — 수식 초안을 사람이 육안으로 고친다 (docs/DESIGN.md §3).

    python tools/label_gui.py --data ./dataset/20221011

입력   IMG_XXXX_x.npy / _draft.npy / _valid.npy      (tools/preprocess.py)
출력   IMG_XXXX_label.npy / _edit.npy                (학습 정답)

사람이 하는 편집 3가지
    ① 지우기   나무·정반사·콘크리트·그림자인데 녹조로 찍혔다      → label=NaN, edit=1
    ② 살리기   육안으로 녹조인데 NDWI 가 지웠다 (스컴)          → label=상한값, edit=2
    ③ 올리기   육안으로 짙은데 초안이 약하게 나왔다              → label=draft+오프셋, edit=2

★ "올리기"는 곱하기가 아니라 **더하기**다. NDCI 는 부호가 있어 곱하면 음수 구간에서 반대로 간다.
  농도가 NDCI 의 지수함수라 `농도 ×k` = `NDCI + ln(k)/a` 가 된다 → 오프셋 더하기.
  원본의 공간 텍스처가 그대로 보존된다.

조작
    휠            커서 위치 확대/축소        가운데드래그 / Space+드래그   이동
    좌드래그       칠하기                    Ctrl+Z                      되돌리기
    ← →          이전/다음 (자동 저장)      Ctrl+S                      저장
    \  (꾹)       오버레이 잠깐 끄기          Tab                        오른쪽 화면 초안↔라벨
    E 1 2 3 S I R  붓 선택                  [ ]                         붓 크기
"""
import argparse
import glob
import json
import os
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk

import numpy as np
from PIL import Image, ImageTk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

EDIT_NONE, EDIT_ERASED, EDIT_RESTORED, EDIT_IGNORE = 0, 1, 2, 3

# 붓: (키, 라벨, 색)
BRUSHES = [
    ("erase", "E", "🧽 지우개", "#e05252"),
    ("off1", "1", "＋1 단계", "#7fc97f"),
    ("off2", "2", "＋2 단계", "#e8c547"),
    ("off3", "3", "＋3 단계", "#e8913a"),
    ("scum", "S", "🔴 스컴", "#d1495b"),
    ("ignore", "I", "⬜ 판단불가", "#9e9e9e"),
    ("reset", "R", "↩ 원복", "#6a9fd8"),
]

VIEWS = ["RGB", "위색(NIR)", "NIR", "NDCI"]
OVERLAYS = ["없음", "초안", "라벨", "편집"]


# ────────────────────────── 색 LUT ──────────────────────────
def _jet_lut(n=256):
    """파랑→청록→초록→노랑→빨강 (K-water 범례와 같은 계열)."""
    x = np.linspace(0, 1, n)
    r = np.clip(1.5 - np.abs(4 * x - 3), 0, 1)
    g = np.clip(1.5 - np.abs(4 * x - 2), 0, 1)
    b = np.clip(1.5 - np.abs(4 * x - 1), 0, 1)
    return (np.stack([r, g, b], 1) * 255).astype(np.uint8)


JET = _jet_lut()
EDIT_COLOR = np.array([[0, 0, 0], [224, 82, 82], [232, 145, 58], [158, 158, 158]], np.uint8)


def _stretch(a, lo=2, hi=98):
    v = a[np.isfinite(a)]
    if v.size == 0:
        return np.zeros(a.shape, np.uint8)
    p1, p2 = np.percentile(v, [lo, hi])
    out = np.clip((a - p1) / max(p2 - p1, 1e-9), 0, 1)
    return (np.nan_to_num(out) * 255).astype(np.uint8)


def _natural(bands, gamma=0.8):
    """자연색: 세 밴드를 **공통 스케일**로 편다 (밴드별로 따로 펴면 색이 뒤틀린다)."""
    s = np.stack(bands, -1).astype(np.float32)
    v = s[np.isfinite(s)]
    p1, p2 = (np.percentile(v, [2, 98]) if v.size else (0.0, 1.0))
    t = np.clip((s - p1) / max(p2 - p1, 1e-9), 0, 1) ** gamma
    return (np.nan_to_num(t) * 255).astype(np.uint8)


def _boxblur(a, k):
    """NaN 무시 박스 평균 (적분영상). **표시 전용** — 저장되는 label 은 원본 그대로다."""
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
    def __init__(self, stem, meta):
        self.stem = stem
        self.meta = meta
        self.x = np.load(stem + "_x.npy").astype(np.float32)          # (5,H,W)
        self.draft = np.load(stem + "_draft.npy").astype(np.float32)  # (H,W) NaN=물아님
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
        self._base = {}
        self._ovl = {}          # 오버레이 캐시 (평활은 비싸다). 편집하면 라벨 캐시만 버린다.

    def invalidate_label(self):
        for k in [k for k in self._ovl if k[0] in ("라벨", "편집")]:
            del self._ovl[k]

    def overlay(self, kind, vmin, vmax, smooth, alpha):
        key = (kind, smooth, alpha)
        if key in self._ovl:
            return self._ovl[key]
        if kind == "초안":
            r = self.heat_rgba(self.draft, vmin, vmax, smooth, alpha)
        elif kind == "라벨":
            r = self.heat_rgba(self.label, vmin, vmax, smooth, alpha)
        else:
            r = self.edit_rgba()
        self._ovl[key] = r
        return r

    # ── 표시용 베이스 이미지 (캐시) ──
    def base(self, mode):
        if mode in self._base:
            return self._base[mode]
        B, G, R, RE, NIR = self.x
        if mode == "RGB":
            img = _natural([R, G, B])
        elif mode == "위색(NIR)":
            # 식생·스컴이 빨갛게 뜬다. ★ 나무와 스컴을 가르는 화면 — 주변이 물이면 스컴.
            img = _natural([NIR, R, G])
        elif mode == "NIR":
            g = _stretch(NIR)
            img = np.stack([g, g, g], -1)
        else:  # NDCI (물 밖 포함 — 초안이 버린 곳도 보인다. 스컴을 찾을 때 유용)
            d = RE.astype(np.float64) + R
            nd = np.divide(RE - R, d, out=np.zeros_like(d), where=np.abs(d) > 1e-9)
            img = JET[np.clip((nd + 0.4) / 1.0 * 255, 0, 255).astype(np.uint8)]
        self._base[mode] = img
        return img

    def heat_rgba(self, arr, vmin, vmax, smooth=0, alpha=150):
        """지수맵 → RGBA 오버레이. NaN = 투명.

        smooth: **표시 전용** 평활. 수식 초안은 화소 임계값 결과라 점박이 노이즈다
                (docs/DESIGN.md §3). 그대로 보면 눈이 아프고 덩어리가 안 보인다.
                → 볼 때만 부드럽게 한다. **저장되는 label 은 원본 그대로다.**
        """
        a = _boxblur(arr, smooth) if smooth > 1 else arr
        f = np.isfinite(a)
        t = np.clip((np.nan_to_num(a) - vmin) / max(vmax - vmin, 1e-9), 0, 1)
        rgba = np.zeros((self.H, self.W, 4), np.uint8)
        rgba[..., :3] = JET[(t * 255).astype(np.uint8)]
        rgba[..., 3] = np.where(f, alpha, 0)
        return rgba

    def edit_rgba(self):
        rgba = np.zeros((self.H, self.W, 4), np.uint8)
        rgba[..., :3] = EDIT_COLOR[np.clip(self.edit, 0, 3)]
        rgba[..., 3] = np.where(self.edit > 0, 150, 0)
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
        self.dir = data_dir
        self.stems = sorted(p[: -len("_x.npy")] for p in glob.glob(os.path.join(data_dir, "IMG_*_x.npy")))
        if not self.stems:
            messagebox.showerror("오류", f"캡처가 없다:\n{data_dir}\n\n먼저 tools/preprocess.py 를 돌릴 것")
            root.destroy()
            return

        mp = os.path.join(data_dir, "_meta.json")
        self.meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
        br = self.meta.get("brush", {})
        self.offsets = br.get("offsets", [0.05, 0.10, 0.15])
        self.base_level = br.get("base_level", 0.0)
        self.scum_level = br.get("scum_level", 0.30)
        self.vmin = br.get("vmin", -0.2)
        self.vmax = br.get("vmax", 0.3)

        self.i = 0
        self.brush = "erase"
        self.radius = 12
        self.scale = 1.0
        self.cx, self.cy = 0.5, 0.5           # 뷰포트 중심 (0~1)
        self.hide_ovl = False
        self.panning = False
        self._snap = None
        self.undo = []
        self.cap = None

        self._build()
        self._load(0)

    # ── UI ──
    def _build(self):
        self.root.title("녹조 라벨링")
        self.root.configure(bg="#1e1e1e")
        F = ("맑은 고딕", 9)

        top = tk.Frame(self.root, bg="#2b2b2b")
        top.pack(fill="x")
        tk.Button(top, text="◀ 이전", command=self.prev, font=F).pack(side="left", padx=3, pady=4)
        self.lbl_title = tk.Label(top, text="", bg="#2b2b2b", fg="#eee", font=("맑은 고딕", 11, "bold"))
        self.lbl_title.pack(side="left", padx=12)
        tk.Button(top, text="다음 ▶", command=self.next, font=F).pack(side="left", padx=3)
        tk.Button(top, text="💾 저장", command=self.save, font=F).pack(side="left", padx=12)
        self.lbl_prog = tk.Label(top, text="", bg="#2b2b2b", fg="#9cf", font=F)
        self.lbl_prog.pack(side="right", padx=10)

        # 뷰 선택
        vw = tk.Frame(self.root, bg="#2b2b2b")
        vw.pack(fill="x")
        tk.Label(vw, text="왼쪽", bg="#2b2b2b", fg="#aaa", font=F).pack(side="left", padx=(6, 2))
        self.v_left = tk.StringVar(value="RGB")
        ttk.Combobox(vw, textvariable=self.v_left, values=VIEWS, width=10, state="readonly"
                     ).pack(side="left")
        tk.Label(vw, text="   오른쪽", bg="#2b2b2b", fg="#aaa", font=F).pack(side="left", padx=(10, 2))
        self.v_right = tk.StringVar(value="RGB")
        ttk.Combobox(vw, textvariable=self.v_right, values=VIEWS, width=10, state="readonly"
                     ).pack(side="left")
        tk.Label(vw, text="+ 오버레이", bg="#2b2b2b", fg="#aaa", font=F).pack(side="left", padx=(6, 2))
        self.v_ovl = tk.StringVar(value="라벨")
        ttk.Combobox(vw, textvariable=self.v_ovl, values=OVERLAYS, width=8, state="readonly"
                     ).pack(side="left")
        for v in (self.v_left, self.v_right, self.v_ovl):
            v.trace_add("write", lambda *_: self.draw())
        tk.Button(vw, text="전체보기 (F)", command=self.fit, font=F).pack(side="right", padx=6)

        # 캔버스 2개
        mid = tk.Frame(self.root, bg="#1e1e1e")
        mid.pack(fill="both", expand=True)
        self.c1 = tk.Canvas(mid, bg="#111", highlightthickness=0, cursor="none")
        self.c2 = tk.Canvas(mid, bg="#111", highlightthickness=0, cursor="none")
        self.c1.pack(side="left", fill="both", expand=True, padx=(2, 1), pady=2)
        self.c2.pack(side="left", fill="both", expand=True, padx=(1, 2), pady=2)

        # 붓
        bt = tk.Frame(self.root, bg="#2b2b2b")
        bt.pack(fill="x")
        self.bbtn = {}
        for key, acc, text, col in BRUSHES:
            b = tk.Button(bt, text=f"{text} ({acc})", bg=col, fg="#111", relief="flat",
                          font=F, command=lambda k=key: self.set_brush(k))
            b.pack(side="left", padx=2, pady=4)
            self.bbtn[key] = b
        tk.Label(bt, text="  크기", bg="#2b2b2b", fg="#aaa", font=F).pack(side="left")
        self.s_rad = tk.Scale(bt, from_=2, to=80, orient="horizontal", length=110, bg="#2b2b2b",
                              fg="#ddd", highlightthickness=0, showvalue=True,
                              command=lambda v: setattr(self, "radius", int(v)))
        self.s_rad.set(self.radius)
        self.s_rad.pack(side="left")

        tk.Label(bt, text="   오프셋", bg="#2b2b2b", fg="#aaa", font=F).pack(side="left")
        self.s_off = tk.Scale(bt, from_=0.0, to=0.4, resolution=0.005, orient="horizontal",
                              length=150, bg="#2b2b2b", fg="#ddd", highlightthickness=0)
        self.s_off.set(self.offsets[0])
        self.s_off.pack(side="left")

        # 표시 전용 — 수식 초안은 화소 임계값 결과라 점박이다. 볼 때만 부드럽게 한다.
        tk.Label(bt, text="   부드럽게", bg="#2b2b2b", fg="#aaa", font=F).pack(side="left")
        self.s_smooth = tk.Scale(bt, from_=1, to=15, orient="horizontal", length=90, bg="#2b2b2b",
                                 fg="#ddd", highlightthickness=0, command=lambda v: self.draw())
        self.s_smooth.set(5)
        self.s_smooth.pack(side="left")
        tk.Label(bt, text=" 투명도", bg="#2b2b2b", fg="#aaa", font=F).pack(side="left")
        self.s_alpha = tk.Scale(bt, from_=40, to=255, orient="horizontal", length=90, bg="#2b2b2b",
                                fg="#ddd", highlightthickness=0, command=lambda v: self.draw())
        self.s_alpha.set(150)
        self.s_alpha.pack(side="left")

        self.lbl_stat = tk.Label(self.root, text="", bg="#1e1e1e", fg="#bbb", anchor="w", font=F)
        self.lbl_stat.pack(fill="x", padx=6, pady=(0, 3))

        # 이벤트
        for c in (self.c1, self.c2):
            c.bind("<MouseWheel>", self.on_wheel)
            c.bind("<ButtonPress-1>", self.on_press)
            c.bind("<B1-Motion>", self.on_drag)
            c.bind("<ButtonRelease-1>", self.on_release)
            c.bind("<ButtonPress-2>", self.on_pan_start)
            c.bind("<B2-Motion>", self.on_pan)
            c.bind("<Motion>", self.on_move)
            c.bind("<Configure>", lambda e: self.draw())
        r = self.root
        r.bind("<Left>", lambda e: self.prev())
        r.bind("<Right>", lambda e: self.next())
        r.bind("<Control-s>", lambda e: self.save())
        r.bind("<Control-z>", lambda e: self.do_undo())
        r.bind("<Tab>", self.toggle_ovl)
        r.bind("<KeyPress-backslash>", lambda e: self._peek(True))
        r.bind("<KeyRelease-backslash>", lambda e: self._peek(False))
        r.bind("<bracketleft>", lambda e: self._radius(-4))
        r.bind("<bracketright>", lambda e: self._radius(+4))
        r.bind("f", lambda e: self.fit())
        for key, acc, _, _ in BRUSHES:
            r.bind(acc.lower(), lambda e, k=key: self.set_brush(k))
        r.protocol("WM_DELETE_WINDOW", self.quit)
        self.set_brush("erase")

    # ── 상태 ──
    def set_brush(self, k):
        self.brush = k
        for key, b in self.bbtn.items():
            b.config(relief="sunken" if key == k else "flat",
                     bd=3 if key == k else 1)
        if k in ("off1", "off2", "off3"):
            self.s_off.set(self.offsets[int(k[-1]) - 1])

    def _radius(self, d):
        self.radius = int(np.clip(self.radius + d, 2, 80))
        self.s_rad.set(self.radius)

    def _peek(self, on):
        if self.hide_ovl != on:
            self.hide_ovl = on
            self.draw()

    def toggle_ovl(self, *_):
        cur = self.v_ovl.get()
        self.v_ovl.set("초안" if cur == "라벨" else "라벨")
        return "break"

    def fit(self):
        self.scale, self.cx, self.cy = 1.0, 0.5, 0.5
        self.draw()

    # ── 로드/저장/이동 ──
    def _load(self, i):
        self.i = i % len(self.stems)
        self.cap = Capture(self.stems[self.i], self.meta)
        self.undo.clear()
        self.fit()

    def _autosave(self):
        if self.cap and self.cap.dirty:
            self.cap.save()

    def prev(self):
        self._autosave()
        self._load(self.i - 1)

    def next(self):
        self._autosave()
        self._load(self.i + 1)

    def save(self):
        if self.cap:
            self.cap.save()
            self.status()

    def quit(self):
        if self.cap and self.cap.dirty:
            r = messagebox.askyesnocancel("저장", "저장하지 않은 편집이 있다. 저장할까?")
            if r is None:
                return
            if r:
                self.cap.save()
        self.root.destroy()

    # ── 좌표 변환 ──
    def _view(self, canvas):
        cw = max(canvas.winfo_width(), 10)
        ch = max(canvas.winfo_height(), 10)
        H, W = self.cap.H, self.cap.W
        fit = min(cw / W, ch / H)
        z = fit * self.scale                       # 화면px / 이미지px
        vw, vh = cw / z, ch / z                    # 화면에 담기는 이미지 영역 크기
        left = self.cx * W - vw / 2
        top = self.cy * H - vh / 2
        return z, left, top, cw, ch

    def to_img(self, canvas, sx, sy):
        z, left, top, _, _ = self._view(canvas)
        return int(left + sx / z), int(top + sy / z)

    # ── 그리기 ──
    def draw(self):
        if not self.cap:
            return
        for canvas, vv in ((self.c1, self.v_left), (self.c2, self.v_right)):
            self._draw_one(canvas, vv.get(), canvas is self.c2)
        self.status()

    def _draw_one(self, canvas, mode, with_ovl):
        cap = self.cap
        z, left, top, cw, ch = self._view(canvas)
        H, W = cap.H, cap.W

        x0, y0 = int(np.floor(left)), int(np.floor(top))
        x1, y1 = int(np.ceil(left + cw / z)) + 1, int(np.ceil(top + ch / z)) + 1
        sx0, sy0 = max(x0, 0), max(y0, 0)
        sx1, sy1 = min(x1, W), min(y1, H)
        if sx1 <= sx0 or sy1 <= sy0:
            canvas.delete("all")
            return

        base = cap.base(mode)[sy0:sy1, sx0:sx1]
        im = Image.fromarray(base).convert("RGBA")

        ov = self.v_ovl.get()
        if with_ovl and not self.hide_ovl and ov != "없음":
            rgba = cap.overlay(ov, self.vmin, self.vmax,
                               int(self.s_smooth.get()), int(self.s_alpha.get()))
            im = Image.alpha_composite(im, Image.fromarray(rgba[sy0:sy1, sx0:sx1]))

        ow, oh = max(1, int((sx1 - sx0) * z)), max(1, int((sy1 - sy0) * z))
        rs = Image.NEAREST if z >= 1.5 else Image.BILINEAR
        im = im.resize((ow, oh), rs)

        canvas.delete("all")
        px, py = int((sx0 - left) * z), int((sy0 - top) * z)
        canvas._img = ImageTk.PhotoImage(im)
        canvas.create_image(px, py, anchor="nw", image=canvas._img)

        # 붓 커서
        if hasattr(self, "_mx") and canvas is self._mcanvas:
            r = self.radius * z
            canvas.create_oval(self._mx - r, self._my - r, self._mx + r, self._my + r,
                               outline="#fff", width=1)

    def status(self):
        cap = self.cap
        c = cap.counts()
        done = sum(1 for s in self.stems if os.path.exists(s + "_label.npy"))
        name = os.path.basename(cap.stem)
        mark = "●미저장" if cap.dirty else ("저장됨" if cap.saved else "새 라벨")
        self.lbl_title.config(text=f"{name}   [{mark}]")
        self.lbl_prog.config(text=f"라벨 완료 {done}/{len(self.stems)}   ({self.i+1}번째)")
        self.lbl_stat.config(
            text=f"붓 {self.brush}  크기 {self.radius}px  오프셋 +{self.s_off.get():.3f}   |   "
                 f"지운 {c[1]:,}  살림/올림 {c[2]:,}  판단불가 {c[3]:,}   |   "
                 f"스컴값 {self.scum_level:+.3f}  색범위 [{self.vmin:+.2f}, {self.vmax:+.2f}]   |   "
                 f"확대 {self.scale:.1f}×   되돌리기 {len(self.undo)}")

    # ── 마우스 ──
    def on_move(self, e):
        self._mx, self._my, self._mcanvas = e.x, e.y, e.widget
        self.draw()

    def on_wheel(self, e):
        z, left, top, _, _ = self._view(e.widget)
        ix, iy = left + e.x / z, top + e.y / z          # 커서 아래 이미지 좌표 (고정점)
        f = 1.25 if e.delta > 0 else 1 / 1.25
        self.scale = float(np.clip(self.scale * f, 1.0, 40.0))
        z2, _, _, cw, ch = self._view(e.widget)
        # 커서 위치가 그대로 있도록 중심 재계산
        self.cx = (ix - (e.x - cw / 2) / z2) / self.cap.W
        self.cy = (iy - (e.y - ch / 2) / z2) / self.cap.H
        self._clamp()
        self.draw()

    def _clamp(self):
        self.cx = float(np.clip(self.cx, 0.0, 1.0))
        self.cy = float(np.clip(self.cy, 0.0, 1.0))

    def on_pan_start(self, e):
        self._pan = (e.x, e.y, self.cx, self.cy)

    def on_pan(self, e):
        if not hasattr(self, "_pan"):
            return
        z, *_ = self._view(e.widget)
        x0, y0, cx0, cy0 = self._pan
        self.cx = cx0 - (e.x - x0) / z / self.cap.W
        self.cy = cy0 - (e.y - y0) / z / self.cap.H
        self._clamp()
        self.draw()

    def on_press(self, e):
        if e.state & 0x0008 or e.state & 0x0004:      # Alt/Ctrl = 이동
            self.on_pan_start(e)
            self.panning = True
            return
        self.panning = False
        self._snap = (self.cap.label.copy(), self.cap.edit.copy())
        self._bbox = None
        self.on_drag(e)

    def on_drag(self, e):
        if self.panning:
            self.on_pan(e)
            return
        self._mx, self._my, self._mcanvas = e.x, e.y, e.widget
        ix, iy = self.to_img(e.widget, e.x, e.y)
        self.paint(ix, iy)
        self.draw()

    def on_release(self, e):
        if self.panning or self._snap is None:
            self._snap = None
            return
        lab0, ed0 = self._snap
        self._snap = None
        ch = (self.cap.edit != ed0) | (np.isfinite(self.cap.label) != np.isfinite(lab0)) | \
             (np.nan_to_num(self.cap.label) != np.nan_to_num(lab0))
        if not ch.any():
            return
        ys, xs = np.nonzero(ch)
        t, b, l, r = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        self.undo.append((t, b, l, r, lab0[t:b, l:r].copy(), ed0[t:b, l:r].copy()))
        if len(self.undo) > 40:
            self.undo.pop(0)
        self.cap.dirty = True
        self.status()

    def do_undo(self):
        if not self.undo:
            return
        t, b, l, r, lab, ed = self.undo.pop()
        self.cap.label[t:b, l:r] = lab
        self.cap.edit[t:b, l:r] = ed
        self.cap.dirty = True
        self.cap.invalidate_label()
        self.draw()

    # ── 붓 ──
    def paint(self, ix, iy):
        cap = self.cap
        r = self.radius
        t, b = max(0, iy - r), min(cap.H, iy + r + 1)
        l, rr = max(0, ix - r), min(cap.W, ix + r + 1)
        if t >= b or l >= rr:
            return
        yy = np.arange(t, b)[:, None] - iy
        xx = np.arange(l, rr)[None, :] - ix
        disk = (yy * yy + xx * xx) <= r * r
        disk &= cap.valid[t:b, l:rr]              # 신뢰불가 픽셀은 안 건드린다
        if not disk.any():
            return

        lab = cap.label[t:b, l:rr]
        ed = cap.edit[t:b, l:rr]
        dr = cap.draft[t:b, l:rr]
        k = self.brush

        if k == "erase":                          # ① 지우기 — 오인식 제거
            lab[disk] = np.nan
            ed[disk] = EDIT_ERASED
        elif k == "scum":                         # ② 살리기 — 스컴 (포화라 상한 고정값)
            lab[disk] = self.scum_level
            ed[disk] = EDIT_RESTORED
        elif k in ("off1", "off2", "off3"):       # ③ 올리기 — 오프셋 '더하기'
            off = float(self.s_off.get())
            # 초안이 물이면 그 값에, 물이 아니면(수식이 지웠으면) 기준값에 오프셋을 더한다.
            base = np.where(np.isfinite(dr), dr, self.base_level)
            lab[disk] = (base + off)[disk]
            ed[disk] = EDIT_RESTORED
        elif k == "ignore":                       # 판단불가 — 손실·평가에서 제외
            ed[disk] = EDIT_IGNORE
        elif k == "reset":                        # 원복 — 초안 그대로
            lab[disk] = dr[disk]
            ed[disk] = EDIT_NONE
        cap.dirty = True
        cap.invalidate_label()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="tools/preprocess.py 출력 폴더 (촬영일)")
    a = ap.parse_args()
    root = tk.Tk()
    root.geometry("1600x950")
    App(root, a.data)
    root.mainloop()


if __name__ == "__main__":
    main()
