# -*- coding: utf-8 -*-
"""
PPT 초안 툴 — slides.json 편집 → 16:9 미리보기 HTML 재생성.

편집 지점 : 문서/발표/ppt초안/slides.json
산출      : 문서/발표/ppt초안/PPT초안.html   (브라우저 열기 · Ctrl+P → PDF)
실행      : python src/scripts/build_deck_draft.py

디자인    : 공공기관 제출용 — 흰 배경 · NAVY(#16324B) 잉크 · TEAL(#127C86) 액센트
            (기존 기획서 K-water_녹조탐지_기획서_기전기전_팀원_최종.pptx 계열)

레이아웃 (slide["layout"])
  text          불릿만
  table         표 (+불릿)
  image-right   좌 표·불릿 · 우 그림
  image-full    그림 크게 · 하단 불릿
  formula       고정폭 블록 (+불릿)
  formula-image 고정폭 블록 + 우측 그림 (+불릿)
  cards         카드 2~3개 (icon 지정 가능)
  icons         아이콘 카드 그리드
  terms         용어 카드 그리드
  num-list      번호 카드 세로
  banner-cards  배너 + 카드
  stats         큰 숫자
  flow          화살표 흐름
  process       공정 다이어그램 (steps + hl 강조 + drop 주석)
  two-lists     좌/우 목록 (+표)

공통 필드 : bullets · callout · source · note · image · caption · table · formula
타입      : cover · section · content · closing
아이콘    : alert drop cost eco people layers gear chart target flag clock map check x
"""
import os
import re
import json
import html
import base64
import mimetypes

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DRAFT = os.path.join(PROJ, "문서", "기획·발표", "ppt초안")
SPEC = os.path.join(DRAFT, "slides.json")
OUT = os.path.join(DRAFT, "PPT초안.html")

# ── 아이콘 (stroke SVG · 20px) ────────────────────────────────
_I = ('<svg viewBox="0 0 24 24" fill="none" stroke="#127C86" stroke-width="1.9" '
      'stroke-linecap="round" stroke-linejoin="round">%s</svg>')
ICONS = {
    "alert":  _I % '<path d="M12 3 22 20H2Z"/><line x1="12" y1="10" x2="12" y2="14"/>'
                   '<circle cx="12" cy="17" r="0.6" fill="#127C86"/>',
    "drop":   _I % '<path d="M12 3c3.5 4.5 6 7.6 6 10.6a6 6 0 0 1-12 0C6 10.6 8.5 7.5 12 3Z"/>',
    "cost":   _I % '<circle cx="12" cy="12" r="9"/><path d="M8 9l2 6 2-6 2 6 2-6M7.5 12h9"/>',
    "eco":    _I % '<path d="M6 18C6 10 12 5 19 5c0 8-5 13-13 13Z"/><path d="M6 18c2-4 5-7 9-9"/>',
    "people": _I % '<circle cx="9" cy="8" r="3"/><path d="M4 19c0-3 2.2-5 5-5s5 2 5 5"/>'
                   '<circle cx="17" cy="9" r="2.4"/><path d="M15.5 14.6c2.7 0 4.5 1.8 4.5 4.4"/>',
    "layers": _I % '<path d="M12 3 21 8l-9 5-9-5Z"/><path d="M3 12.5 12 17.5l9-5"/>',
    "gear":   _I % '<circle cx="12" cy="12" r="3.4"/><path d="M12 2.8v3M12 18.2v3M2.8 12h3M18.2 '
                   '12h3M5.5 5.5l2.1 2.1M16.4 16.4l2.1 2.1M18.5 5.5l-2.1 2.1M7.6 16.4l-2.1 2.1"/>',
    "chart":  _I % '<path d="M4 20h16"/><rect x="6" y="11" width="3" height="7"/>'
                   '<rect x="11" y="7" width="3" height="11"/><rect x="16" y="13" width="3" height="5"/>',
    "target": _I % '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/>'
                   '<circle cx="12" cy="12" r="0.8" fill="#127C86"/>',
    "flag":   _I % '<path d="M6 21V4"/><path d="M6 4h11l-2.5 3.5L17 11H6"/>',
    "clock":  _I % '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>',
    "map":    _I % '<path d="M12 21s-6.5-5.5-6.5-10a6.5 6.5 0 0 1 13 0c0 4.5-6.5 10-6.5 10Z"/>'
                   '<circle cx="12" cy="11" r="2.3"/>',
    "check":  _I % '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16.5 9"/>',
    "x":      _I % '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
}


def esc(s):
    s = html.escape(str(s))
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return s.replace("\n", "<br>")


def data_uri(img):
    """이미지를 base64 로 내장 — 파일을 어디로 옮겨도 단독으로 열린다."""
    full = os.path.join(PROJ, img)
    if not os.path.exists(full):
        return None
    mime = mimetypes.guess_type(full)[0] or "image/png"
    with open(full, "rb") as f:
        return f"data:{mime};base64,{base64.b64encode(f.read()).decode()}"


def img_tag(s, cls="fig"):
    if not s.get("image"):
        return ""
    uri = data_uri(s["image"])
    miss = "" if uri else " missing"
    cap = f'<figcaption>{esc(s["caption"])}</figcaption>' if s.get("caption") else ""
    return (f'<figure class="{cls}{miss}"><img src="{uri or ""}" alt="">{cap}</figure>')


def bullets(s):
    if not s.get("bullets"):
        return ""
    li = "".join(f"<li>{esc(b)}</li>" for b in s["bullets"])
    return f'<ul class="bul">{li}</ul>'


def table(s):
    t = s.get("table")
    if not t:
        return ""
    th = "".join(f"<th>{esc(h)}</th>" for h in t["head"])
    tr = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>"
                 for row in t["rows"])
    return f'<table class="tb"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>'


def card_html(c):
    ic = f'<span class="ic">{ICONS[c["icon"]]}</span>' if c.get("icon") in ICONS else ""
    return f'<div class="card">{ic}<h4>{esc(c["t"])}</h4><p>{esc(c["b"])}</p></div>'


def cards(s, cls="cards"):
    if not s.get("cards"):
        return ""
    return f'<div class="{cls}">' + "".join(card_html(c) for c in s["cards"]) + "</div>"


def numlist(s):
    it = "".join(
        f'<div class="card num"><span class="badge">{i+1}</span>'
        f'<div><h4>{esc(c["t"])}</h4><p>{esc(c["b"])}</p></div></div>'
        for i, c in enumerate(s.get("cards", [])))
    return f'<div class="numlist">{it}</div>'


def stats(s):
    if not s.get("stats"):
        return ""
    it = "".join(f'<div class="stat"><b>{esc(x["v"])}</b><span>{esc(x["l"])}</span></div>'
                 for x in s["stats"])
    return f'<div class="stats">{it}</div>'


def flow(s):
    if not s.get("flow"):
        return ""
    it = '<span class="arrow">→</span>'.join(f'<span class="step">{esc(x)}</span>'
                                             for x in s["flow"])
    return f'<div class="flow">{it}</div>'


def process(s):
    p = s.get("process")
    if not p:
        return ""
    boxes = []
    for i, st in enumerate(p["steps"]):
        if i:
            boxes.append('<span class="parrow">→</span>')
        hl = " hl" if st.get("hl") else ""
        sub = f'<span class="s">{esc(st["s"])}</span>' if st.get("s") else ""
        boxes.append(f'<div class="pstep{hl}">{esc(st["t"])}{sub}</div>')
    drop = f'<div class="pdrop">▲ {esc(p["drop"])}</div>' if p.get("drop") else ""
    return f'<div class="proc">{"".join(boxes)}</div>{drop}'


def toc(s):
    it = "".join(
        f'<div class="trow"><span class="tno">{esc(x["no"])}</span>'
        f'<div class="ttx"><h4>{esc(x["t"])}</h4><p>{esc(x["b"])}</p></div></div>'
        for x in s.get("toc", []))
    return f'<div class="toc">{it}</div>'


def formula(s):
    if not s.get("formula"):
        return ""
    return f'<pre class="formula">{html.escape(s["formula"])}</pre>'


def twolists(s):
    def col(d, cls):
        li = "".join(f"<li>{esc(x)}</li>" for x in d["items"])
        return f'<div class="col {cls}"><h4>{esc(d["head"])}</h4><ul>{li}</ul></div>'
    return '<div class="twocol">' + col(s["left"], "ok") + col(s["right"], "no") + "</div>"


def summary(s):
    d = s.get("summary")
    if not d:
        return ""
    li = "".join(f"<li>{esc(x)}</li>" for x in d["rows"])
    return f'<div class="summary"><h4>{esc(d["head"])}</h4><ul>{li}</ul></div>'


def banner(s):
    return f'<div class="banner">{esc(s["banner"])}</div>' if s.get("banner") else ""


def callout(s):
    return f'<div class="callout">{esc(s["callout"])}</div>' if s.get("callout") else ""


LAYOUT = {
    "text":          lambda s: bullets(s),
    "toc":           lambda s: toc(s),
    "overview":      lambda s: cards(s, "cards grid2") + flow(s),
    "table":         lambda s: table(s) + bullets(s),
    "image-right":   lambda s: f'<div class="split"><div>{table(s)}{bullets(s)}</div>{img_tag(s)}</div>',
    "image-full":    lambda s: img_tag(s, "fig wide") + bullets(s),
    "formula":       lambda s: formula(s) + bullets(s),
    "formula-image": lambda s: f'<div class="split">{formula(s)}{img_tag(s)}</div>' + bullets(s),
    "cards":         lambda s: cards(s) + bullets(s),
    "icons":         lambda s: cards(s, "cards icons"),
    "terms":         lambda s: cards(s, "cards terms"),
    "num-list":      lambda s: numlist(s),
    "banner-cards":  lambda s: banner(s) + cards(s),
    "stats":         lambda s: stats(s) + img_tag(s, "fig wide") + bullets(s),
    "flow":          lambda s: flow(s) + bullets(s) + summary(s),
    "process":       lambda s: process(s) + formula(s) + bullets(s),
    "two-lists":     lambda s: twolists(s) + table(s),
}


def render(s, meta, no):
    t = s.get("type", "content")
    if t == "cover":
        return f'''<section class="slide cover">
  <div class="topband"></div>
  <div class="inner">
    <p class="ev"><span class="sq"></span>{esc(meta["event"])}</p>
    <h1>{esc(meta["title"])}</h1>
    <p class="sub">{esc(meta["subtitle"])}</p>
    <div class="rule"></div>
    <div class="meta-row">
      <p class="team"><b>{esc(meta["team"])}</b><br>{esc(meta["members"])}<br>{esc(meta["advisor"])}</p>
      <p class="date">{esc(meta["date"])}<br>{esc(meta["occasion"])}</p>
    </div>
  </div>
  <div class="botband"></div></section>'''

    if t == "section":
        return f'''<section class="slide sec">
  <div class="topband"></div>
  <span class="bigno">{esc(s.get("no",""))}</span>
  <div class="inner">
    <p class="kick"><span class="sq"></span>PART {esc(s.get("no",""))} · {esc(s.get("kicker",""))}</p>
    <h2>{esc(s["title"])}</h2>
    <div class="rule"></div>
    <p class="lead">{esc(s.get("lead",""))}</p>
  </div>
  <span class="pg">{no}</span></section>'''

    if t == "closing":
        it = "".join(f'<div class="citem"><span class="badge">{i+1}</span>'
                     f'<div><h4>{esc(x["t"])}</h4><p>{esc(x["b"])}</p></div></div>'
                     for i, x in enumerate(s["items"]))
        return f'''<section class="slide closing">
  <div class="topband"></div>
  <div class="inner">
    <p class="kick"><span class="sq"></span>{esc(s["title"])}</p>
    {it}
    <p class="thanks">감사합니다&ensp;·&ensp;{esc(meta["team"])}</p>
  </div>
  <span class="pg">{no}</span></section>'''

    body = LAYOUT.get(s.get("layout", "text"), LAYOUT["text"])(s)
    left = f'출처 — {esc(s["source"])}' if s.get("source") else f'{esc(meta["team"])} · K-water 녹조 탐지 AI'
    return f'''<section class="slide">
  <span class="sectag">{esc(s.get("sec",""))}</span>
  <p class="kick"><span>{esc(s.get("kicker",""))}</span></p>
  <h3>{esc(s["title"])}</h3>
  <div class="hr"><span></span></div>
  <div class="body">{body}{callout(s)}</div>
  <div class="foot"><span>{left}</span><span>{no}</span></div></section>'''


CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#EDF0F3;font-family:'맑은 고딕','Malgun Gothic','Noto Sans KR',sans-serif;
     color:#46525C;padding:26px 0}
.wrap{width:1120px;margin:0 auto}
.head{margin-bottom:18px}
.head h1{font-size:20px;color:#16324B}
.head p{font-size:12px;color:#8A949C;margin-top:6px;line-height:1.65}
.head code{background:#E4E9ED;padding:1px 5px;border-radius:3px;font-size:11px}
.slide{position:relative;width:1120px;height:630px;background:#fff;margin-bottom:14px;
       padding:32px 44px 40px;overflow:hidden;border:1px solid #DDE3E8;
       box-shadow:0 1px 3px rgba(22,50,75,.08)}
.kick{margin-bottom:7px}
.kick span{display:inline-block;border:1px solid #127C86;color:#127C86;padding:2px 10px;
           border-radius:3px;font-size:10.5px;font-weight:700;letter-spacing:1.3px}
.sectag{position:absolute;right:44px;top:34px;font-size:10.5px;color:#B7C1C9;
        font-weight:700;letter-spacing:2px}
h3{font-size:25px;color:#16324B;line-height:1.28;font-weight:700}
.hr{height:2px;background:#E4E9ED;margin:13px 0 16px;position:relative}
.hr span{position:absolute;left:0;top:0;width:56px;height:2px;background:#127C86}
.body{font-size:13.5px;line-height:1.62}
.foot{position:absolute;left:44px;right:44px;bottom:11px;border-top:1px solid #E4E9ED;
      padding-top:6px;display:flex;justify-content:space-between;font-size:9.5px;color:#8A949C}
ul.bul{list-style:none;margin-top:4px}
ul.bul li{position:relative;padding-left:13px;margin-bottom:7px}
ul.bul li:before{content:'·';position:absolute;left:2px;color:#127C86;font-weight:700}
.tb{width:100%;border-collapse:collapse;margin-bottom:11px;font-size:12px}
.tb th{background:#16324B;color:#fff;padding:7px 9px;text-align:left;font-weight:700;font-size:11.5px}
.tb td{border:1px solid #E4E9ED;padding:6px 9px;vertical-align:top}
.tb tr:nth-child(even) td{background:#F7F9FA}
.split{display:flex;gap:20px;align-items:flex-start}
.split>*{flex:1;min-width:0}
.fig{border:1px solid #D8DFE5;border-radius:8px;padding:10px;background:#FBFCFD;text-align:center}
.fig img{border-radius:4px}
.fig img{max-width:100%;max-height:425px}
.fig.wide img{max-height:300px}
.fig.missing{border:2px dashed #C0392B}
.fig.missing:after{content:'⚠ 이미지 없음';color:#C0392B;font-size:11px;display:block}
figcaption{font-size:10px;color:#8A949C;margin-top:5px}
.callout{margin-top:11px;background:#EAF2F3;border:1px solid #CDE3E5;border-left:3px solid #127C86;
         border-radius:0 4px 4px 0;padding:9px 13px;font-size:12px;color:#0D5A62}
.cards{display:flex;gap:13px;margin-bottom:10px}
.cards>.card{flex:1;background:#F7F9FA;border:1px solid #E4E9ED;border-top:3px solid #127C86;
             border-radius:0 0 5px 5px;padding:12px 14px}
.cards.icons,.cards.terms{flex-wrap:wrap}
.cards.icons>.card{flex:0 0 calc(33.33% - 9px)}
.cards.grid2>.card{flex:0 0 calc(50% - 7px)}
.cards.terms>.card{flex:0 0 calc(50% - 7px);border-top:none;border-left:3px solid #127C86;
                   border-radius:0 5px 5px 0;padding:10px 14px}
.cards.terms h4{font-size:13.5px}
.cards.terms p{font-size:11.5px;line-height:1.5;color:#46525C}
.toc{display:flex;flex-direction:column;gap:14px;margin-top:6px}
.trow{display:flex;gap:20px;align-items:center;background:#F7F9FA;border:1px solid #E4E9ED;
      border-radius:6px;padding:15px 22px}
.tno{font-size:34px;font-weight:700;color:#127C86;line-height:1;flex:0 0 62px}
.ttx h4{font-size:16.5px;color:#16324B;margin-bottom:5px}
.ttx p{font-size:12px;color:#46525C;line-height:1.55}
.card h4{font-size:13px;color:#16324B;margin-bottom:6px}
.card p{font-size:11.5px;line-height:1.55}
.card .ic{display:flex;width:34px;height:34px;border-radius:8px;background:#EAF2F3;
          align-items:center;justify-content:center;margin-bottom:8px}
.card .ic svg{width:19px;height:19px}
.numlist{display:flex;flex-direction:column;gap:10px}
.numlist .card{display:flex;gap:11px;align-items:flex-start;background:#F7F9FA;
               border:1px solid #E4E9ED;border-radius:5px;padding:11px 14px}
.badge{flex:0 0 22px;height:22px;border-radius:4px;background:#127C86;color:#fff;
       font-size:11px;font-weight:700;display:flex;align-items:center;justify-content:center}
.banner{background:#16324B;color:#fff;text-align:center;font-size:17px;font-weight:700;
        padding:14px;border-radius:5px;margin-bottom:13px}
.stats{display:flex;gap:26px;margin-bottom:13px}
.stat{flex:1;border-left:3px solid #127C86;padding-left:13px}
.stat b{display:block;font-size:30px;color:#16324B;line-height:1.1}
.stat span{display:block;font-size:11px;margin-top:6px;line-height:1.45;color:#46525C}
.flow{display:flex;align-items:center;gap:9px;margin-bottom:13px;flex-wrap:wrap}
.step{background:#EAF2F3;border:1px solid #CDE3E5;border-radius:4px;padding:9px 14px;
      font-size:13px;font-weight:700;color:#0D5A62}
.arrow,.parrow{color:#127C86;font-weight:700;align-self:center;padding:0 2px}
.proc{display:flex;gap:6px;align-items:stretch;margin-bottom:9px}
.pstep{flex:1;background:#F7F9FA;border:1px solid #DDE3E8;border-radius:5px;padding:10px 8px;
       text-align:center;font-size:12px;font-weight:700;color:#16324B;
       display:flex;flex-direction:column;justify-content:center}
.pstep .s{display:block;font-weight:400;font-size:10.5px;color:#8A949C;margin-top:3px}
.pstep.hl{background:#FBEDEA;border-color:#E5B7AC;color:#C0392B}
.pstep.hl .s{color:#C0392B;font-weight:700}
.pdrop{margin-bottom:11px;background:#FBEDEA;border:1px solid #F0D5CE;border-radius:4px;
       padding:8px 12px;font-size:11.5px;color:#8C2E20}
.summary{margin-top:11px;background:#F7F9FA;border:1px solid #E4E9ED;border-left:3px solid #16324B;
         border-radius:0 4px 4px 0;padding:11px 15px}
.summary h4{font-size:12.5px;color:#16324B;margin-bottom:6px}
.summary ul{list-style:none;font-size:11.5px;line-height:1.65}
.twocol{display:flex;gap:16px;margin-bottom:12px}
.col{flex:1;border-radius:5px;padding:12px 15px}
.col.ok{background:#EFF8F3;border:1px solid #CFE8DC}
.col.no{background:#FBEDEA;border:1px solid #F0D5CE}
.col h4{font-size:13px;margin-bottom:7px}
.col.ok h4{color:#13724E}.col.no h4{color:#C0392B}
.col ul{list-style:none;font-size:11.5px;line-height:1.55}
.col li{position:relative;padding-left:11px;margin-bottom:5px}
.col li:before{content:'·';position:absolute;left:1px}
.formula{background:#F7F9FA;border:1px solid #E4E9ED;border-radius:4px;padding:12px 15px;
         font-family:'Consolas','Courier New',monospace;font-size:11px;line-height:1.55;
         color:#1E2A36;white-space:pre;overflow-x:auto;margin-bottom:10px}
.topband{position:absolute;left:0;top:0;width:100%;height:7px;background:#16324B}
.topband:after{content:'';position:absolute;left:0;top:0;width:200px;height:7px;background:#127C86}
.botband{position:absolute;left:0;bottom:0;width:100%;height:7px;background:#E4E9ED}
.cover,.sec,.closing{background:#fff;display:flex;align-items:center}
.cover .inner{width:100%}
.ev{font-size:13px;color:#127C86;font-weight:700;letter-spacing:.6px;display:flex;
    align-items:center;gap:8px}
.sq{display:inline-block;width:9px;height:9px;background:#127C86}
.cover h1{font-size:42px;color:#16324B;margin:22px 0 12px;line-height:1.25;letter-spacing:-.5px}
.cover .sub{font-size:15px;color:#46525C}
.cover .rule{width:100%;height:1px;background:#E4E9ED;margin:30px 0 22px;position:relative}
.cover .rule:before{content:'';position:absolute;left:0;top:0;width:90px;height:3px;
                    background:#127C86;transform:translateY(-1px)}
.meta-row{display:flex;justify-content:space-between;align-items:flex-end}
.cover .team{font-size:13px;color:#46525C;line-height:1.8}
.cover .team b{color:#16324B;font-size:14.5px}
.cover .date{font-size:13px;color:#8A949C;text-align:right;line-height:1.7}
.sec .bigno{position:absolute;right:50px;top:50%;transform:translateY(-50%);
            font-size:210px;font-weight:700;color:#F0F3F5;line-height:1;z-index:0}
.sec .inner{position:relative;z-index:1}
.sec .kick{font-size:13px;letter-spacing:1.2px;display:flex;align-items:center;gap:8px}
.sec h2{font-size:36px;color:#16324B;margin:14px 0 0}
.sec .rule{width:56px;height:3px;background:#127C86;margin:20px 0}
.sec .lead{font-size:13.5px;color:#46525C;line-height:1.85}
.closing .inner{width:100%}
.closing .kick{font-size:13px;letter-spacing:1.2px;display:flex;align-items:center;gap:8px;
               margin-bottom:22px}
.citem{display:flex;gap:13px;margin-bottom:17px;align-items:flex-start}
.citem h4{font-size:17px;color:#16324B;margin-bottom:4px}
.citem p{font-size:12px;color:#46525C;line-height:1.55}
.thanks{font-size:13.5px;color:#16324B;font-weight:700;margin-top:18px;
        border-top:1px solid #E4E9ED;padding-top:16px}
.note{width:1120px;margin:-8px auto 24px;background:#FBF7EC;border:1px solid #E8DCA8;
      border-left:4px solid #B5730C;border-radius:0 4px 4px 0;padding:8px 14px;
      font-size:11.5px;line-height:1.6;color:#5C4A18}
.note b{color:#8A5806}
@page{size:1120px 630px;margin:0}
@media print{body{background:#fff;padding:0}.note,.head{display:none}
  .wrap{width:1120px;margin:0}
  .slide{margin:0;page-break-after:always;box-shadow:none;border:none}}
"""


def main():
    spec = json.load(open(SPEC, encoding="utf-8"))
    meta, sl = spec["meta"], spec["slides"]

    parts, missing = [], []
    for i, s in enumerate(sl, 1):
        parts.append(render(s, meta, i))
        if s.get("note"):
            parts.append(f'<div class="note"><b>발표 노트 {i} (구술 대본)</b> — {esc(s["note"])}</div>')
        if s.get("image") and not os.path.exists(os.path.join(PROJ, s["image"])):
            missing.append((i, s["image"]))

    warn = ""
    if missing:
        warn = ('<p style="color:#C0392B">⚠ 없는 이미지 — '
                + " · ".join(f"p{n} {html.escape(p)}" for n, p in missing) + "</p>")

    head = (f'<div class="wrap head"><h1>{esc(meta["title"])} — PPT 초안</h1>'
            f'<p>슬라이드 {len(sl)}장 · 내용 편집 = <code>문서/발표/ppt초안/slides.json</code>'
            f' · 재생성 = <code>python src/scripts/build_deck_draft.py</code><br>'
            f'원고 = <code>{esc(meta["source_doc"])}</code>'
            f' · 노란 칸 = 발표 노트(인쇄 시 제외) · Ctrl+P → PDF 저장</p>{warn}</div>')

    doc = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
           f'<title>{esc(meta["title"])} — PPT 초안</title><style>{CSS}</style></head>'
           f'<body>{head}<div class="wrap">' + "".join(parts) + "</div></body></html>")

    os.makedirs(DRAFT, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(doc)
    print(f"작성: {OUT}")
    print(f"  슬라이드 {len(sl)}장 · 이미지 결손 {len(missing)}건")
    for n, p in missing:
        print(f"    ⚠ p{n} {p}")


if __name__ == "__main__":
    main()
