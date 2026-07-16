/* ══════════════════════════════════════════════════════════════
   녹조 라벨링 — 프론트엔드

   사람이 하는 일은 딱 두 가지다.
     ❌ "여긴 녹조가 아니다"        → 지운다   → label 이 없어진다.
                                                학습에서 '녹조 아님'으로 배운다.
     🎨 "여긴 녹조다. 이만큼 진하다" → 올린다   → label = 그 값.

   ★ 진하기를 올리는 건 곱하기가 아니라 **더하기**다.
     NDCI 는 부호가 있어 곱하면 음수 구간에서 반대로 간다.
     농도가 NDCI 의 지수함수라  농도×k = NDCI + ln(k)/a  가 된다.
     → 오프셋 더하기. 초안의 공간 텍스처가 그대로 보존된다.
   ══════════════════════════════════════════════════════════════ */

const $ = s => document.querySelector(s);
const EDIT = { NONE: 0, ERASE: 1, RAISE: 2, IGNORE: 3 };

const BRUSH = {
  erase: { key: 'e', name: '녹조 아님 (지우기)', col: '#ff453a',
    ex: '<b>label 이 없어진다.</b> 그 화소는 학습에서 <b>“녹조 아님”</b>으로 배운다.<br>나무 · 정반사 · 콘크리트 · 그림자가 녹조로 찍힌 곳.' },
  reset: { key: 'r', name: '초안 그대로', col: '#8e8e93',
    ex: '수식 초안 값으로 되돌린다 (편집 취소).' },
  off1: { key: '1', name: '＋ 조금 진하게', col: '#32d74b',
    ex: '<b>label = 초안 + 올리는 양.</b> 초안의 공간 무늬는 그대로 남고 전체가 올라간다.' },
  off2: { key: '2', name: '＋＋ 많이', col: '#ffd60a',
    ex: '<b>label = 초안 + 올리는 양.</b> 슬라이더로 양을 조절한다.' },
  off3: { key: '3', name: '＋＋＋ 매우', col: '#ff9f0a',
    ex: '<b>label = 초안 + 올리는 양.</b> 짙은 녹조인데 초안이 한참 약할 때.' },
  scum: { key: 's', name: '스컴 (최대)', col: '#ff375f',
    ex: '<b>label = 상한 고정값.</b> 하얀 스컴은 가장 짙은 녹조인데 수식이 “물이 아니다”라며 지운다. 되살린다.<br>광학적으로 포화라 내부 농도차가 없으므로 고정값을 쓴다.' },
  ignore: { key: 'i', name: '판단 불가', col: '#5e5e63',
    ex: '<b>학습·평가에서 아예 제외</b>된다. 애매해서 못 정하겠을 때.' },
};

const VIEWS = [['수식 초안', 4], ['내 라벨', 5], ['자연색', 0], ['위색 (NIR)', 1],
               ['NIR', 2], ['NDCI 전체', 3]];

const HINT = {
  brush: '', lasso: '자유롭게 감싸고 놓으면 안쪽이 칠해진다',
  poly: '점을 찍어 잇는다 · 더블클릭 또는 Enter 로 닫기 · Esc 취소',
  rect: '끌어서 놓으면 사각형이 한 번에 칠해진다',
};

const S = {
  date: null, caps: [], idx: 0, cap: null,
  brush: 'erase', tool: 'brush', shape: 0, grid: 1, radius: 16,
  peek: false, dirty: false, undo: [], redo: [],
  view: { x0: 0, y0: 0, scale: 1 }, split: 0.5, thresh: 0.05,
  path: null, poly: null, drag: false, pan: null, mouse: null, pre: null,
};
let R = null;

/* ══════════ 촬영일 ══════════ */
async function boot() {
  const dates = await (await fetch('/api/dates')).json();
  const list = $('#dateList'); list.innerHTML = '';
  for (const d of dates) {
    const cls = d.algae >= 25 ? 'hi' : d.algae >= 8 ? 'mid' : d.algae >= 1 ? 'lo' : 'no';
    const el = document.createElement('div');
    el.className = 'date-card';
    el.innerHTML = `<div><div class="d">${d.date}</div>
      <div class="m">${d.captures}캡처 · 라벨 완료 <b>${d.done}</b></div></div>
      <div class="bar"><i style="width:${d.captures ? 100 * d.done / d.captures : 0}%"></i></div>
      <span class="chip ${cls}">녹조 ${d.algae.toFixed(1)}% · ${d.algae_tag}</span>`;
    el.onclick = () => openDate(d.date);
    list.appendChild(el);
  }
}

async function openDate(date) {
  S.date = date;
  S.caps = await (await fetch(`/api/captures/${date}`)).json();
  $('#picker').classList.add('hidden');
  $('#work').classList.remove('hidden');
  $('#dateName').textContent = date;
  if (!R) initGL();
  await loadCap(0);
}

/* ══════════ 캡처 ══════════ */
async function loadCap(i) {
  if (S.dirty) await save(true);
  S.idx = (i + S.caps.length) % S.caps.length;
  const cid = S.caps[S.idx].cid, base = `/api/cap/${S.date}/${cid}`;
  const bin = async (u, T) => new T(await (await fetch(u)).arrayBuffer());
  const [info, bands, draft, valid, edit, val] = await Promise.all([
    (await fetch(base + '/info')).json(),
    bin(base + '/bands', Uint16Array), bin(base + '/draft', Float32Array),
    bin(base + '/valid', Uint8Array), bin(base + '/edit', Uint8Array),
    bin(base + '/val', Float32Array),
  ]);
  S.cap = { ...info, bands, draft, valid, edit, val };
  S.undo = []; S.redo = []; S.poly = null; S.path = null;
  $('#sOff').value = info.offsets[0];
  $('#sMax').value = info.vmax;
  $('#sThresh').value = info.threshold;
  S.thresh = info.threshold;
  syncSliders();
  R.setCapture(S.cap);
  fit();
  buildCapList();
  $('#capName').textContent = `IMG_${cid}`;
  $('#capIdx').textContent = `${S.idx + 1} / ${S.caps.length}`;
  markDirty(false);
}

function buildCapList() {
  const el = $('#capList'); el.innerHTML = '';
  S.caps.forEach((c, i) => {
    const d = document.createElement('div');
    d.className = 'cap-item' + (c.done ? ' done' : '') + (i === S.idx ? ' on' : '');
    d.innerHTML = `<span class="dot"></span><span>IMG_${c.cid}</span>` +
      (c.edited ? `<span class="n">${Math.round(c.edited / 1000)}k</span>` : '');
    d.onclick = () => loadCap(i);
    el.appendChild(d);
  });
  const done = S.caps.filter(c => c.done).length;
  $('#sideProg').textContent = `${done} / ${S.caps.length}`;
  el.querySelector('.on')?.scrollIntoView({ block: 'nearest' });
}

/* ══════════ 렌더 ══════════ */
function initGL() {
  R = new Renderer($('#cv'));
  for (const [sel, def] of [['#viewL', 0], ['#viewR', 5]]) {
    const s = $(sel);
    VIEWS.forEach(([n, v]) => s.add(new Option(n, v)));
    s.value = def;
    s.onchange = () => { syncLabels(); render(); };
  }
  new ResizeObserver(render).observe($('#wrap'));
  bindCanvas();
  bindSplit();
  syncLabels();
}

function syncLabels() {
  const n = v => VIEWS.find(x => x[1] === +v)[0];
  $('#lblL').textContent = n($('#viewL').value);
  $('#lblR').textContent = n($('#viewR').value);
}

function render() {
  if (!S.cap || !R) return;
  const W = $('#wrap').clientWidth;
  const sx = S.split * W;
  R.setView(S.view);
  R.setParams({
    modeL: +$('#viewL').value, modeR: +$('#viewR').value,
    split: sx, vmin: S.cap.vmin, vmax: +$('#sMax').value,
    alpha: S.peek ? 0 : +$('#sAlpha').value / 100,
    tint: (S.peek || !$('#swTint').checked) ? 0 : 1,
    grid: S.tool === 'brush' || S.tool === 'rect' ? S.grid : 1,
    thresh: S.thresh,
  });
  R.draw();
  $('#handle').style.left = sx + 'px';
  drawOverlay();
  $('#zoom').textContent =
    `확대 ${S.view.scale.toFixed(1)}×　·　${['■', '●'][S.shape]} ${S.radius}px` +
    (S.grid > 1 && (S.tool === 'brush' || S.tool === 'rect') ? `　·　격자 ${S.grid}px` : '') +
    `　·　되돌리기 ${S.undo.length}`;
}

/* 붓 커서 · 올가미 · 다각형 미리보기 (SVG) */
function drawOverlay() {
  const ovl = $('#ovl'), col = BRUSH[S.brush].col;
  const box = $('#wrap').getBoundingClientRect();
  const P = p => [(p.x - S.view.x0) * S.view.scale, (p.y - S.view.y0) * S.view.scale];
  let h = '';

  if (S.path && S.path.length > 1) {
    const d = S.path.map((p, i) => (i ? 'L' : 'M') + P(p).map(v => v.toFixed(1)).join(' ')).join(' ');
    h += `<path d="${d} Z" stroke="${col}"/>`;
  }
  if (S.poly && S.poly.length) {
    const pts = S.poly.slice();
    if (S.mouse) pts.push(S.mouse.img);
    const d = pts.map((p, i) => (i ? 'L' : 'M') + P(p).map(v => v.toFixed(1)).join(' ')).join(' ');
    h += `<path d="${d} Z" stroke="${col}"/>`;
    h += S.poly.map(p => { const [x, y] = P(p); return `<circle cx="${x}" cy="${y}" r="3.5" fill="${col}"/>`; }).join('');
  }
  if (S.rect0 && S.mouse) {
    const [t, b, l, r] = snapRect(S.rect0.y, S.mouse.img.y, S.rect0.x, S.mouse.img.x);
    const [x, y] = P({ x: l, y: t });
    h += `<rect x="${x}" y="${y}" width="${(r - l) * S.view.scale}" height="${(b - t) * S.view.scale}" stroke="${col}"/>`;
  }
  // 붓 커서
  if (S.tool === 'brush' && S.mouse && !S.pan) {
    const [x, y] = [S.mouse.cx - box.left, S.mouse.cy - box.top];
    const r = S.radius * S.view.scale;
    h += S.shape === 1
      ? `<circle cx="${x}" cy="${y}" r="${r}" fill="none" stroke="${col}" stroke-width="2" stroke-dasharray="none"/>`
      : `<rect x="${x - r}" y="${y - r}" width="${2 * r}" height="${2 * r}" fill="none" stroke="${col}" stroke-width="2" stroke-dasharray="none"/>`;
  }
  ovl.innerHTML = h;
}

function fit() {
  const w = $('#wrap'), cw = w.clientWidth, ch = w.clientHeight;
  const s = Math.min(cw / S.cap.w, ch / S.cap.h) * 0.98;
  S.view = { scale: s, x0: (S.cap.w - cw / s) / 2, y0: (S.cap.h - ch / s) / 2 };
  render();
}

const toImg = e => {
  const b = $('#wrap').getBoundingClientRect();
  return { x: Math.floor(S.view.x0 + (e.clientX - b.left) / S.view.scale),
           y: Math.floor(S.view.y0 + (e.clientY - b.top) / S.view.scale) };
};

/* ══════════ 영역 계산 ══════════ */
function snapRect(y0, y1, x0, x1) {
  let t = Math.min(y0, y1), b = Math.max(y0, y1) + 1;
  let l = Math.min(x0, x1), r = Math.max(x0, x1) + 1;
  const g = (S.tool === 'rect') ? S.grid : 1;
  if (g > 1) {
    t = Math.floor(t / g) * g; l = Math.floor(l / g) * g;
    b = Math.ceil(b / g) * g; r = Math.ceil(r / g) * g;
  }
  return [Math.max(t, 0), Math.min(b, S.cap.h), Math.max(l, 0), Math.min(r, S.cap.w)];
}

/* 다각형/올가미 → 스캔라인 채우기 (even-odd) */
function polyMask(pts) {
  const c = S.cap;
  let t = 1e9, b = -1e9, l = 1e9, r = -1e9;
  for (const p of pts) { t = Math.min(t, p.y); b = Math.max(b, p.y); l = Math.min(l, p.x); r = Math.max(r, p.x); }
  t = Math.max(0, Math.floor(t)); b = Math.min(c.h - 1, Math.ceil(b));
  l = Math.max(0, Math.floor(l)); r = Math.min(c.w - 1, Math.ceil(r));
  if (b < t || r < l) return null;
  const W = r - l + 1, H = b - t + 1;
  const m = new Uint8Array(W * H);
  for (let y = t; y <= b; y++) {
    const xs = [];
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i], q = pts[(i + 1) % pts.length];
      const yy = y + 0.5;
      if ((a.y <= yy && q.y > yy) || (q.y <= yy && a.y > yy))
        xs.push(a.x + (yy - a.y) / (q.y - a.y) * (q.x - a.x));
    }
    xs.sort((p, q) => p - q);
    for (let i = 0; i + 1 < xs.length; i += 2) {
      const x0 = Math.max(l, Math.ceil(xs[i] - 0.5)), x1 = Math.min(r, Math.floor(xs[i + 1] - 0.5));
      for (let x = x0; x <= x1; x++) m[(y - t) * W + (x - l)] = 1;
    }
  }
  return { t, b: b + 1, l, r: r + 1, m, W };
}

function brushBox(ix, iy) {
  const c = S.cap, r = S.radius, g = S.grid;
  let t = Math.max(0, iy - r), b = Math.min(c.h, iy + r + 1);
  let l = Math.max(0, ix - r), rr = Math.min(c.w, ix + r + 1);
  if (g > 1) {
    t = Math.floor(t / g) * g; l = Math.floor(l / g) * g;
    b = Math.min(Math.ceil(b / g) * g, c.h); rr = Math.min(Math.ceil(rr / g) * g, c.w);
  }
  return (t >= b || l >= rr) ? null : { t, b, l, r: rr };
}
function inBrush(x, y, ix, iy) {
  const g = S.grid, r = S.radius;
  if (g > 1) { x = Math.floor(x / g) * g + (g >> 1); y = Math.floor(y / g) * g + (g >> 1); }
  const dx = x - ix, dy = y - iy;
  return S.shape === 1 ? dx * dx + dy * dy <= r * r : Math.abs(dx) <= r && Math.abs(dy) <= r;
}

/* ══════════ 칠하기 ══════════ */
function applyRegion(t, b, l, r, test) {
  const c = S.cap, W = c.w, off = +$('#sOff').value, k = S.brush;
  const w = r - l, eS = new Uint8Array((b - t) * w), vS = new Float32Array((b - t) * w);
  let hit = false;
  for (let y = t; y < b; y++) for (let x = l; x < r; x++) {
    const i = y * W + x, j = (y - t) * w + (x - l);
    if (!c.valid[i] || (test && !test(x, y))) { eS[j] = c.edit[i]; vS[j] = c.val[i]; continue; }
    hit = true;
    if (k === 'erase') { c.edit[i] = EDIT.ERASE; c.val[i] = 0; }
    else if (k === 'reset') { c.edit[i] = EDIT.NONE; c.val[i] = 0; }
    else if (k === 'scum') { c.edit[i] = EDIT.RAISE; c.val[i] = c.scumLevel; }
    else if (k === 'ignore') { c.edit[i] = EDIT.IGNORE; }
    else {                                    // ＋ 진하기 — '더하기'
      const d = c.draft[i];
      c.edit[i] = EDIT.RAISE;
      c.val[i] = (Number.isNaN(d) ? c.baseLevel : d) + off;
    }
    eS[j] = c.edit[i]; vS[j] = c.val[i];
  }
  if (!hit) return;
  R.updateRect(l, t, w, b - t, eS, vS);
  markDirty(true);
}

function applyMask(mk) {
  applyRegion(mk.t, mk.b, mk.l, mk.r, (x, y) => mk.m[(y - mk.t) * mk.W + (x - mk.l)] === 1);
}

function strokeBegin() { S.pre = { e: S.cap.edit.slice(), v: S.cap.val.slice() }; }
function strokeEnd() {
  if (!S.pre) return;
  const c = S.cap, W = c.w, H = c.h, pre = S.pre; S.pre = null;
  let t = H, b = -1, l = W, r = -1;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const i = y * W + x;
    if (c.edit[i] !== pre.e[i] || c.val[i] !== pre.v[i]) {
      if (y < t) t = y; if (y > b) b = y; if (x < l) l = x; if (x > r) r = x;
    }
  }
  if (b < 0) return;
  b++; r++;
  const w = r - l, e = new Uint8Array((b - t) * w), v = new Float32Array((b - t) * w);
  for (let y = t; y < b; y++) for (let x = l; x < r; x++) {
    const i = y * W + x, j = (y - t) * w + (x - l);
    e[j] = pre.e[i]; v[j] = pre.v[i];
  }
  S.undo.push({ t, b, l, r, e, v }); S.redo = [];
  if (S.undo.length > 60) S.undo.shift();
}

function snapshot(t, b, l, r) {
  const c = S.cap, W = c.w, w = r - l;
  const e = new Uint8Array((b - t) * w), v = new Float32Array((b - t) * w);
  for (let y = t; y < b; y++) for (let x = l; x < r; x++) {
    const i = y * W + x, j = (y - t) * w + (x - l);
    e[j] = c.edit[i]; v[j] = c.val[i];
  }
  return { t, b, l, r, e, v };
}
function restore(s) {
  const c = S.cap, W = c.w, w = s.r - s.l;
  for (let y = s.t; y < s.b; y++) for (let x = s.l; x < s.r; x++) {
    const i = y * W + x, j = (y - s.t) * w + (x - s.l);
    c.edit[i] = s.e[j]; c.val[i] = s.v[j];
  }
  R.updateRect(s.l, s.t, w, s.b - s.t, s.e, s.v);
}
function undo() { if (!S.undo.length) return; const s = S.undo.pop(); S.redo.push(snapshot(s.t, s.b, s.l, s.r)); restore(s); markDirty(true); render(); }
function redo() { if (!S.redo.length) return; const s = S.redo.pop(); S.undo.push(snapshot(s.t, s.b, s.l, s.r)); restore(s); markDirty(true); render(); }

/* ══════════ 마우스 ══════════ */
function bindCanvas() {
  const wrap = $('#wrap');

  wrap.addEventListener('mousemove', e => {
    S.mouse = { cx: e.clientX, cy: e.clientY, img: toImg(e) };
    showCursor(S.mouse.img);
    if (S.pan) {
      S.view.x0 = S.pan.x0 - (e.clientX - S.pan.cx) / S.view.scale;
      S.view.y0 = S.pan.y0 - (e.clientY - S.pan.cy) / S.view.scale;
      return render();
    }
    if (S.drag) {
      const p = S.mouse.img;
      if (S.tool === 'brush') { const bx = brushBox(p.x, p.y); if (bx) applyRegion(bx.t, bx.b, bx.l, bx.r, (x, y) => inBrush(x, y, p.x, p.y)); }
      else if (S.tool === 'lasso') {
        const last = S.path[S.path.length - 1];
        if (Math.abs(p.x - last.x) + Math.abs(p.y - last.y) > 1) S.path.push(p);
      }
    }
    render();
  });

  wrap.addEventListener('mouseleave', () => { S.mouse = null; $('#cursor').textContent = ''; render(); });

  wrap.addEventListener('mousedown', e => {
    if (e.target.id === 'handle') return;
    if (e.button === 1 || e.ctrlKey || e.metaKey || S.space) {
      S.pan = { cx: e.clientX, cy: e.clientY, x0: S.view.x0, y0: S.view.y0 };
      e.preventDefault(); return;
    }
    if (e.button !== 0) return;
    const p = toImg(e);
    if (S.tool === 'poly') {
      if (!S.poly) { S.poly = []; strokeBegin(); }
      S.poly.push(p);
      return render();
    }
    S.drag = true;
    strokeBegin();
    if (S.tool === 'brush') { const bx = brushBox(p.x, p.y); if (bx) applyRegion(bx.t, bx.b, bx.l, bx.r, (x, y) => inBrush(x, y, p.x, p.y)); }
    else if (S.tool === 'lasso') S.path = [p];
    else if (S.tool === 'rect') S.rect0 = p;
    render();
  });

  wrap.addEventListener('dblclick', () => { if (S.tool === 'poly') closePoly(); });

  window.addEventListener('mouseup', () => {
    if (S.pan) { S.pan = null; return; }
    if (!S.drag) return;
    S.drag = false;
    if (S.tool === 'lasso' && S.path && S.path.length > 2) {
      const mk = polyMask(S.path); if (mk) applyMask(mk);
      S.path = null;
    } else if (S.tool === 'rect' && S.rect0 && S.mouse) {
      const [t, b, l, r] = snapRect(S.rect0.y, S.mouse.img.y, S.rect0.x, S.mouse.img.x);
      applyRegion(t, b, l, r, null);
      S.rect0 = null;
    }
    strokeEnd();
    render();
  });

  wrap.addEventListener('wheel', e => {
    e.preventDefault();
    const b = wrap.getBoundingClientRect();
    const mx = e.clientX - b.left, my = e.clientY - b.top;
    const ix = S.view.x0 + mx / S.view.scale, iy = S.view.y0 + my / S.view.scale;
    S.view.scale = Math.min(Math.max(S.view.scale * (e.deltaY < 0 ? 1.2 : 1 / 1.2), 0.1), 80);
    S.view.x0 = ix - mx / S.view.scale;
    S.view.y0 = iy - my / S.view.scale;
    render();
  }, { passive: false });
}

function closePoly() {
  if (S.poly && S.poly.length > 2) { const mk = polyMask(S.poly); if (mk) applyMask(mk); }
  S.poly = null; strokeEnd(); render();
}

function bindSplit() {
  const h = $('#handle'), wrap = $('#wrap');
  let on = false;
  h.addEventListener('mousedown', e => { on = true; e.preventDefault(); e.stopPropagation(); });
  window.addEventListener('mousemove', e => {
    if (!on) return;
    const b = wrap.getBoundingClientRect();
    S.split = Math.min(Math.max((e.clientX - b.left) / b.width, 0), 1);
    render();
  });
  window.addEventListener('mouseup', () => { on = false; });
}

function showCursor(p) {
  const c = S.cap;
  if (!c || p.x < 0 || p.y < 0 || p.x >= c.w || p.y >= c.h) return $('#cursor').textContent = '';
  const i = p.y * c.w + p.x, d = c.draft[i], e = c.edit[i];
  // 손 안 댄 화소는 임계값 위일 때만 값이 남는다
  const keep = Number.isFinite(d) && d > S.thresh;
  const lab = e === 1 ? NaN : e === 2 ? c.val[i] : (keep ? d : NaN);
  const f = v => Number.isNaN(v) ? '없음' : (v >= 0 ? '+' : '') + v.toFixed(3);
  const tag = ['', ' ← 지움', ' ← 진하기 조정', ' ← 판단 불가'][e];
  const bad = c.valid[i] ? '' : '  ⚠ 신뢰불가 (붓이 안 닿음)';
  $('#cursor').textContent =
    `(${p.x}, ${p.y})   초안 ${f(d)}  →  내 라벨 ${f(lab)}${tag}${bad}`;
}

/* ══════════ 저장 ══════════ */
function markDirty(v) {
  S.dirty = v;
  const b = $('#dirtyBadge');
  b.textContent = v ? '저장 안 됨' : (S.cap?.saved ? '저장됨' : '새 라벨');
  b.classList.toggle('dirty', v);
  counts();
}
function counts() {
  const c = S.cap; if (!c) return;
  const n = [0, 0, 0, 0];
  for (let i = 0; i < c.edit.length; i++) n[c.edit[i]]++;
  for (let k = 0; k < 4; k++) $('#cnt' + k).textContent = n[k].toLocaleString();
}
async function save(silent) {
  if (!S.cap) return;
  const c = S.cap;
  const body = new Uint8Array(c.edit.length + c.val.byteLength);
  body.set(c.edit, 0);
  body.set(new Uint8Array(c.val.buffer), c.edit.length);
  const r = await fetch(`/api/cap/${S.date}/${c.cid}/save?thresh=${S.thresh}`, { method: 'POST', body });
  if (!r.ok) return toast('저장 실패');
  const j = await r.json();
  c.saved = true;
  S.caps[S.idx].done = true;
  S.caps[S.idx].edited = (+j.counts['1']) + (+j.counts['2']) + (+j.counts['3']);
  markDirty(false); buildCapList();
  if (!silent) toast('저장됨');
}
let tT;
function toast(m) {
  const t = $('#toast'); t.textContent = m; t.classList.remove('hidden');
  clearTimeout(tT); tT = setTimeout(() => t.classList.add('hidden'), 1300);
}

/* ══════════ UI ══════════ */
function setBrush(k) {
  S.brush = k;
  document.querySelectorAll('.brush').forEach(b => {
    const on = b.dataset.k === k;
    b.classList.toggle('on', on);
    b.style.background = on ? BRUSH[k].col : '';
  });
  $('#brushExplain').innerHTML = BRUSH[k].ex;
  $('#offBox').style.opacity = k.startsWith('off') ? 1 : .35;
  if (k.startsWith('off') && S.cap) { $('#sOff').value = S.cap.offsets[+k[3] - 1]; syncSliders(); }
  render();
}
function setTool(t) {
  S.tool = t; S.poly = null; S.path = null; S.rect0 = null;
  document.querySelectorAll('.rtool[data-t]').forEach(b => b.classList.toggle('on', b.dataset.t === t));
  $('#rowShape').style.opacity = (t === 'brush' || t === 'rect') ? 1 : .35;
  $('#hint').textContent = HINT[t] || '';
  render();
}
function syncSliders() {
  S.radius = +$('#sRad').value;
  $('#vRad').textContent = S.radius;
  const o = +$('#sOff').value;
  $('#vOff').textContent = (o >= 0 ? '+' : '') + o.toFixed(3);
  $('#vMax').textContent = (+$('#sMax').value).toFixed(2);
  $('#vAlpha').textContent = $('#sAlpha').value;
  const th = +$('#sThresh').value;
  $('#vThresh').textContent = (th >= 0 ? '+' : '') + th.toFixed(3);
}

function buildUI() {
  const list = $('#brushList');
  for (const [k, b] of Object.entries(BRUSH)) {
    const el = document.createElement('button');
    el.className = 'brush'; el.dataset.k = k;
    el.innerHTML = `<i style="background:${b.col}"></i><span>${b.name}</span><kbd>${b.key.toUpperCase()}</kbd>`;
    el.onclick = () => setBrush(k);
    list.appendChild(el);
  }
  document.querySelectorAll('.rtool[data-t]').forEach(b => b.onclick = () => setTool(b.dataset.t));
  const seg = (id, cb) => $(id).querySelectorAll('button').forEach(b => b.onclick = () => {
    $(id).querySelectorAll('button').forEach(x => x.classList.remove('on'));
    b.classList.add('on'); cb(+b.dataset.v);
  });
  seg('#segShape', v => { S.shape = v; render(); });
  seg('#segGrid', v => { S.grid = v; render(); });
  ['#sRad', '#sOff', '#sMax', '#sAlpha', '#sThresh'].forEach(id =>
    $(id).addEventListener('input', () => { S.thresh = +$('#sThresh').value; syncSliders(); render(); }));
  $('#swTint').onchange = render;
  $('#btnPrev').onclick = () => loadCap(S.idx - 1);
  $('#btnNext').onclick = () => loadCap(S.idx + 1);
  $('#btnSave').onclick = () => save();
  $('#btnUndo').onclick = undo;
  $('#btnRedo').onclick = redo;
  $('#btnFit').onclick = fit;
  $('#btnBack').onclick = async () => {
    if (S.dirty) await save(true);
    $('#work').classList.add('hidden'); $('#picker').classList.remove('hidden'); boot();
  };
  $('#btnHelp').onclick = () => $('#help').classList.remove('hidden');
  $('#btnHelpClose').onclick = () => $('#help').classList.add('hidden');
  $('#help').onclick = e => { if (e.target.id === 'help') $('#help').classList.add('hidden'); };

  const TOOLKEY = { b: 'brush', l: 'lasso', p: 'poly', m: 'rect' };
  addEventListener('keydown', e => {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
    if (e.key === ' ') { S.space = true; e.preventDefault(); return; }
    if (e.ctrlKey || e.metaKey) {
      const k = e.key.toLowerCase();
      if (k === 's') { e.preventDefault(); save(); }
      if (k === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo(); }
      return;
    }
    const k = e.key.toLowerCase();
    if (k === 'arrowleft') loadCap(S.idx - 1);
    else if (k === 'arrowright') loadCap(S.idx + 1);
    else if (k === 'enter') closePoly();
    else if (k === 'escape') { S.poly = null; S.path = null; S.rect0 = null; S.pre = null; render(); }
    else if (k === '\\') { if (!S.peek) { S.peek = true; render(); } }
    else if (k === 'f') fit();
    else if (k === '?' || k === '/') $('#help').classList.toggle('hidden');
    else if (k === '[') { $('#sRad').value = Math.max(1, S.radius - 4); syncSliders(); render(); }
    else if (k === ']') { $('#sRad').value = Math.min(90, S.radius + 4); syncSliders(); render(); }
    else if (TOOLKEY[k]) setTool(TOOLKEY[k]);
    else for (const [n, b] of Object.entries(BRUSH)) if (b.key === k) setBrush(n);
  });
  addEventListener('keyup', e => {
    if (e.key === ' ') S.space = false;
    if (e.key === '\\') { S.peek = false; render(); }
  });
  addEventListener('beforeunload', e => { if (S.dirty) { e.preventDefault(); e.returnValue = ''; } });
}

buildUI(); setBrush('erase'); setTool('brush'); boot();
