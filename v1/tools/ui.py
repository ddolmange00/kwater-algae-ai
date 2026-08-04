# -*- coding: utf-8 -*-
"""iOS 느낌의 최소 위젯 킷 (tkinter Canvas 로 직접 그린다).

tkinter 기본 위젯은 촌스럽고 스타일을 못 준다. 필요한 것만 직접 그린다.
    Pill        알약 버튼 (선택 상태 있음)
    Segmented   세그먼트 컨트롤 (iOS 의 그 슬라이딩 선택자)
    Slider      트랙 + 노브
    Switch      iOS 토글 스위치
"""
import tkinter as tk

# ── iOS Dark 팔레트 ──
BG = "#000000"
CARD = "#1C1C1E"
CARD2 = "#2C2C2E"
FILL = "#3A3A3C"
SEP = "#38383A"
TXT = "#FFFFFF"
TXT2 = "#98989F"
TXT3 = "#5E5E63"

BLUE = "#0A84FF"
RED = "#FF453A"
ORANGE = "#FF9F0A"
YELLOW = "#FFD60A"
GREEN = "#32D74B"
PINK = "#FF375F"
TEAL = "#40C8E0"
GRAY = "#8E8E93"

FONT = "Malgun Gothic"
F_S = (FONT, 8)
F_M = (FONT, 9)
F_B = (FONT, 9, "bold")
F_L = (FONT, 13, "bold")
F_XL = (FONT, 16, "bold")
F_MONO = ("Consolas", 10)


def round_rect(cv, x1, y1, x2, y2, r, **kw):
    """둥근 사각형 (polygon + smooth)."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, splinesteps=16, **kw)


class Pill(tk.Canvas):
    """알약 버튼. selected 면 색이 차고, 아니면 테두리만."""

    def __init__(self, parent, text, color=BLUE, command=None, w=None, h=30,
                 fg_on="#FFFFFF", bg=CARD, tip=""):
        self.text, self.color, self.command = text, color, command
        self.tip = tip
        self.fg_on = fg_on
        self.bgc = bg
        self.selected = False
        self.hover = False
        tmp = tk.Label(parent, text=text, font=F_M)
        w = w or (tmp.winfo_reqwidth() + 26)
        tmp.destroy()
        super().__init__(parent, width=w, height=h, bg=bg, highlightthickness=0, cursor="hand2")
        self.w, self.h = w, h
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self._render()

    def _set_hover(self, v):
        self.hover = v
        self._render()

    def _click(self, _):
        if self.command:
            self.command()

    def set_selected(self, v):
        if self.selected != v:
            self.selected = v
            self._render()

    def _render(self):
        self.delete("all")
        r = self.h // 2
        if self.selected:
            round_rect(self, 1, 1, self.w - 1, self.h - 1, r, fill=self.color, outline="")
            fg = self.fg_on
        else:
            bd = self.color if self.hover else SEP
            round_rect(self, 1, 1, self.w - 1, self.h - 1, r,
                       fill=CARD2 if self.hover else self.bgc, outline=bd, width=1)
            fg = self.color if self.hover else TXT2
        self.create_text(self.w / 2, self.h / 2 + 1, text=self.text, fill=fg, font=F_B)


class Segmented(tk.Canvas):
    """iOS 세그먼트 컨트롤."""

    def __init__(self, parent, options, command=None, sel=0, w_each=58, h=30, bg=CARD):
        self.options, self.command = list(options), command
        self.sel = sel
        n = len(self.options)
        super().__init__(parent, width=w_each * n + 6, height=h, bg=bg,
                         highlightthickness=0, cursor="hand2")
        self.w_each, self.h, self.n = w_each, h, n
        self.bind("<Button-1>", self._click)
        self._render()

    def _click(self, e):
        i = int(max(0, min(self.n - 1, (e.x - 3) // self.w_each)))
        self.set(i)
        if self.command:
            self.command(self.options[i], i)

    def set(self, i):
        self.sel = i
        self._render()

    def _render(self):
        self.delete("all")
        W = self.w_each * self.n + 6
        round_rect(self, 0, 0, W, self.h, 9, fill=FILL, outline="")
        x = 3 + self.sel * self.w_each
        round_rect(self, x, 3, x + self.w_each, self.h - 3, 7, fill="#636366", outline="")
        for i, o in enumerate(self.options):
            self.create_text(3 + i * self.w_each + self.w_each / 2, self.h / 2 + 1,
                             text=o, fill=TXT if i == self.sel else TXT2, font=F_B)


class Slider(tk.Canvas):
    """트랙 + 노브. 값은 float."""

    def __init__(self, parent, lo, hi, val, command=None, w=132, h=34, step=None,
                 fmt="{:.0f}", accent=BLUE, bg=CARD):
        self.lo, self.hi, self.val = lo, hi, val
        self.command, self.step, self.fmt, self.accent = command, step, fmt, accent
        super().__init__(parent, width=w, height=h, bg=bg, highlightthickness=0, cursor="hand2")
        self.w, self.h = w, h
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self._render()

    def _drag(self, e):
        t = min(max((e.x - 10) / max(self.w - 20, 1), 0.0), 1.0)
        v = self.lo + t * (self.hi - self.lo)
        if self.step:
            v = round(v / self.step) * self.step
        self.set(v)
        if self.command:
            self.command(self.val)

    def get(self):
        return self.val

    def set(self, v):
        self.val = min(max(v, self.lo), self.hi)
        self._render()

    def _render(self):
        self.delete("all")
        cy = self.h - 12
        t = (self.val - self.lo) / max(self.hi - self.lo, 1e-9)
        x = 10 + t * (self.w - 20)
        round_rect(self, 10, cy - 2, self.w - 10, cy + 2, 2, fill=FILL, outline="")
        if x > 11:
            round_rect(self, 10, cy - 2, x, cy + 2, 2, fill=self.accent, outline="")
        self.create_oval(x - 7, cy - 7, x + 7, cy + 7, fill="#FFFFFF", outline="")
        self.create_text(self.w / 2, 8, text=self.fmt.format(self.val), fill=TXT2, font=F_S)


class Switch(tk.Canvas):
    """iOS 토글."""

    def __init__(self, parent, on=True, command=None, bg=CARD):
        self.on, self.command = on, command
        super().__init__(parent, width=44, height=26, bg=bg, highlightthickness=0, cursor="hand2")
        self.bind("<Button-1>", self._click)
        self._render()

    def _click(self, _):
        self.on = not self.on
        self._render()
        if self.command:
            self.command(self.on)

    def get(self):
        return self.on

    def _render(self):
        self.delete("all")
        round_rect(self, 1, 2, 43, 24, 11, fill=GREEN if self.on else FILL, outline="")
        x = 32 if self.on else 12
        self.create_oval(x - 9, 3, x + 9, 23, fill="#FFFFFF", outline="")


class Dropdown(tk.Canvas):
    """알약 모양 드롭다운 (tk.OptionMenu 는 너무 촌스럽다)."""

    def __init__(self, parent, options, value=None, command=None, w=118, h=30, bg=CARD):
        self.options, self.command = list(options), command
        self.value = value or self.options[0]
        super().__init__(parent, width=w, height=h, bg=bg, highlightthickness=0, cursor="hand2")
        self.w, self.h, self.bgc = w, h, bg
        self.hover = False
        self.menu = tk.Menu(self, tearoff=0, bg=CARD2, fg=TXT, font=F_M,
                            activebackground=BLUE, activeforeground="#FFFFFF",
                            bd=0, relief="flat")
        for o in self.options:
            self.menu.add_command(label=o, command=lambda oo=o: self._pick(oo))
        self.bind("<Button-1>", self._open)
        self.bind("<Enter>", lambda e: self._hov(True))
        self.bind("<Leave>", lambda e: self._hov(False))
        self._render()

    def _hov(self, v):
        self.hover = v
        self._render()

    def _open(self, e):
        self.menu.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self.h)

    def _pick(self, o):
        self.value = o
        self._render()
        if self.command:
            self.command(o)

    def get(self):
        return self.value

    def _render(self):
        self.delete("all")
        round_rect(self, 1, 1, self.w - 1, self.h - 1, 8,
                   fill=FILL if self.hover else CARD2, outline="")
        self.create_text(12, self.h / 2 + 1, text=self.value, fill=TXT, font=F_B, anchor="w")
        x = self.w - 14
        cy = self.h / 2
        self.create_polygon(x - 4, cy - 2, x + 4, cy - 2, x, cy + 3,
                            fill=TXT2, outline="")


class ColorBar(tk.Canvas):
    """지수 컬러바 범례."""

    def __init__(self, parent, lut, vmin, vmax, w=160, h=30, bg=CARD):
        super().__init__(parent, width=w, height=h, bg=bg, highlightthickness=0)
        self.lut, self.w, self.h = lut, w, h
        self.set_range(vmin, vmax)

    def set_range(self, vmin, vmax):
        self.delete("all")
        w, h = self.w, self.h
        self.create_text(0, 5, text="맑은물", fill=TXT3, font=F_S, anchor="nw")
        self.create_text(w, 5, text=f"녹조 {vmax:.2f}", fill=TXT3, font=F_S, anchor="ne")
        n = w - 4
        for i in range(n):
            c = self.lut[int(i / max(n - 1, 1) * 255)]
            self.create_line(2 + i, h - 12, 2 + i, h - 2,
                             fill="#%02x%02x%02x" % (c[0], c[1], c[2]))
