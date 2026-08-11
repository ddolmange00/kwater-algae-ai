/* 녹조 심각구역 지도 — 촬영일 · 레이어 · 겹침 비교 · 구역 상세
 *
 * 화면이 혼자 초기화되는 문제를 구조로 막는다 (이전 판의 실제 증상)
 *   ① 늦게 도착한 배경영상 응답이 map.fitBounds 로 시야를 되돌렸다
 *      → 구역을 이미 골랐거나 탭이 바뀌었으면 시야를 건드리지 않는다.
 *   ② 5초 폴링이 목록을 통째로 다시 그려 포커스·hover 가 날아갔다
 *      → 상태 서명(signature)이 바뀔 때만 다시 그린다.
 *   ③ 구역을 연달아 누르면 느린 예전 요청이 나중에 도착해 사진을 덮어썼다
 *      → 요청마다 토큰을 달고, 마지막 토큰만 화면에 반영한다. 결과는 캐시한다.
 */
'use strict';

var GRADE = {
  3: {n: '심각', c: '#dc2626'},
  2: {n: '경계', c: '#f59e0b'},
  1: {n: '관심', c: '#facc15'}
};

/* 판정 목록은 **서버(판정 레지스트리)에서 받는다**.
   여기 박아두면 `data/05_models/판정/` 에 새 판정을 넣어도 화면이 모른다. */
var SCORE_LAYERS = [];
var zoneLayerId = null;         // 지금 지도에 그려진 심각구역이 어느 판정 것인가

var map, satMap;
var base = {sat: null, plain: null}, baseCur = 'sat';
var rgbLayer = null, zonesLayer = null, cmpLayer = null;
var scoreLayers = {};           // id → {layer, on, opacity}
var cur = null, curMeta = null, selected = null;
var sig = '', cropToken = 0, cropCache = {}, satBounds = null, view = 'rgb';
var mapBounds = null, cmpToken = 0;

function $(id) { return document.getElementById(id); }
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
    return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c];
  });
}
function fmtDate(d) {
  return d.length === 8 ? d.slice(0, 4) + '-' + d.slice(4, 6) + '-' + d.slice(6) : d;
}
function tiles(kind) {
  var u = kind === 'sat'
    ? 'https://xdworld.vworld.kr/2d/Satellite/service/{z}/{x}/{y}.jpeg'
    : 'https://xdworld.vworld.kr/2d/Base/service/{z}/{x}/{y}.png';
  return L.tileLayer(u, {maxZoom: 19, attribution: 'V-World'});
}

/* ── 시작 ─────────────────────────────────────────────────── */
function init() {
  map = L.map('map', {zoomControl: true}).setView([36.436, 127.579], 13);
  base.sat = tiles('sat');
  base.plain = tiles('base');
  base.sat.addTo(map);

  buildPanel();
  $('btn-rescan').onclick = function () { fetch('/api/rescan').then(poll); };
  $('btn-pick').onclick = pickFolder;
  $('btn-add').onclick = addTyped;
  $('btn-retry-all').onclick = function () {
    fetch('/api/retry-failed').then(function () { sig = ''; poll(); });
  };
  $('watch-path').addEventListener('keydown', function (e) {
    if (e.key === 'Enter') addTyped();
  });
  $('btn-close').onclick = clearDetail;
  Array.prototype.forEach.call(document.querySelectorAll('.tabs-seg .seg'), function (b) {
    b.onclick = function () { setView(b.dataset.view); };
  });
  // 판정 목록을 먼저 받아 체크박스를 만든 뒤 상태를 읽는다
  fetch('/api/judges').then(function (r) { return r.json(); }).then(function (js) {
    SCORE_LAYERS = js.map(function (e) {
      return {id: e.id, name: e.label,
              note: (e.kind === '모델' ? '모델' : '식') + ' · 입력 ' + e.source +
                    (e.note ? ' · ' + e.note : '')};
    });
    buildScoreRows();
  }).catch(function () {}).finally(function () {
    poll();
    setInterval(poll, 5000);
  });
}

/* ── 레이어 패널 ──────────────────────────────────────────── */
function buildPanel() {
  $('panel-toggle').onclick = function () {
    var b = $('panel-body');
    b.hidden = !b.hidden;
    $('panel-toggle').classList.toggle('closed', b.hidden);
  };

  Array.prototype.forEach.call($('base-row').children, function (b) {
    b.onclick = function () {
      Array.prototype.forEach.call($('base-row').children, function (x) {
        x.classList.remove('on');
      });
      b.classList.add('on');
      baseCur = b.dataset.base;
      [base.sat, base.plain].forEach(function (l) {
        if (map.hasLayer(l)) map.removeLayer(l);
      });
      if (baseCur === 'sat') base.sat.addTo(map);
      if (baseCur === 'base') base.plain.addTo(map);
    };
  });

  bindRow($('layers').querySelector('[data-layer="rgb"]'), function (on, op) {
    if (rgbLayer) { rgbLayer.setOpacity(on ? op : 0); }
    if (on && !rgbLayer && cur) loadRgb(cur);
  });
  bindRow($('layers').querySelector('[data-layer="zones"]'), function (on) {
    if (!zonesLayer) return;
    if (on) zonesLayer.addTo(map); else map.removeLayer(zonesLayer);
    $('legend').hidden = !on;
  });

  var cmpRow = $('layers').querySelector('[data-layer="compare"]');
  bindRow(cmpRow, function (on) {
    $('cmp-ctl').hidden = !on;
    if (!on) { removeCmp(); } else { loadCompare(); }
  });
  ['cmp-a', 'cmp-b'].forEach(function (id) { $(id).onchange = loadCompare; });
  $('cmp-pct').oninput = function () {
    $('cmp-pct-v').textContent = this.value + '%';
  };
  $('cmp-pct').onchange = loadCompare;

  $('shore').oninput = function () { $('shore-v').textContent = this.value + ' m'; };
  $('shore').onchange = function () {
    SCORE_LAYERS.forEach(function (s) {           // 켜져 있는 판정을 전부 다시 그린다
      var st = scoreLayers[s.id];
      if (!st.on) return;
      if (st.layer) { map.removeLayer(st.layer); st.layer = null; }
      toggleScore(s.id, true, st.opacity);
    });
    loadCompare();
  };
}
function shoreM() { return $('shore').value; }

/* 판정 체크박스를 레지스트리 목록으로 만든다.
   ★ 심각구역은 **판정마다 다르다** — 어느 판정 기준으로 볼지 라디오로 고른다.
     이게 없으면 "NDCI 기준 구역"을 U-Net 위에 얹어 보게 되고 그건 비교가 아니라 착시다. */
function buildScoreRows() {
  var host = $('score-rows');
  host.innerHTML = '';
  SCORE_LAYERS.forEach(function (s) {
    var el = document.createElement('div');
    el.className = 'lrow';
    el.dataset.layer = s.id;
    el.title = s.note;
    el.innerHTML =
      '<input type="checkbox" title="이 판정을 지도에 겹쳐 본다">' +
      '<span class="lname">' + esc(s.name) + '</span>' +
      '<input type="radio" name="zone-basis" class="zb" value="' + s.id +
      '" title="심각구역 경계를 이 판정 기준으로 그린다">' +
      '<input type="range" class="op" min="0" max="100" value="75">';
    host.appendChild(el);
    scoreLayers[s.id] = {layer: null, on: false, opacity: 0.75};
    bindRow(el, function (on, op) { toggleScore(s.id, on, op); });
    el.querySelector('.zb').onchange = function () {
      if (this.checked) loadZones(cur, s.id);
    };
  });
  var sel = SCORE_LAYERS.map(function (s) {
    return '<option value="' + s.id + '">' + esc(s.name) + '</option>';
  }).join('');
  ['cmp-a', 'cmp-b'].forEach(function (id, k) {
    $(id).innerHTML = sel;
    if (SCORE_LAYERS[k]) $(id).value = SCORE_LAYERS[k === 0 ? 0 : 1].id;
  });
}

function bindRow(el, fn) {
  if (!el) return;
  var cb = el.querySelector('input[type=checkbox]');
  var rg = el.querySelector('input[type=range]');
  function fire() { fn(cb.checked, rg ? rg.value / 100 : 1); }
  cb.onchange = fire;
  if (rg) {
    rg.oninput = fire;
    rg.onclick = function (e) { e.preventDefault(); };   // 슬라이더가 체크를 토글하지 않게
  }
}

function toggleScore(id, on, op) {
  var st = scoreLayers[id];
  st.on = on; st.opacity = op;
  if (!on) {
    if (st.layer) { map.removeLayer(st.layer); st.layer = null; }
    updateScale();
    return;
  }
  if (st.layer) { st.layer.setOpacity(op); updateScale(); return; }
  if (!cur) return;
  var mine = cur;
  fetch('/api/layer?date=' + cur + '&name=' + id + '&shore=' + shoreM()).then(function (r) {
    if (!r.ok) throw new Error('layer');
    var b = JSON.parse(r.headers.get('X-Bounds'));
    var stat = JSON.parse(r.headers.get('X-Stats'));
    return r.blob().then(function (bl) { return {b: b, s: stat, u: URL.createObjectURL(bl)}; });
  }).then(function (o) {
    if (cur !== mine || !scoreLayers[id].on) return;
    var bd = [[o.b[0], o.b[1]], [o.b[2], o.b[3]]];
    st.layer = L.imageOverlay(o.u, bd, {opacity: st.opacity}).addTo(map);
    st.stats = o.s;
    updateScale();
  }).catch(function () {
    st.on = false;
    var cb = $('layers').querySelector('[data-layer="' + id + '"] input[type=checkbox]');
    if (cb) cb.checked = false;
    setMsg(id + ' 레이어 없음 — 이 촬영일은 예전 방식으로 산출됨');
  });
}

function updateScale() {
  var on = SCORE_LAYERS.filter(function (s) {
    return scoreLayers[s.id].on && scoreLayers[s.id].stats;
  });
  var el = $('scale');
  el.hidden = !on.length;
  el.innerHTML = on.map(function (s) {
    var t = scoreLayers[s.id].stats;
    var sr = t.shore_ratio;
    return '<div class="sc"><span>' + esc(s.name) + '</span>' +
      '<b>' + t.lo + ' – ' + t.hi + (t.unit ? ' ' + t.unit : '') + '</b>' +
      '<span class="dim">중앙 ' + t.median + ' · p95 ' + t.p95 + '</span>' +
      (sr ? '<span class="' + (sr >= 3 ? 'warn' : 'dim') + '">물가 편중 ' +
            sr.toFixed(1) + '배' + (sr >= 3 ? ' — 경계 오탐 의심' : '') + '</span>' : '') +
      '</div>';
  }).join('');
}

function removeCmp() {
  if (cmpLayer) { map.removeLayer(cmpLayer); cmpLayer = null; }
  $('cmp-stats').innerHTML = '';
}

function loadCompare() {
  var box = $('layers').querySelector('[data-layer="compare"] input[type=checkbox]');
  if (!box.checked || !cur) return;
  var a = $('cmp-a').value, b = $('cmp-b').value, p = $('cmp-pct').value;
  if (a === b) { $('cmp-stats').innerHTML = '<div class="warn">서로 다른 판정 선택</div>'; return; }
  var mine = ++cmpToken, dt = cur;
  $('cmp-stats').innerHTML = '<div class="dim">계산 중</div>';
  fetch('/api/compare?date=' + dt + '&a=' + a + '&b=' + b + '&pct=' + p +
        '&shore=' + shoreM())
    .then(function (r) {
      if (!r.ok) throw new Error('cmp');
      var bd = JSON.parse(r.headers.get('X-Bounds'));
      var st = JSON.parse(r.headers.get('X-Stats'));
      return r.blob().then(function (bl) {
        return {b: bd, s: st, u: URL.createObjectURL(bl)};
      });
    }).then(function (o) {
      if (mine !== cmpToken || cur !== dt) return;
      removeCmp();
      cmpLayer = L.imageOverlay(o.u, [[o.b[0], o.b[1]], [o.b[2], o.b[3]]],
                                {opacity: 0.95}).addTo(map);
      var s = o.s, nm = {};
      SCORE_LAYERS.forEach(function (x) { nm[x.id] = x.name; });
      $('cmp-stats').innerHTML =
        '<div class="kv"><span>일치도 IoU</span><b>' + s.iou.toFixed(3) + '</b></div>' +
        '<div class="kv"><span>둘 다</span><b>' + s.both.toLocaleString() + '</b></div>' +
        '<div class="kv"><span>' + esc(nm[s.a]) + '만</span><b>' +
          s.a_only.toLocaleString() + '</b></div>' +
        '<div class="kv"><span>' + esc(nm[s.b]) + '만</span><b>' +
          s.b_only.toLocaleString() + '</b></div>' +
        '<div class="dim">면적을 맞춘 뒤 위치를 본다 — 단위가 달라 절대 임계로는 비교 불가</div>';
    }).catch(function () {
      if (mine !== cmpToken) return;
      $('cmp-stats').innerHTML = '<div class="warn">비교 불가 — 두 판정이 모두 있어야 함</div>';
    });
}

/* ── 폴더 ─────────────────────────────────────────────────── */
function pickFolder() {
  var b = $('btn-pick');
  b.disabled = true;
  setMsg('폴더 선택 창 열림 — 다른 창 뒤에 있을 수 있음');
  fetch('/api/watch/pick').then(function (r) { return r.json(); }).then(afterAdd)
    .catch(function () { setMsg('폴더 선택 실패'); })
    .finally(function () { b.disabled = false; });
}
function addTyped() {
  var p = $('watch-path').value.trim();
  if (!p) return;
  fetch('/api/watch/add?path=' + encodeURIComponent(p))
    .then(function (r) { return r.json(); }).then(afterAdd);
}
function afterAdd(j) {
  setMsg((j && j.msg) || '');
  if (j && j.ok) $('watch-path').value = '';
  sig = ''; poll();
}
function setMsg(t) { $('watch-msg').textContent = t || ''; }

/* ── 상태 폴링 ────────────────────────────────────────────── */
function poll() {
  return fetch('/api/state').then(function (r) { return r.json(); }).then(function (j) {
    var dates = j.dates || {}, watch = j.watch || [];
    var s = JSON.stringify([watch, Object.keys(dates).map(function (d) {
      var v = dates[d] || {};
      return [d, v.status, v.progress];
    })]);
    if (s !== sig) { sig = s; renderWatch(watch); renderDates(dates); }
    var q = j.busy || 0;
    $('queue-badge').hidden = !q;
    $('queue-badge').textContent = '대기 ' + q;
  }).catch(function () {});
}

function renderWatch(watch) {
  var el = $('watch-list');
  el.innerHTML = '';
  if (!watch.length) {
    el.innerHTML = '<div class="empty-note">없음 — 아래 <b>폴더 추가</b></div>';
    return;
  }
  watch.forEach(function (w) {
    var d = document.createElement('div');
    d.className = 'item' + (w.exists ? ' done' : ' fail');
    var name = w.path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || w.path;
    d.innerHTML = '<span class="dot"></span><span class="txt">' +
      '<span class="t1">' + esc(name) + '</span>' +
      '<span class="t2">' + esc(w.exists ? w.path : '폴더 없음') + '</span></span>';
    var x = document.createElement('button');
    x.className = 'btn btn-ghost btn-icon x';
    x.title = '감시 목록에서 빼기';
    x.innerHTML = '<svg viewBox="0 0 24 24" class="ico"><path d="M18 6 6 18M6 6l12 12"/></svg>';
    x.onclick = function (ev) {
      ev.stopPropagation();
      fetch('/api/watch/remove?path=' + encodeURIComponent(w.path))
        .then(function () { sig = ''; poll(); });
    };
    d.appendChild(x);
    d.title = w.path;
    el.appendChild(d);
  });
}

function renderDates(dates) {
  var keys = Object.keys(dates).sort().reverse();
  var nav = $('tabs');
  nav.innerHTML = '';
  $('date-count').textContent = keys.length;
  if (!keys.length) {
    nav.innerHTML = '<div class="empty-note">감시 폴더 안에 <b>YYYYMMDD</b> 폴더 + 5밴드 사진</div>';
    return;
  }
  var CLS = {done: 'done', running: 'run', queued: 'queue', failed: 'fail'};
  var TXT = {done: '완료', running: '처리 중', queued: '대기', failed: '실패', waiting: '확인 중'};
  keys.forEach(function (d) {
    var s = dates[d] || {}, st = s.status || 'waiting';
    var el = document.createElement('div');
    el.className = 'item ' + (CLS[st] || '') + (cur === d ? ' on' : '') +
                   (st === 'done' || st === 'failed' ? ' click' : '');
    var pct = st === 'running' ? (s.progress || 0) : 0;
    el.innerHTML = '<span class="dot"></span><span class="txt">' +
      '<span class="t1">' + fmtDate(d) + '</span>' +
      '<span class="t2">' + esc(s.msg || TXT[st] || st) + '</span>' +
      (st === 'running' ? '<span class="bar"><i style="width:' + pct + '%"></i></span>' : '') +
      '</span>';
    el.title = s.msg || TXT[st] || st;
    if (st === 'done') el.onclick = function () { openDate(d, s); };
    if (st === 'failed') {
      el.title = (s.msg || '') + '  (눌러서 다시 시도)';
      el.onclick = function () {
        fetch('/api/retry?date=' + d).then(function () { sig = ''; poll(); });
      };
    }
    nav.appendChild(el);
  });
  var nf = keys.filter(function (d) { return (dates[d] || {}).status === 'failed'; }).length;
  $('fail-bar').hidden = !nf;
  $('fail-n').textContent = nf;
  if (!cur) {
    var first = keys.filter(function (d) { return (dates[d] || {}).status === 'done'; })[0];
    if (first) openDate(first, dates[first], true);
  }
}

/* ── 촬영일 열기 ──────────────────────────────────────────── */
function openDate(d, s, auto) {
  cur = d;
  curMeta = s && s.meta;
  sig = '';
  cropCache = {};
  [rgbLayer, zonesLayer, cmpLayer].forEach(function (l) {
    if (l) map.removeLayer(l);
  });
  rgbLayer = zonesLayer = cmpLayer = null;
  SCORE_LAYERS.forEach(function (x) {
    var st = scoreLayers[x.id];
    if (st.layer) { map.removeLayer(st.layer); st.layer = null; }
    st.stats = null;
  });
  updateScale();
  clearDetail();
  showMeta(curMeta, d, auto);
  markAvailable(curMeta);
  $('map-empty').hidden = true;
  loadRgb(d, true);
  loadZones(d);
  // 켜져 있던 판정 레이어를 새 촬영일로 다시 불러온다
  SCORE_LAYERS.forEach(function (x) {
    if (scoreLayers[x.id].on) toggleScore(x.id, true, scoreLayers[x.id].opacity);
  });
  if ($('layers').querySelector('[data-layer="compare"] input').checked) loadCompare();
}

/* 이 촬영일에 실제로 있는 판정만 켤 수 있게 한다 —
   예전 방식으로 산출된 촬영일은 NDCI 한 장뿐이다. 없는 걸 켜게 두면 조용히 실패한다. */
function markAvailable(m) {
  var have = (m && m.layers) || null;
  var first = null;
  SCORE_LAYERS.forEach(function (s) {
    var row = $('layers').querySelector('[data-layer="' + s.id + '"]');
    if (!row) return;
    var ok = !have || have.indexOf(s.id) >= 0;
    if (ok && !first) first = s.id;
    row.classList.toggle('off', !ok);
    row.querySelector('input[type=checkbox]').disabled = !ok;
    row.querySelector('.zb').disabled = !ok;
    row.title = ok ? s.note
      : s.note + ' — 이 촬영일 산출물에 없음. 다시 산출하면 생긴다.';
  });
  // 지금 기준으로 잡힌 판정이 이 촬영일에 없으면 있는 것으로 옮긴다
  if (have && zoneLayerId && have.indexOf(zoneLayerId) < 0) zoneLayerId = first;
}

function loadRgb(d, fit) {
  var mine = d;
  fetch('/api/overlay?date=' + d).then(function (r) {
    if (!r.ok) throw new Error('overlay');
    var b = JSON.parse(r.headers.get('X-Bounds'));
    return r.blob().then(function (bl) { return {b: b, u: URL.createObjectURL(bl)}; });
  }).then(function (o) {
    if (cur !== mine) return;
    mapBounds = [[o.b[0], o.b[1]], [o.b[2], o.b[3]]];
    var row = $('layers').querySelector('[data-layer="rgb"]');
    var on = row.querySelector('input[type=checkbox]').checked;
    var op = row.querySelector('input[type=range]').value / 100;
    rgbLayer = L.imageOverlay(o.u, mapBounds, {opacity: on ? op : 0}).addTo(map);
    if (fit && !selected) map.fitBounds(mapBounds);
  }).catch(function () {
    $('map-empty').hidden = false;
    $('map-empty').querySelector('.oe-t').textContent = '지도 불러오기 실패';
  });
}

function loadZones(d, layerId) {
  if (!d) return;
  var basis = layerId || zoneLayerId ||
              ((curMeta && curMeta.primary) || (SCORE_LAYERS[0] || {}).id || '');
  zoneLayerId = basis;
  var rb = $('layers').querySelector('.zb[value="' + basis + '"]');
  if (rb) rb.checked = true;
  var nm = (SCORE_LAYERS.filter(function (s) { return s.id === basis; })[0] || {}).name;
  $('zone-basis-label').textContent = nm ? '기준 ' + nm : '';
  if (zonesLayer) { map.removeLayer(zonesLayer); zonesLayer = null; }
  fetch('/api/zones?date=' + d + '&layer=' + encodeURIComponent(basis))
    .then(function (r) { return r.json(); }).then(function (gj) {
    if (cur !== d) return;
    zonesLayer = L.geoJSON(gj, {
      style: function (f) {
        var g = GRADE[f.properties.grade] || GRADE[1];
        return {color: g.c, weight: 1, opacity: .95, fillColor: g.c, fillOpacity: .35};
      },
      onEachFeature: function (f, layer) {
        layer.on('click', function (ev) {
          L.DomEvent.stopPropagation(ev);
          selectZone(d, f, layer);
        });
      }
    });
    if ($('layers').querySelector('[data-layer="zones"] input').checked) {
      zonesLayer.addTo(map);
    }
  }).catch(function () {});
}

/* ── 구역 선택 ────────────────────────────────────────────── */
function selectZone(d, f, layer) {
  if (selected) selected.setStyle({weight: 1});
  selected = layer;
  layer.setStyle({weight: 3});
  var p = f.properties, b = layer.getBounds();
  map.fitBounds(b.pad(0.6));

  var g = GRADE[p.grade] || GRADE[1];
  var h = $('d-grade');
  h.textContent = g.n;
  h.style.color = g.c;
  h.style.borderColor = g.c;
  $('d-area').textContent = Math.round(p.area_m2).toLocaleString() + ' m²';
  $('d-cells').textContent = p.cells.toLocaleString();
  var c = b.getCenter();
  $('d-center').textContent = c.lat.toFixed(5) + ', ' + c.lng.toFixed(5);
  $('empty').hidden = true;
  $('detail').hidden = false;

  showSatellite(b);
  loadCrop(d, b);
}

/* 위성 소형지도.
   ⚠ 숨겨진 요소(display:none) 안에서는 Leaflet 이 크기를 0 으로 재서 fitBounds 가
     무효가 된다 — 실제로 전 세계 지도가 나왔다. 그래서 보일 때 다시 맞춘다. */
function showSatellite(b) {
  satBounds = b;
  if ($('pane-sat').hidden) return;
  if (!satMap) {
    satMap = L.map('d-sat', {
      zoomControl: false, attributionControl: false, dragging: false,
      scrollWheelZoom: false, doubleClickZoom: false, boxZoom: false,
      keyboard: false, touchZoom: false
    });
    tiles('sat').addTo(satMap);
  }
  satMap.invalidateSize();
  satMap.fitBounds(b.pad(1.2));
  if (satMap._algaeBox) satMap.removeLayer(satMap._algaeBox);
  satMap._algaeBox = L.rectangle(b, {color: '#dc2626', weight: 2, fill: false})
                      .addTo(satMap);
}

function loadCrop(d, b) {
  var pad = .25;
  var w = b.getWest(), e = b.getEast(), s = b.getSouth(), n = b.getNorth();
  var dw = (e - w) * pad, dh = (n - s) * pad;
  var key = d + '|' + [w, s, e, n].map(function (v) { return v.toFixed(6); }).join(',');
  var img = $('d-rgb'), load = $('d-rgb-load'), hint = $('d-rgb-hint');

  if (cropCache[key]) {
    img.src = cropCache[key];
    load.hidden = true;
    hint.textContent = '저장된 합성';
    return;
  }
  var mine = ++cropToken;
  img.removeAttribute('src');
  load.hidden = false;
  hint.textContent = '이 구역만 합성 중 — 전체 정사영상은 미리 만들지 않음';
  var t0 = Date.now();
  fetch('/api/crop?date=' + d + '&w=' + (w - dw) + '&s=' + (s - dh) +
        '&e=' + (e + dw) + '&n=' + (n + dh))
    .then(function (r) { if (!r.ok) throw new Error('crop'); return r.blob(); })
    .then(function (bl) {
      var url = URL.createObjectURL(bl);
      cropCache[key] = url;
      if (mine !== cropToken) return;
      img.src = url;
      load.hidden = true;
      hint.textContent = '합성 ' + ((Date.now() - t0) / 1000).toFixed(1) + '초';
    })
    .catch(function () {
      if (mine !== cropToken) return;
      load.hidden = true;
      hint.textContent = '이 구역 합성 실패';
    });
}

function setView(v) {
  view = v;
  Array.prototype.forEach.call(document.querySelectorAll('.tabs-seg .seg'), function (b) {
    b.classList.toggle('on', b.dataset.view === v);
  });
  $('pane-rgb').hidden = (v === 'sat');
  $('pane-sat').hidden = (v === 'rgb');
  if (v !== 'rgb' && satBounds) setTimeout(function () { showSatellite(satBounds); }, 30);
}

function clearDetail() {
  if (selected) selected.setStyle({weight: 1});
  selected = null;
  cropToken++;
  $('empty').hidden = false;
  $('detail').hidden = true;
}

/* ── 산출 요약 ────────────────────────────────────────────── */
function showMeta(m, date, auto) {
  var card = $('meta-card'), el = $('meta');
  if (!m) { card.hidden = true; el.innerHTML = ''; return; }
  card.hidden = false;
  $('meta-date').textContent = date ? fmtDate(date) : '';
  $('meta-auto').hidden = !auto;
  var g = m.grades || {};
  function row(k, cls) {
    if (!g[k]) return '';
    return '<div class="mrow ' + (cls || '') + '"><span>' + k + '</span><span>' +
      g[k].cells.toLocaleString() + ' 셀 · ' + g[k].km2 + ' km²</span></div>';
  }
  function r2(a, b) {
    return '<div class="mrow"><span>' + a + '</span><span>' + b + '</span></div>';
  }
  el.innerHTML =
    row('심각', 'sev') + row('경계', 'warn') + row('관심') +
    r2('격자', m.cell_m + ' m · 판정 ' + m.score_res_m + ' m/px') +
    r2('프레임', m.frames_used + '장 · 겹침 ' + m.overlap_median + '장') +
    r2('수면 높이', m.wsurf_m + ' m · 물 ' + (m.water_frac * 100).toFixed(1) + '%') +
    r2('구역', m.zones + '개') +
    r2('반사율', m.source === 'raw' ? '보정 적용 (raw)' : '보정 이전 (' + m.source + ')') +
    r2('처리 시간', (m.sec / 60).toFixed(1) + '분');
}

window.addEventListener('load', init);
