# -*- coding: utf-8 -*-
r"""밴드 비교 — raw 5밴드 두 지점(A·B)의 유사도를 눈으로 확인하는 진단 툴.

    python tools/band_compare.py                 # 브라우저가 자동으로 열린다
    python tools/band_compare.py --port 8830

왜 있나
    스컴 ↔ 육지가 AI 판정에서 갈리지 않을 때, 두 지역의 반사율 5밴드
    [Blue·Green·Red·RedEdge·NIR] 이 실제로 얼마나 닮았는지를 본다.
    분광각(SAM)이 작으면 '모양'이 같다는 뜻이므로, 밴드비(比)로는 못 가르고
    밝기·공간 맥락으로 갈라야 한다는 진단이 나온다.

무엇을 읽나
    dataset*/<날짜>/IMG_XXXX_x.npy   float16 (5,H,W) 반사율 — 라벨링 앱의 전처리 산출물 그대로.
    IMG_XXXX_valid.npy               있으면 무효 화소를 표본에서 뺀다.

쓰는 법
    이미지를 클릭하면 A → B 순서로 표본이 찍힌다 (k×k 중앙값).
    오른쪽에 스펙트럼 겹쳐 그리기 + 밴드별 값·차이 + 유사도 지표가 나온다.
    휠 = 확대 · 드래그 = 이동.

의존성 없음 (stdlib http.server). numpy 만 쓴다 — 라벨링 팀원 환경에서도 그대로 돈다.
"""
import argparse
import json
import os
import re
import struct
import sys
import threading
import webbrowser
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np

# 한국어 Windows 콘솔(cp949) 가드 — greenalgae/learn/webapp.py 와 동일.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

BANDS = ["Blue", "Green", "Red", "RedEdge", "NIR"]
WAVELEN = [475, 560, 668, 717, 842]            # MicaSense RedEdge-M 중심파장 (nm)
ROOTS = [d for d in ("./dataset", "./dataset_pending", "./dataset_archive")
         if os.path.isdir(d)] or ["./dataset"]

_CID = re.compile(r"^(IMG_\d+)_x\.npy$")


# ──────────────────────────────────────────────────────────────── 데이터

def date_dirs():
    """{날짜: 폴더경로} — *_x.npy 가 하나라도 있는 폴더만."""
    out = {}
    for root in ROOTS:
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            p = os.path.join(root, name)
            if name not in out and os.path.isdir(p) and \
               any(_CID.match(f) for f in os.listdir(p)):
                out[name] = p
    return dict(sorted(out.items()))


def capture_list(date):
    p = date_dirs().get(date)
    if not p:
        return []
    return sorted(m.group(1) for f in os.listdir(p) if (m := _CID.match(f)))


_cache = {}                                     # (date,cid) → (x, valid) · 최근 4장


def load_capture(date, cid):
    key = (date, cid)
    if key in _cache:
        return _cache[key]
    p = date_dirs().get(date)
    if not p:
        raise FileNotFoundError(date)
    x = np.load(os.path.join(p, cid + "_x.npy")).astype(np.float32)   # (5,H,W)
    vp = os.path.join(p, cid + "_valid.npy")
    valid = np.load(vp) if os.path.exists(vp) else np.ones(x.shape[1:], bool)
    while len(_cache) >= 4:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (x, valid)
    return x, valid


# ──────────────────────────────────────────────────────────────── PNG (의존성 없이)

def encode_png(rgb):
    """(H,W,3) uint8 → PNG bytes. 필터 0 고정 + zlib."""
    h, w, _ = rgb.shape
    raw = np.zeros((h, 1 + w * 3), np.uint8)
    raw[:, 1:] = rgb.reshape(h, w * 3)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(raw.tobytes(), 6)) + chunk(b"IEND", b""))


def render(date, cid, mode):
    """반사율 → 표시용 RGB. 유효 화소 2–98 백분위 스트레치."""
    x, valid = load_capture(date, cid)
    idx = [4, 2, 1] if mode == "cir" else [2, 1, 0]   # CIR=[NIR,Red,Green] · RGB=[R,G,B]
    h, wd = x.shape[1:]
    out = np.zeros((h, wd, 3), np.uint8)
    for c, b in enumerate(idx):
        band = x[b]
        v = band[valid]
        lo, hi = (np.percentile(v, [2, 98]) if v.size else (0.0, 1.0))
        if hi <= lo:
            hi = lo + 1e-6
        out[:, :, c] = (np.clip((band - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)
    out[~valid] = 24                                   # 무효 화소는 어둡게
    return encode_png(out)


def sample(date, cid, px, py, k):
    """(px,py) 둘레 k×k 창의 밴드별 중앙값 — 유효 화소만."""
    x, valid = load_capture(date, cid)
    h, wd = x.shape[1:]
    r = max(1, k) // 2
    y0, y1 = max(0, py - r), min(h, py + r + 1)
    x0, x1 = max(0, px - r), min(wd, px + r + 1)
    win = x[:, y0:y1, x0:x1]
    m = valid[y0:y1, x0:x1]
    n = int(m.sum())
    if n == 0:
        return {"n": 0}
    vals = [float(np.median(win[b][m])) for b in range(5)]
    blue, green, red, rededge, nir = vals
    ndci = (rededge - red) / (rededge + red) if (rededge + red) else 0.0
    ndvi = (nir - red) / (nir + red) if (nir + red) else 0.0
    return {"n": n, "x": px, "y": py, "bands": vals,
            "ndci": round(ndci, 4), "ndvi": round(ndvi, 4)}


# ──────────────────────────────────────────────────────────────── HTML (한 장)

PAGE = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<title>밴드 비교 — raw 5밴드 유사도</title>
<style>
  * { box-sizing: border-box; margin: 0; }
  body { background:#14171c; color:#dfe4ea; font:14px/1.5 'Malgun Gothic',sans-serif;
         display:flex; flex-direction:column; height:100vh; overflow:hidden; }
  header { padding:8px 14px; background:#1c2027; border-bottom:1px solid #2b313b;
           display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
  header b { color:#7ec9ff; }
  select,button { background:#262c36; color:#dfe4ea; border:1px solid #3a4250;
                  border-radius:4px; padding:4px 8px; font:inherit; cursor:pointer; }
  button:hover { background:#313949; }
  button.on { background:#2b6cb0; border-color:#2b6cb0; }
  main { flex:1; display:flex; min-height:0; }
  #wrap { flex:1; position:relative; overflow:hidden; background:#0d0f12; cursor:crosshair; }
  #cv { position:absolute; left:0; top:0; }
  aside { width:380px; overflow-y:auto; background:#1c2027; border-left:1px solid #2b313b;
          padding:12px 14px; }
  h3 { font-size:13px; color:#8b95a5; margin:14px 0 6px; font-weight:normal;
       border-bottom:1px solid #2b313b; padding-bottom:3px; }
  h3:first-child { margin-top:0; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th,td { padding:3px 6px; text-align:right; border-bottom:1px solid #262c36; }
  th { color:#8b95a5; font-weight:normal; }
  td:first-child,th:first-child { text-align:left; }
  .A { color:#ff6b6b; } .B { color:#4dabf7; }
  #metrics div { display:flex; justify-content:space-between; padding:3px 2px;
                 border-bottom:1px solid #262c36; }
  #metrics span:last-child { font-variant-numeric:tabular-nums; }
  #verdict { margin-top:8px; padding:8px 10px; background:#262c36; border-radius:6px;
             font-size:13px; line-height:1.55; }
  #hint { color:#8b95a5; font-size:12px; margin-left:auto; }
  canvas.chart { width:100%; background:#14171c; border:1px solid #2b313b; border-radius:4px; }
</style></head><body>
<header>
  <b>밴드 비교</b>
  <select id="date"></select>
  <button id="prev">◀</button>
  <select id="cid"></select>
  <button id="next">▶</button>
  <button id="mRGB" class="on">RGB</button>
  <button id="mCIR" title="NIR·Red·Green — 스컴·식생이 붉게 뜬다">CIR</button>
  <select id="ksz" title="표본 창 (중앙값)">
    <option value="1">1×1</option><option value="5" selected>5×5</option>
    <option value="11">11×11</option><option value="21">21×21</option>
  </select>
  <span id="hint">클릭 = A → B 번갈아 찍기 · 휠 = 확대 · 드래그 = 이동</span>
</header>
<main>
  <div id="wrap"><canvas id="cv"></canvas></div>
  <aside>
    <h3>스펙트럼 (반사율)</h3>
    <canvas id="chart" class="chart" width="352" height="220"></canvas>
    <h3>밴드별 값</h3>
    <table id="tbl"><thead><tr>
      <th>밴드</th><th class="A">A</th><th class="B">B</th><th>Δ</th><th>A/B</th>
    </tr></thead><tbody></tbody></table>
    <h3>유사도</h3>
    <div id="metrics"></div>
    <div id="verdict">이미지에서 두 지점을 클릭하세요 —
      첫 클릭이 <span class="A">A(예: 스컴)</span>,
      둘째 클릭이 <span class="B">B(예: 육지)</span>.</div>
  </aside>
</main>
<script>
"use strict";
const $ = id => document.getElementById(id);
const WAVE = [475,560,668,717,842], NAMES = ["Blue","Green","Red","RedEdge","NIR"];
let mode = "rgb", img = new Image(), probes = {A:null, B:null}, nextProbe = "A";
let scale = 1, ox = 0, oy = 0;                       // 화면 = 이미지좌표*scale + o
const cv = $("cv"), ctx = cv.getContext("2d"), wrap = $("wrap");

// ── 목록 ---------------------------------------------------------------
async function j(u){ const r = await fetch(u); return r.json(); }
async function boot(){
  const dates = await j("/api/dates");
  $("date").innerHTML = dates.map(d=>`<option>${d}</option>`).join("");
  if (dates.length) await loadDate(dates[dates.length-1]);
}
async function loadDate(d){
  $("date").value = d;
  const cids = await j("/api/captures?date="+d);
  $("cid").innerHTML = cids.map(c=>`<option>${c}</option>`).join("");
  if (cids.length) loadImg();
}
function loadImg(){
  probes = {A:null, B:null}; nextProbe = "A"; refreshPanel();
  img = new Image();
  img.onload = () => { fit(); draw(); };
  img.src = `/img?date=${$("date").value}&cid=${$("cid").value}&mode=${mode}`;
}
$("date").onchange = e => loadDate(e.target.value);
$("cid").onchange = loadImg;
$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
function step(d){
  const s = $("cid"); const i = s.selectedIndex + d;
  if (i >= 0 && i < s.options.length){ s.selectedIndex = i; loadImg(); }
}
$("mRGB").onclick = () => setMode("rgb");
$("mCIR").onclick = () => setMode("cir");
function setMode(m){
  mode = m;
  $("mRGB").classList.toggle("on", m==="rgb");
  $("mCIR").classList.toggle("on", m==="cir");
  const keep = probes; const src = `/img?date=${$("date").value}&cid=${$("cid").value}&mode=${m}`;
  img = new Image(); img.onload = draw; img.src = src; probes = keep;
}

// ── 캔버스 · 확대/이동 --------------------------------------------------
function fit(){
  const W = wrap.clientWidth, H = wrap.clientHeight;
  cv.width = W; cv.height = H;
  scale = Math.min(W/img.width, H/img.height);
  ox = (W - img.width*scale)/2; oy = (H - img.height*scale)/2;
}
window.onresize = () => { if (img.width){ fit(); draw(); } };
function draw(){
  ctx.setTransform(1,0,0,1,0,0);
  ctx.fillStyle = "#0d0f12"; ctx.fillRect(0,0,cv.width,cv.height);
  ctx.imageSmoothingEnabled = scale < 3;
  ctx.setTransform(scale,0,0,scale,ox,oy);
  ctx.drawImage(img,0,0);
  for (const [k,p] of Object.entries(probes)){
    if (!p) continue;
    ctx.lineWidth = 2/scale;
    ctx.strokeStyle = k==="A" ? "#ff6b6b" : "#4dabf7";
    ctx.beginPath(); ctx.arc(p.x+.5, p.y+.5, 8/scale, 0, 7); ctx.stroke();
    ctx.fillStyle = ctx.strokeStyle;
    ctx.font = `bold ${14/scale}px sans-serif`;
    ctx.fillText(k, p.x + 11/scale, p.y + 5/scale);
  }
}
let drag = null;
wrap.onmousedown = e => { drag = {x:e.clientX, y:e.clientY, ox, oy, moved:false}; };
window.onmousemove = e => {
  if (!drag) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (Math.abs(dx)+Math.abs(dy) > 3) drag.moved = true;
  ox = drag.ox + dx; oy = drag.oy + dy; draw();
};
window.onmouseup = e => {
  if (drag && !drag.moved) click(e);
  drag = null;
};
wrap.onwheel = e => {
  e.preventDefault();
  const f = e.deltaY < 0 ? 1.25 : 0.8;
  const r = wrap.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
  ox = mx - (mx - ox)*f; oy = my - (my - oy)*f; scale *= f; draw();
};

// ── 표본 ---------------------------------------------------------------
async function click(e){
  if (!img.width) return;
  const r = wrap.getBoundingClientRect();
  const px = Math.floor((e.clientX - r.left - ox)/scale);
  const py = Math.floor((e.clientY - r.top  - oy)/scale);
  if (px < 0 || py < 0 || px >= img.width || py >= img.height) return;
  const s = await j(`/api/sample?date=${$("date").value}&cid=${$("cid").value}` +
                    `&x=${px}&y=${py}&k=${$("ksz").value}`);
  if (!s.n){ $("verdict").textContent = "그 지점 창에는 유효 화소가 없습니다."; return; }
  probes[nextProbe] = s;
  nextProbe = nextProbe === "A" ? "B" : "A";
  draw(); refreshPanel();
}

// ── 지표 ---------------------------------------------------------------
const f3 = v => v.toFixed(3), f1 = v => v.toFixed(1);
function metrics(a, b){
  let dot=0, na=0, nb=0, d2=0, rel=0;
  for (let i=0;i<5;i++){
    dot += a[i]*b[i]; na += a[i]*a[i]; nb += b[i]*b[i];
    d2 += (a[i]-b[i])**2;
    rel += Math.abs(a[i]-b[i]) / ((a[i]+b[i])/2 || 1);
  }
  const cos = dot/Math.sqrt(na*nb || 1);
  const sam = Math.acos(Math.min(1, Math.max(-1, cos))) * 180/Math.PI;
  const ma = a.reduce((s,v)=>s+v,0)/5, mb = b.reduce((s,v)=>s+v,0)/5;
  let cab=0, ca=0, cb2=0;
  for (let i=0;i<5;i++){ cab += (a[i]-ma)*(b[i]-mb); ca += (a[i]-ma)**2; cb2 += (b[i]-mb)**2; }
  const pear = cab/Math.sqrt(ca*cb2 || 1e-12);
  return { sam, cos, pear, euc: Math.sqrt(d2), rel: rel/5 };
}
function refreshPanel(){
  const tb = $("tbl").tBodies[0]; tb.innerHTML = "";
  const a = probes.A, b = probes.B;
  for (let i=0;i<5;i++){
    const av = a ? f3(a.bands[i]) : "—", bv = b ? f3(b.bands[i]) : "—";
    const dv = a&&b ? f3(a.bands[i]-b.bands[i]) : "—";
    const rv = a&&b && b.bands[i] ? (a.bands[i]/b.bands[i]).toFixed(2) : "—";
    tb.insertAdjacentHTML("beforeend",
      `<tr><td>${NAMES[i]} <small>${WAVE[i]}nm</small></td>` +
      `<td class="A">${av}</td><td class="B">${bv}</td><td>${dv}</td><td>${rv}</td></tr>`);
  }
  const rows = [];
  if (a) rows.push(["A 위치 · NDCI · NDVI", `(${a.x},${a.y}) · ${a.ndci} · ${a.ndvi}`, "A"]);
  if (b) rows.push(["B 위치 · NDCI · NDVI", `(${b.x},${b.y}) · ${b.ndci} · ${b.ndvi}`, "B"]);
  let v = "";
  if (a && b){
    const m = metrics(a.bands, b.bands);
    rows.push(["분광각 SAM (모양 차이)", f1(m.sam) + "°"],
              ["코사인 유사도", f3(m.cos)],
              ["피어슨 상관 (모양)", f3(m.pear)],
              ["유클리드 거리 (크기 포함)", f3(m.euc)],
              ["평균 상대차", (m.rel*100).toFixed(1) + "%"]);
    if (m.sam < 5)
      v = `<b>분광 '모양'이 거의 같습니다</b> (SAM ${f1(m.sam)}°). 밴드비(NDCI 류)만으로는 ` +
          `이 두 지점을 못 가릅니다 — 밝기 차이(유클리드 ${f3(m.euc)})나 공간 맥락이 필요합니다.`;
    else if (m.sam < 12)
      v = `모양이 비슷한 편입니다 (SAM ${f1(m.sam)}°). 표에서 Δ가 큰 밴드가 그나마 가르는 축입니다.`;
    else
      v = `분광 모양이 뚜렷이 다릅니다 (SAM ${f1(m.sam)}°). 모델이 이 둘을 헷갈린다면 ` +
          `반사율보다 라벨·전처리 쪽을 의심해 보세요.`;
  } else {
    v = a ? '이제 <span class="B">B</span> 지점을 클릭하세요.' :
            '이미지에서 <span class="A">A</span> 지점을 클릭하세요.';
  }
  $("metrics").innerHTML = rows.map(([k,val,cls]) =>
    `<div><span class="${cls||""}">${k}</span><span>${val}</span></div>`).join("");
  $("verdict").innerHTML = v;
  drawChart();
}
function drawChart(){
  const c = $("chart"), g = c.getContext("2d");
  g.clearRect(0,0,c.width,c.height);
  const a = probes.A, b = probes.B;
  const L = 44, R = 10, T = 12, Bm = 26, W = c.width-L-R, H = c.height-T-Bm;
  let top = 0.1;
  for (const p of [a,b]) if (p) top = Math.max(top, ...p.bands);
  top *= 1.12;
  g.strokeStyle = "#2b313b"; g.fillStyle = "#8b95a5"; g.font = "10px sans-serif";
  g.textAlign = "right";
  for (let i=0;i<=4;i++){
    const y = T + H - H*i/4;
    g.beginPath(); g.moveTo(L,y); g.lineTo(L+W,y); g.stroke();
    g.fillText((top*i/4).toFixed(2), L-4, y+3);
  }
  g.textAlign = "center";
  const xs = WAVE.map(w => L + W*(w-455)/(862-455));
  NAMES.forEach((n,i) => g.fillText(n, xs[i], T+H+14));
  for (const [p,col] of [[a,"#ff6b6b"],[b,"#4dabf7"]]){
    if (!p) continue;
    g.strokeStyle = col; g.fillStyle = col; g.lineWidth = 2;
    g.beginPath();
    p.bands.forEach((v,i) => { const y = T + H - H*v/top;
      i ? g.lineTo(xs[i],y) : g.moveTo(xs[i],y); });
    g.stroke();
    p.bands.forEach((v,i) => { const y = T + H - H*v/top;
      g.beginPath(); g.arc(xs[i],y,3,0,7); g.fill(); });
  }
}
refreshPanel();
boot();
</script></body></html>"""


# ──────────────────────────────────────────────────────────────── 서버

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/octet-stream"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj):
        self._send(200, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif u.path == "/api/dates":
                self._json(list(date_dirs()))
            elif u.path == "/api/captures":
                self._json(capture_list(q["date"]))
            elif u.path == "/img":
                self._send(200, render(q["date"], q["cid"],
                                       q.get("mode", "rgb")), "image/png")
            elif u.path == "/api/sample":
                self._json(sample(q["date"], q["cid"],
                                  int(q["x"]), int(q["y"]), int(q.get("k", 5))))
            else:
                self._send(404, b"not found", "text/plain")
        except Exception as e:                                    # noqa: BLE001
            self._send(500, str(e).encode("utf-8"), "text/plain; charset=utf-8")


def main():
    ap = argparse.ArgumentParser(description="raw 5밴드 두 지점 유사도 비교")
    ap.add_argument("--port", type=int, default=8830)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()

    dates = date_dirs()
    if not dates:
        print("dataset*/<날짜>/IMG_*_x.npy 를 찾지 못했습니다. 라벨링.bat 에서 전처리를 먼저 돌리세요.")
        return 1
    print(f"촬영일 {len(dates)}개: {', '.join(dates)}")
    url = f"http://127.0.0.1:{a.port}/"
    print(f"밴드 비교 → {url}   (Ctrl+C 로 종료)")
    if not a.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    sys.exit(main() or 0)
