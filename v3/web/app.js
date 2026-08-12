/* 녹조 오버레이 뷰어 — 배경 타일 위에 imageOverlay 를 얹기만 한다.
   서버가 PNG 를 EPSG:4326 으로 워핑해서 주고, 경계는 X-Bounds 헤더에 [w,s,e,n] 로 온다. */
'use strict';

var map, base = {}, curDate = null, layers = [], st = {}, fitted = false;
var mode = 'warp', shoreM = 0;

var MODE_NOTE = {
  warp:    'EPSG:4326 으로 다시 구운 뒤 얹습니다 — 기본값. V-World 위성 타일 대조 실측 '
         + '회전 −0.079°, 이동 3.8 m(산포 ±6.2 m 로 0 과 구분 안 됨).',
  maptool: 'map/run.py 와 같은 방식 — UTM 격자를 그대로 얹습니다. 값이 원본 그대로인 대신 '
         + '격자북과 진북이 어긋난 만큼 돌아갑니다(수렴각 −0.84° · 실측 회전 −0.356° · 모서리 32~42 m). '
         + 'map/ 화면과 똑같이 볼 때만 쓰십시오.'
};

function $(id) { return document.getElementById(id); }
function esc(s) {
  return String(s).replace(/[&<>"]/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
  });
}
function fmtDate(d) {
  return d.length === 8 ? d.slice(0, 4) + '-' + d.slice(4, 6) + '-' + d.slice(6) : d;
}
function say(m) { $('status').textContent = m; }

function tiles(kind) {
  var u = kind === 'sat'
    ? 'https://xdworld.vworld.kr/2d/Satellite/service/{z}/{x}/{y}.jpeg'
    : 'https://xdworld.vworld.kr/2d/Base/service/{z}/{x}/{y}.png';
  return L.tileLayer(u, { maxZoom: 19, attribution: 'V-World' });
}

/* ── 시작 ─────────────────────────────────────────────────── */
function init() {
  map = L.map('map', { zoomControl: true }).setView([36.436, 127.579], 13);
  base.sat = tiles('sat');
  base.plain = tiles('plain');
  base.sat.addTo(map);

  Array.prototype.forEach.call($('base').children, function (b) {
    b.onclick = function () {
      Array.prototype.forEach.call($('base').children, function (x) { x.classList.remove('on'); });
      b.classList.add('on');
      map.removeLayer(base.sat); map.removeLayer(base.plain);
      if (base[b.dataset.b]) base[b.dataset.b].addTo(map);
    };
  });
  $('mode-note').textContent = MODE_NOTE[mode];
  Array.prototype.forEach.call($('mode').children, function (b) {
    b.onclick = function () {
      if (mode === b.dataset.m) return;
      Array.prototype.forEach.call($('mode').children, function (x) { x.classList.remove('on'); });
      b.classList.add('on');
      mode = b.dataset.m;
      $('mode-note').textContent = MODE_NOTE[mode];
      redraw();
    };
  });
  $('shore').oninput = function () { $('shore-v').textContent = this.value + ' m'; };
  $('shore').onchange = function () { shoreM = +this.value; redraw(); };
  $('fit').onclick = fit;

  fetch('/api/dates').then(function (r) { return r.json(); }).then(function (j) {
    if (!j.dates.length) { say('sfm/<YYYYMMDD>/ 아래에 정사영상이 없습니다.'); return; }
    $('dates').innerHTML = j.dates.map(function (d) {
      return '<button class="date" data-d="' + d + '">' + fmtDate(d) + '</button>';
    }).join('');
    Array.prototype.forEach.call($('dates').children, function (b) {
      b.onclick = function () { pickDate(b.dataset.d); };
    });
    pickDate(j.dates[0]);
  }).catch(function () { say('서버에 연결하지 못했습니다.'); });
}

/* ── 촬영일 고르기 ────────────────────────────────────────── */
function pickDate(d) {
  if (curDate === d) return;
  curDate = d; fitted = false;
  Array.prototype.forEach.call($('dates').children, function (b) {
    b.classList.toggle('on', b.dataset.d === d);
  });
  Object.keys(st).forEach(function (k) {
    if (st[k].layer) map.removeLayer(st[k].layer);
    if (st[k].url) URL.revokeObjectURL(st[k].url);
  });
  st = {};

  say('레이어 목록을 읽는 중…');
  fetch('/api/layers?date=' + d).then(function (r) { return r.json(); }).then(function (j) {
    layers = j.layers;
    buildPanel();
    // 첫 화면 — 정사영상 한 장은 켜 둔다
    if (layers.length) toggle(layers[0].id, true);
    say(layers.length + '개 레이어 · 체크하면 지도에 올라갑니다.');
  });
}

function buildPanel() {
  $('layers').innerHTML = layers.map(function (ly) {
    var op = Math.round((ly.opacity != null ? ly.opacity : 1) * 100);
    return '' +
      '<div class="layer" id="ly-' + ly.id + '">' +
        '<div class="row">' +
          '<input type="checkbox" id="ck-' + ly.id + '">' +
          '<label class="name" for="ck-' + ly.id + '">' + esc(ly.label) + '</label>' +
        '</div>' +
        (ly.note ? '<p class="note">' + esc(ly.note) + '</p>' : '') +
        '<div class="op">' +
          '<input type="range" id="op-' + ly.id + '" min="0" max="100" value="' + op + '">' +
          '<span id="ov-' + ly.id + '">' + op + '%</span>' +
        '</div>' +
      '</div>';
  }).join('');

  layers.forEach(function (ly) {
    st[ly.id] = { opacity: ly.opacity != null ? ly.opacity : 1, layer: null, busy: false };
    $('ck-' + ly.id).onchange = function (e) { toggle(ly.id, e.target.checked); };
    $('op-' + ly.id).oninput = function (e) {
      var v = +e.target.value / 100;
      st[ly.id].opacity = v;
      $('ov-' + ly.id).textContent = e.target.value + '%';
      if (st[ly.id].layer) st[ly.id].layer.setOpacity(v);
    };
  });
}

/* ── 켜고 끄기 ────────────────────────────────────────────── */
function toggle(id, on) {
  var s = st[id];
  if (!s) return;
  $('ck-' + id).checked = on;
  if (!on) {
    if (s.layer) { map.removeLayer(s.layer); s.layer = null; }
    return;
  }
  if (s.layer) { s.layer.addTo(map); return; }
  if (s.busy) return;

  s.busy = true;
  $('ly-' + id).classList.add('busy');
  say('그리는 중… (' + (layers.find(function (l) { return l.id === id; }) || {}).label + ')');

  fetch('/api/layer?date=' + curDate + '&id=' + id + '&mode=' + mode + '&shore=' + shoreM)
    .then(function (r) {
      if (!r.ok) throw new Error('layer ' + r.status);
      var b = JSON.parse(r.headers.get('X-Bounds'));   // [w, s, e, n]
      // ⚠ 이 함수 안에서 `st` 라는 이름을 쓰면 전역 레이어 상태 `st` 를 가려
      //   맨 위 `st[id]` 가 호이스팅된 undefined 를 참조해 터진다.
      var hdr = r.headers.get('X-Stats');
      if (hdr) showStats(JSON.parse(hdr));
      return r.blob().then(function (bl) { return { b: b, u: URL.createObjectURL(bl) }; });
    })
    .then(function (o) {
      var bd = [[o.b[1], o.b[0]], [o.b[3], o.b[2]]];   // [[s,w],[n,e]]
      s.url = o.u;
      s.layer = L.imageOverlay(o.u, bd, { opacity: s.opacity, interactive: false });
      s.bounds = bd;
      if ($('ck-' + id).checked) s.layer.addTo(map);
      if (!fitted) { fitted = true; map.fitBounds(bd, { padding: [24, 24] }); }
      say('올렸습니다.');
    })
    .catch(function (e) { say('실패: ' + e.message); $('ck-' + id).checked = false; })
    .finally(function () { s.busy = false; $('ly-' + id).classList.remove('busy'); });
}

/* 방식을 바꾸면 켜져 있던 것만 다시 받아 온다 (지도 위치는 그대로 둔다) */
function redraw() {
  var on = Object.keys(st).filter(function (k) { return st[k].layer; });
  Object.keys(st).forEach(function (k) {
    if (st[k].layer) map.removeLayer(st[k].layer);
    if (st[k].url) URL.revokeObjectURL(st[k].url);
    st[k].layer = null; st[k].url = null; st[k].bounds = null;
  });
  if (!on.length) { say('방식을 ' + mode + ' 로 바꿨습니다.'); return; }
  on.forEach(function (k) { toggle(k, true); });
}

/* 물가 편중 — 1.0 이면 편중 없음. map-tool 은 3 이상을 경고로 본다. */
function showStats(st) {
  if (st.shore_ratio == null) { $('shore-stat').textContent = ''; return; }
  var r = st.shore_ratio;
  $('shore-stat').innerHTML =
    '상위 10% 판정의 <b>물가 편중 ' + r.toFixed(2) + '배</b>' +
    (r >= 3 ? ' — 경계 인공물 의심' : '') +
    ' · 표시 화소 ' + st.n.toLocaleString() +
    ' · 중앙 ' + st.median.toFixed(4);
  $('shore-stat').className = 'note' + (r >= 3 ? ' warn' : '');
}

function fit() {
  var b = null;
  Object.keys(st).forEach(function (k) {
    if (st[k].bounds && st[k].layer) b = b ? b.extend(st[k].bounds) : L.latLngBounds(st[k].bounds);
  });
  if (b) map.fitBounds(b, { padding: [24, 24] });
}

init();
