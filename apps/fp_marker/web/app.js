// 오탐 표시 도구
//
// 부드러움의 핵심 = **팬/줌에 서버를 부르지 않는다.**
//   base   : 전체를 한 번 받아 둔 축소본. 팬/줌은 이 위에서 로컬 변환만 한다.
//   hi     : 확대해서 멈췄을 때만 그 영역을 원본 해상도로 받아 겹친다.
//   marks  : 클라이언트 캔버스. 칠하면 즉시 보이고, 서버 저장은 뒤에서 따로 한다.
const $ = (s) => document.querySelector(s);
const cv = $("#cv"), ctx = cv.getContext("2d");

const BASE_SIDE = 2048;      // 전체 축소본 긴 변
const MARK_SIDE = 4096;      // 마크 캔버스 긴 변 (원본보다 작아도 브러시엔 충분)
const COL = { 1: "#ff3c3c", 2: "#ffa000", 3: "#b464ff", 4: "#00c8ff", 5: "#ffff00", 6: "#3cff78" };

let DATES = [], KINDS = {}, cur = null, meta = null;
let view = { x: 0, y: 0, scale: 1 };          // 원본좌표 좌상단 + 배율
let kind = 5, radius = 14;
let base = null, baseScale = 1;               // 축소본과 그 배율(축소본px / 원본px)
let hi = null, hiRect = null;                 // 고해상도 조각과 그 원본좌표 범위
let mk = null, mkCtx = null, mkScale = 1;     // 마크 캔버스
let W = 0, H = 0, need = false;

// ── 렌더 ────────────────────────────────────────────────────────────────
function draw() {
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = "#0c0e13";
  ctx.fillRect(0, 0, cv.width, cv.height);
  if (!meta) return;
  const s = view.scale;
  ctx.setTransform(s, 0, 0, s, -view.x * s, -view.y * s);   // 원본좌표계로 그린다
  ctx.imageSmoothingEnabled = s < 1;

  if (base) ctx.drawImage(base, 0, 0, W, H);
  if (hi && hiRect) ctx.drawImage(hi, hiRect.x, hiRect.y, hiRect.w, hiRect.h);
  if (mk && $("#L_marks").checked) {
    ctx.globalAlpha = 0.75;
    ctx.drawImage(mk, 0, 0, W, H);
    ctx.globalAlpha = 1;
  }
  ctx.setTransform(1, 0, 0, 1, 0, 0);

  $("#hud").textContent =
    `${cur || "-"}  ·  x ${Math.round(view.x)} y ${Math.round(view.y)}  ·  ` +
    `${(s * 100).toFixed(0)}%  ·  1px = ${(meta ? meta.GSD_cm / s : 0).toFixed(1)}cm  ·  ` +
    `${hi ? "고해상도" : "축소본"}  ·  브러시 ${kind ? KINDS[kind] : "지우개"} ` +
    `${radius}px ≈ ${meta ? (Math.max(1, radius / s) * meta.GSD_cm / 100).toFixed(1) : 0}m` +
    `${$("#fillmode") && $("#fillmode").checked ? "  ·  [채우기 모드]" : ""}`;
}

let raf = 0, rafFb = 0;
function invalidate() {
  if (raf) return;
  raf = requestAnimationFrame(() => { raf = 0; clearTimeout(rafFb); rafFb = 0; draw(); });
  // 탭이 백그라운드면 rAF 가 멈춘다 — 그때도 화면이 갱신되도록 폴백을 건다
  if (!rafFb) rafFb = setTimeout(() => { rafFb = 0; if (raf) { cancelAnimationFrame(raf); raf = 0; draw(); } }, 300);
}

function fit() {
  cv.width = Math.max(320, cv.clientWidth || 0);
  cv.height = Math.max(240, cv.clientHeight || 0);
  invalidate();
}
addEventListener("resize", fit);

// ── 서버에서 받아오기 ───────────────────────────────────────────────────
function layers() {
  const L = [];
  if ($("#L_water").checked) L.push("water");
  if ($("#L_m2").checked) L.push("m2");
  if ($("#L_vwater").checked) L.push("vwater");
  if ($("#L_wline").checked) L.push("wline");
  if ($("#L_vdim").checked) L.push("vdim");
  const r = document.querySelector('input[name=idx]:checked');
  if (r && r.value) L.push(r.value);           // 지수는 한 번에 하나만
  return L.join(",");
}
// 바탕 = 드론 정사영상 / 브이월드 위성 / 브이월드 일반지도 (모두 같은 격자)
const bgNow = () => (document.querySelector('input[name=bg]:checked') || {}).value || "rgb";
const qNow = () => parseFloat($("#thr").value) || 0;   // 식① 을 표시할 상위 %

function loadImg(url) {
  return new Promise((res, rej) => {
    const im = new Image();
    im.onload = () => res(im); im.onerror = rej; im.src = url;
  });
}

async function loadBase() {
  $("#busy").classList.add("on");
  const out = BASE_SIDE;
  base = await loadImg(`/api/tile?date=${cur}&x=0&y=0&w=${W}&h=${H}&out=${out}` +
                       `&layers=${layers()}&q=${qNow()}&cmax=57&view=1&bg=${bgNow()}`);
  baseScale = out / Math.max(W, H);
  hi = null; hiRect = null;
  $("#busy").classList.remove("on");
  invalidate();
}

let hiTimer = null, hiSeq = 0;
function scheduleHi() {
  clearTimeout(hiTimer);
  hi = null; invalidate();                       // 이동 중엔 축소본만
  if (view.scale <= baseScale * 1.2) return;     // 축소본으로 충분하면 안 부른다
  hiTimer = setTimeout(loadHi, 350);
}
async function loadHi() {
  const my = ++hiSeq;
  const w = Math.ceil(cv.width / view.scale), h = Math.ceil(cv.height / view.scale);
  const x = Math.max(0, Math.floor(view.x)), y = Math.max(0, Math.floor(view.y));
  const ww = Math.min(w, W - x), hh = Math.min(h, H - y);
  if (ww < 4 || hh < 4) return;
  const out = Math.min(2400, Math.max(cv.width, cv.height));
  $("#busy").classList.add("on");
  try {
    const im = await loadImg(`/api/tile?date=${cur}&x=${x}&y=${y}&w=${ww}&h=${hh}&out=${out}` +
                             `&layers=${layers()}&q=${qNow()}&cmax=57&bg=${bgNow()}`);
    if (my !== hiSeq) return;
    hi = im; hiRect = { x, y, w: ww, h: hh };
    invalidate();
  } catch (e) { /* 무시 */ }
  finally { if (my === hiSeq) $("#busy").classList.remove("on"); }
}

// ── 마크 캔버스 ─────────────────────────────────────────────────────────
async function loadMarks() {
  mk = document.createElement("canvas");
  mkScale = Math.min(1, MARK_SIDE / Math.max(W, H));
  mk.width = Math.round(W * mkScale); mk.height = Math.round(H * mkScale);
  mkCtx = mk.getContext("2d", { willReadFrequently: false });
  try {
    const im = await loadImg(`/api/marks?date=${cur}&side=${MARK_SIDE}`);
    // 서버는 유형값(1~5)을 회색조로 준다 → 색으로 칠해 넣는다
    const t = document.createElement("canvas");
    t.width = im.width; t.height = im.height;
    const tc = t.getContext("2d", { willReadFrequently: true });
    tc.drawImage(im, 0, 0);
    const d = tc.getImageData(0, 0, t.width, t.height);
    const p = d.data;
    for (let i = 0; i < p.length; i += 4) {
      const v = p[i];
      if (v >= 1 && v <= 6) {
        const c = COL[v];
        p[i] = parseInt(c.slice(1, 3), 16);
        p[i + 1] = parseInt(c.slice(3, 5), 16);
        p[i + 2] = parseInt(c.slice(5, 7), 16);
        p[i + 3] = 255;
      } else { p[i + 3] = 0; }
    }
    tc.putImageData(d, 0, 0);
    mkCtx.drawImage(t, 0, 0, mk.width, mk.height);
  } catch (e) { /* 마크 없음 */ }
  invalidate();
}

const srcR = () => Math.max(1, radius / view.scale);   // 화면 굵기 → 원본 반지름

function paintLocal(sx, sy) {
  if (!mkCtx) return;
  const r = srcR() * mkScale;
  mkCtx.globalCompositeOperation = kind === 0 ? "destination-out" : "source-over";
  mkCtx.fillStyle = kind === 0 ? "#000" : COL[kind];
  mkCtx.beginPath();
  mkCtx.arc(sx * mkScale, sy * mkScale, Math.max(1, r), 0, 7);
  mkCtx.fill();
  mkCtx.globalCompositeOperation = "source-over";
}

// ── 입력 ────────────────────────────────────────────────────────────────
const toSrc = (mx, my) => [view.x + mx / view.scale, view.y + my / view.scale];
let panning = false, painting = false, last = null, buf = [], lastPt = null;

cv.addEventListener("contextmenu", e => e.preventDefault());
cv.addEventListener("pointerdown", (e) => {
  cv.setPointerCapture(e.pointerId);
  if (e.button === 2 || e.shiftKey) { panning = true; last = [e.clientX, e.clientY]; }
  else if (e.button === 0) {
    if ($("#fillmode").checked) { doFill(e); return; }
    painting = true; buf = []; lastPt = null; stroke(e);
  }
});
cv.addEventListener("pointermove", (e) => {
  if (panning) {
    view.x -= (e.clientX - last[0]) / view.scale;
    view.y -= (e.clientY - last[1]) / view.scale;
    last = [e.clientX, e.clientY];
    clampView(); invalidate(); scheduleHi();
  } else if (painting) stroke(e);
});
addEventListener("pointerup", () => {
  if (painting) { painting = false; flush(); }
  panning = false;
});

function stroke(e) {
  const r = cv.getBoundingClientRect();
  const [sx, sy] = toSrc(e.clientX - r.left, e.clientY - r.top);
  // 마우스가 빨리 움직여도 끊기지 않게 이전 점과 사이를 채운다
  if (lastPt) {
    const d = Math.hypot(sx - lastPt[0], sy - lastPt[1]);
    const step = Math.max(1, srcR() * 0.6);
    const n = Math.min(60, Math.floor(d / step));
    for (let i = 1; i <= n; i++) {
      const t = i / (n + 1);
      const px = lastPt[0] + (sx - lastPt[0]) * t, py = lastPt[1] + (sy - lastPt[1]) * t;
      paintLocal(px, py); buf.push([Math.round(px), Math.round(py)]);
    }
  }
  paintLocal(sx, sy); buf.push([Math.round(sx), Math.round(sy)]);
  lastPt = [sx, sy];
  invalidate();
  if (buf.length > 400) flush();
}

async function doFill(e) {
  const r = cv.getBoundingClientRect();
  const [sx, sy] = toSrc(e.clientX - r.left, e.clientY - r.top);
  $("#busy").classList.add("on");
  const res = await (await fetch("/api/fill", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ date: cur, kind, x: Math.round(sx), y: Math.round(sy) })
  })).json();
  $("#busy").classList.remove("on");
  if (!res.ok) { alert(res.reason || res.error || "채우기 실패"); return; }
  await loadMarks();                      // 서버가 채운 결과를 다시 받아 온다
}

function flush() {
  if (!buf.length || !cur) return;
  const pts = buf; buf = [];
  // 저장은 뒤에서 — 화면은 이미 칠해져 있으므로 기다리지 않는다
  fetch("/api/paint", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ date: cur, kind, r: Math.round(srcR()), pts })
  }).catch(() => {});
}

cv.addEventListener("wheel", (e) => {
  e.preventDefault();
  const r = cv.getBoundingClientRect();
  const mx = e.clientX - r.left, my = e.clientY - r.top;
  const [sx, sy] = toSrc(mx, my);
  const f = Math.pow(1.0015, -e.deltaY);            // 부드러운 연속 줌
  view.scale = Math.min(6, Math.max(baseScale * 0.6, view.scale * f));
  view.x = sx - mx / view.scale; view.y = sy - my / view.scale;
  clampView(); invalidate(); scheduleHi();
}, { passive: false });

function clampView() {
  const w = cv.width / view.scale, h = cv.height / view.scale;
  view.x = Math.max(-w * 0.25, Math.min(W - w * 0.75, view.x));
  view.y = Math.max(-h * 0.25, Math.min(H - h * 0.75, view.y));
}

addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT") return;
  if (e.key === "e" || e.key === "E") setKind(0);
  else if ("123456".includes(e.key)) setKind(+e.key);
  else if (e.key === "f" || e.key === "F") { const b = $("#fillmode"); b.checked = !b.checked; invalidate(); }
  else if (e.key === "Escape") { $("#fillmode").checked = false; invalidate(); }
  else if (e.key === "[") { radius = Math.max(3, radius - 3); syncRad(); }
  else if (e.key === "]") { radius = Math.min(80, radius + 3); syncRad(); }
});
function syncRad() { $("#rad").value = radius; $("#radv").textContent = radius; invalidate(); }

function setKind(k) {
  kind = k;
  document.querySelectorAll("#kinds button").forEach(b =>
    b.classList.toggle("on", +b.dataset.k === k));
  invalidate();
}

// ── 촬영일 전환 ─────────────────────────────────────────────────────────
async function pick(d) {
  cur = d["촬영일"]; meta = d;
  document.querySelectorAll("#dates button").forEach(b =>
    b.classList.toggle("on", b.textContent.startsWith(cur)));
  [H, W] = meta["격자"];
  fit();
  view.scale = Math.max(0.02, Math.min(cv.width / W, cv.height / H));
  view.x = 0; view.y = 0;
  hi = null; hiRect = null; base = null; invalidate();
  await Promise.all([loadBase(), loadMarks()]);
  loadStats();
}

async function loadStats() {
  if (!cur) return;
  const q = Math.max(0.5, qNow() || 10);
  const s = await (await fetch(`/api/stats?date=${cur}&q=${q}`)).json();
  if (s.error) { $("#stats").textContent = s.error; return; }
  const fp = s["오탐"] || {}, hit = s["정답률"] || {};
  const names = [...new Set([...Object.keys(fp), ...Object.keys(hit)])];
  const g = (v) => v == null ? "—" : Number(v).toFixed(2) + "%";
  const esc = (v) => String(v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const lowFp = s["오탐대상화소"] < 100;
  let h = `<div class="score-head">
    <span>오탐구역 <b>${s["오탐대상화소"].toLocaleString()}px</b></span>
    <span>정답구역 <b>${s["정답대상화소"].toLocaleString()}px</b></span>
    <span>물 밖 제외 <b>${(s["물밖에 칠함"] || 0).toLocaleString()}px</b></span>
  </div>`;
  if (lowFp) h += `<div class="score-warn">오탐구역 표본이 100화소 미만입니다. 오탐률은 참고값이며 구역을 더 칠해야 합니다.</div>`;
  h += `<table class="score-table"><thead><tr><th>판정</th><th>오탐률 <small>낮을수록 좋음</small></th><th>정답률 <small>높을수록 좋음</small></th></tr></thead><tbody>`;
  for (const name of names) {
    const th = (s["모델 τ"] || {})[name];
    const counts = (s["평가화소"] || {})[name] || {};
    const detail = name === "식①" ? `상위 ${s["식① 상위%"]}%` : (th != null ? `τ ${th}` : "");
    const sample = `${(counts["오탐"] || 0).toLocaleString()} / ${(counts["정답"] || 0).toLocaleString()}px`;
    h += `<tr><td><b>${esc(name)}</b><small>${detail ? esc(detail) + ' · ' : ''}${sample}</small></td>` +
         `<td class="bad">${g(fp[name])}</td><td class="good">${g(hit[name])}</td></tr>`;
  }
  h += `</tbody></table>`;
  const missing = s["빠진 판정"] || [];
  if (missing.length) h += `<div class="score-missing"><b>결과 없음</b> ${missing.map(esc).join(' · ')}</div>`;
  $("#stats").innerHTML = h;
}

(async function init() {
  fit();
  const r = await (await fetch("/api/dates")).json();
  DATES = r.dates; KINDS = r.kinds; KINDS[0] = "지우개";

  // judges.json 이 더한 새 모델을 지수 목록에 붙인다 — index.html 은 고치지 않는다
  // (src/analysis/add_new_model.py 가 등재한다. 내장 3종은 이미 정적으로 있다)
  const have = new Set([...document.querySelectorAll('input[name=idx]')].map(e => e.value));
  const extra = (r.judges || []).filter(j => !have.has(j.key));
  if (extra.length) {
    const box = $("#idxsel");
    const hr = document.createElement("hr");
    hr.style.cssText = "border:0;border-top:1px solid #2a303b;margin:7px 0";
    box.appendChild(hr);
    extra.forEach(j => {
      const th = (j["상위%"] != null) ? `상위 ${j["상위%"]}%` : `τ ${j.tau ?? 0.5}`;
      const lab = document.createElement("label");
      lab.innerHTML = `<input type="radio" name="idx" value="${j.key}"> ` +
                      `★ ${j["이름"] || j.key} <span class="hint">(${th})</span>`;
      box.appendChild(lab);
    });
  }

  $("#dates").innerHTML = "";
  DATES.forEach(d => {
    const b = document.createElement("button");
    b.textContent = d["촬영일"]; b.className = d.marked ? "done" : "";
    b.onclick = () => pick(d);
    $("#dates").appendChild(b);
  });
  $("#kinds").innerHTML = "";
  [1, 2, 3, 4, 5, 6, 0].forEach(k => {
    const b = document.createElement("button");
    b.dataset.k = k;
    b.innerHTML = `<span class="dot" style="background:${COL[k] || "#888"}"></span>${k || "E"} ${KINDS[k]}`;
    b.onclick = () => setKind(k);
    $("#kinds").appendChild(b);
  });
  setKind(5);
  // 서버가 그려 주는 레이어는 바뀌면 바탕을 다시 받아야 한다
  ["L_water", "L_m2", "L_vwater", "L_wline", "L_vdim"].forEach(id =>
    $("#" + id).addEventListener("change", () => { loadBase(); scheduleHi(); }));
  document.querySelectorAll('input[name=idx]').forEach(r =>
    r.addEventListener("change", () => { loadBase(); scheduleHi(); }));
  // 바탕 교체 — 화면 위치·확대는 그대로 두고 그림만 갈아 끼운다 (번갈아 눌러 대조)
  document.querySelectorAll('input[name=bg]').forEach(r =>
    r.addEventListener("change", () => { loadBase(); scheduleHi(); }));
  $("#L_marks").addEventListener("change", invalidate);
  $("#thr").addEventListener("input", () => {
    const v = qNow();
    $("#thrv").textContent = v > 0 ? `상위 ${v}%` : "컬러맵";
    /* 채점 기준만 바뀐다 — 화면은 연속값이라 다시 안 그려도 된다 */
  });
  $("#rad").addEventListener("input", () => { radius = +$("#rad").value; syncRad(); });
  $("#fillmode").addEventListener("change", invalidate);
  cv.addEventListener("pointermove", () => {                 // 커서 모양으로 모드를 알린다
    cv.style.cursor = $("#fillmode").checked ? "cell" : "crosshair";
  });
  $("#refresh").onclick = loadStats;
  if (DATES.length) pick(DATES[0]);
})();
