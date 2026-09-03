/* 잔손 — DOM · 숫자 · 색.
 *
 * 색은 **여기서 정하지 않는다.** 등급 램프·기준선은 서버(greenalgae/service/grade.py)가
 * /api/config 로 내려준 `scale` 을 보고 계산할 뿐이다. 화면이 자기 눈금을 가지면
 * 진단 뷰어와 서비스가 서로 다른 자를 쓰게 된다 (docs/SERVICE.md). */
'use strict';

function $(id) { return document.getElementById(id); }
function el(tag, cls, html) {
  var n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html != null) n.innerHTML = html;
  return n;
}
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}
function clear(n) { while (n && n.firstChild) n.removeChild(n.firstChild); return n; }
function on(n, ev, fn) { if (n) n.addEventListener(ev, fn); }

function get(u) {
  return fetch(u).then(function (r) {
    if (!r.ok) throw new Error(u + ' → ' + r.status);
    return r.json();
  });
}
/** 스플래시에서 받은 이름 — 모든 POST 에 실려 작업 기록(web/api/audit.py)에 남는다. 로그인은 없다. */
function currentUser() {
  try { return localStorage.getItem('nuri-user') || ''; } catch (e) { return ''; }
}
/** POST JSON. 서버가 낸 오류 문구를 그대로 돌려준다 — 화면이 사유를 보여야 한다. */
function post(u, body) {
  return fetch(u, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Nuri-User': encodeURIComponent(currentUser()) },
    body: JSON.stringify(body || {}),
  }).then(function (r) { return r.json(); });
}
/* 곁 화면(라벨링·학습·뷰어)은 fetch 를 직접 부른다 — 같은 서버로 가는 모든 쓰기 요청에
   이름을 싣는다. 아니면 작업 기록에 「(이름 없음)」 으로 남는다 (web/api/audit.py). */
(function () {
  var raw = window.fetch;
  window.fetch = function (u, o) {
    o = o || {};
    var m = String(o.method || 'GET').toUpperCase();
    if (m !== 'GET' && m !== 'HEAD' && typeof u === 'string' && !/^https?:/i.test(u)) {
      var h = new Headers(o.headers || {});
      if (!h.has('X-Nuri-User')) h.set('X-Nuri-User', encodeURIComponent(currentUser()));
      o = Object.assign({}, o, { headers: h });
    }
    return raw.call(window, u, o);
  };
})();

/** 핫스팟 id 「H3」 → 화면 글 「3」. id 는 지시서·API 가 쓰므로 그대로 두고 보이는 것만 번호다. */
function hotNo(id) { return String(id || '').replace(/^H/, ''); }

/* ── 숫자 ────────────────────────────────────────────────────────── */
function ha(v) {
  if (v == null) return '—';
  return v < 10 ? v.toFixed(2) : v.toFixed(1);
}
function pct(v, nd) { return v == null ? '—' : (v * 100).toFixed(nd == null ? 0 : nd) + '%'; }
function signed(v, nd) {
  if (v == null) return '—';
  var s = v.toFixed(nd == null ? 1 : nd);
  return (v > 0 ? '+' : '') + s;
}
function fixVal(v, scale) {
  if (v == null) return '—';
  var nd = scale && scale.range && Number.isInteger(scale.range[1]) ? 0 : 2;
  return v.toFixed(nd);
}

var WD = ['일', '월', '화', '수', '목', '금', '토'];
function ymd(d) { return d.slice(0, 4) + '.' + d.slice(4, 6) + '.' + d.slice(6); }
function md(d) { return +d.slice(4, 6) + '.' + +d.slice(6); }
function weekday(d) {
  var t = new Date(+d.slice(0, 4), +d.slice(4, 6) - 1, +d.slice(6));
  return WD[t.getDay()];
}
function hm(iso) { return iso ? String(iso).slice(11, 16) : ''; }
function nowStamp() {
  var t = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; };
  return p(t.getMonth() + 1) + '.' + p(t.getDate()) + '.(' + WD[t.getDay()] + ') '
       + p(t.getHours()) + ':' + p(t.getMinutes());
}

/* ── 색 ──────────────────────────────────────────────────────────── */
function hex2rgb(h) {
  return [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
}
function rgb2hex(c) {
  return '#' + c.map(function (x) {
    return ('0' + Math.round(Math.max(0, Math.min(255, x))).toString(16)).slice(-2);
  }).join('');
}
/** 0~1 → 램프 색. 정지점은 서버가 준 것(grade.RAMP)을 그대로 보간한다. */
function rampAt(t, ramp) {
  t = Math.max(0, Math.min(1, t));
  for (var i = 1; i < ramp.length; i++) {
    if (t <= ramp[i][0]) {
      var a = ramp[i - 1], b = ramp[i];
      var f = (t - a[0]) / Math.max(b[0] - a[0], 1e-9);
      var ca = hex2rgb(a[1]), cb = hex2rgb(b[1]);
      return rgb2hex([0, 1, 2].map(function (k) { return ca[k] + (cb[k] - ca[k]) * f; }));
    }
  }
  return ramp[ramp.length - 1][1];
}
/** 판정값 → 색 (고정 구간 기준. 날짜가 달라도 같은 값이면 같은 색이다). */
function valueHex(v, scale, ramp) {
  var lo = scale.range[0], hi = scale.range[1];
  return rampAt((v - lo) / Math.max(hi - lo, 1e-9), ramp);
}
/** 등급 0~4 → 대표 색. 기준선 사이의 한가운데를 램프에서 집는다. */
function gradeHex(g, scale, ramp) {
  var ts = scale.ticks.map(function (t) { return t.t; });
  var lo = g === 0 ? 0 : ts[g - 1];
  var hi = g >= ts.length ? 1 : ts[g];
  return rampAt((lo + hi) / 2, ramp);
}

/* ── 품질 4단계 ──────────────────────────────────────────────────── */
var QC = ['#1787FF', '#4DBD78', '#F29D52', '#E52B27'];   /* 기상청 대기질 범례 그대로 */
var QN = ['좋음', '보통', '나쁨', '매우나쁨'];

/**
 * 값 → 0~3 등급 (좋음·보통·나쁨·매우나쁨).
 *
 * `th` 는 **언제나 좋은 쪽에서 나쁜 쪽 순서**의 경계 셋이다. 지표마다 방향이
 * 달라서(물가 편중은 작을수록 좋고, 겹침 장수는 클수록 좋다) `higherBetter` 로 가른다.
 *
 *   qLevel(0.30, [0.15, 0.25, 0.40], false) → 2  물가 편중 30% = 나쁨
 *   qLevel(14,   [15,   12,   8   ], true ) → 1  겹침 14장   = 보통
 *
 * 등급 이름·색을 기상청 대기질과 같은 어휘로 쓰는 것은 의도다 — 상황실이 이미
 * 아는 말이라 따로 설명할 것이 없다.
 */
function qLevel(v, th, higherBetter) {
  if (v == null) return null;
  var n = 0;
  for (var i = 0; i < th.length; i++) {
    if (higherBetter ? v < th[i] : v > th[i]) n++;
  }
  return Math.min(3, n);
}
