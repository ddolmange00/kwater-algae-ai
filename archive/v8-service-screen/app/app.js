/* 대청호 녹조 대응 — 화면.
   셈을 하지 않는다. 서버가 구워 둔 색인(/api/status)을 그리기만 한다.
   등급 색·경계값도 서버(grade.py)가 준다 — 화면이 자기 눈금을 갖는 순간 숫자가 갈라진다. */
'use strict';

var S = { cfg: null, dates: [], date: null, st: null, ops: null, method: null,
          tab: 'now', view: 'hot', opsView: 'ticket', showPins: false,
          bg: 'sat', shore: 0, opacity: 1, split: false, showAlert: true };
/* shore 는 0 고정 — 물가 처리 손잡이는 화면에서 뺐다. 출동 좌표는 서버가 언제나
   깎은 쪽에서 뽑으므로(v8/service/grade.py SHORE_M) 지시에는 영향이 없다. */
var map, map2, ovLayer, rgbLayer, rgbLayer2, base = {}, base2,
    gHot, gSite, gPin, fitted = false, syncing = false;

var LEVEL_COLOR = { '위험': '#ff3b30', '경보': '#ff9500', '주의': '#e6a100', '확인': '#8e8e93' };
var WORK_ICON = { '수거·방제': '수거', '살수': '살수', '물순환': '순환',
                  '차단막 이동': '차단', '현장 확인(채수)': '확인' };

function $(id) { return document.getElementById(id); }
function el(tag, cls, html) {
  var e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html != null) e.innerHTML = html;
  return e;
}
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
  });
}
function ha(v) { return (v == null ? '—' : (v < 10 ? v.toFixed(2) : v.toFixed(1))); }
function fmtDate(d) { return d.slice(0, 4) + '.' + d.slice(4, 6) + '.' + d.slice(6); }
function hm(iso) { return iso ? iso.slice(11, 16) : ''; }
function daysAgo(d) {
  var t = new Date(d.slice(0, 4) + '-' + d.slice(4, 6) + '-' + d.slice(6) + 'T12:00:00+09:00');
  return Math.floor((Date.now() - t.getTime()) / 86400000);
}
function get(u) { return fetch(u).then(function (r) { return r.json(); }); }
function post(u, b) {
  return fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(b) }).then(function (r) { return r.json(); });
}
/* 값 → 램프 색. 서버가 준 정지점(grade.RAMP)만 보고 섞는다 — 앱이 색을 정하지 않는다. */
function rampHex(v, m) {
  var sc = scale(m), r = sc.range;
  var t = Math.max(0, Math.min(1, (v - r[0]) / Math.max(r[1] - r[0], 1e-9)));
  var st = sc.ramp;
  for (var i = 1; i < st.length; i++) {
    if (t <= st[i][0] || i === st.length - 1) {
      var a = st[i - 1], b = st[i];
      var f = (t - a[0]) / Math.max(b[0] - a[0], 1e-9);
      f = Math.max(0, Math.min(1, f));
      var ca = hex2rgb(a[1]), cb = hex2rgb(b[1]);
      return 'rgb(' + [0, 1, 2].map(function (k) {
        return Math.round(ca[k] + (cb[k] - ca[k]) * f);
      }).join(',') + ')';
    }
  }
  return st[st.length - 1][1];
}
function hex2rgb(h) {
  h = h.replace('#', '');
  return [0, 2, 4].map(function (i) { return parseInt(h.substr(i, 2), 16); });
}
/* 기준선 이름 — 색이 아니라 셈에 쓰는 말이다 (대응 대상 · 심각) */
function gname(v, m) {
  var b = scale(m).breaks, n = ['없음', '옅음', '보통', '짙음', '심각'], i = 0;
  while (i < b.length && v >= b[i]) i++;
  return n[i];
}
/* 'none' = 판정을 끄고 원본만 본다. **셈은 끄지 않는다** — KPI·목록·경보는 그 날의
   주 판정 그대로다. 그림만 없는 상태이므로 숫자를 찾을 때는 주 판정으로 되돌린다. */
function realM(m) {
  var id = m || S.method;
  return (!id || id === 'none') ? S.st.primary : id;
}
function blk(m) { return S.st.methods[realM(m)]; }              /* 지금 보는 판정 */
function scale(m) { return mspec(m).scale; }                    /* 그 판정의 눈금 */
function mspec(m) {
  var id = realM(m);
  for (var i = 0; i < S.cfg.methods.length; i++)
    if (S.cfg.methods[i].id === id) return S.cfg.methods[i];
  return S.cfg.methods[0];
}
function isPrimary(m) { return realM(m) === S.st.primary; }
function noneOn() { return S.method === 'none'; }
/* 왜 못 쓰나 — 조용히 빼지 않는다 */
function offWhy(id) {
  return (S.st.skipped || {})[id] ? '이 굽기에선 불가' : '학습 중';
}
function unit(m) { var u = mspec(m).unit; return u ? ' ' + u : ''; }
function val(v, m) {
  var nd = scale(m).breaks[0] < 1 ? 3 : 0;                       /* 무차원이면 소수 */
  return (+v).toFixed(nd);
}

/* ── 스플래시 ─────────────────────────────────────────────── */
function step(pct, msg) {
  $('sp-fill').style.width = pct + '%';
  if (msg) $('sp-step').textContent = msg;
}
function logoFallback() {
  Array.prototype.forEach.call(document.querySelectorAll('img[data-fallback]'), function (img) {
    img.onerror = function () {
      var b = el('div', 'sp-fb', esc(img.dataset.fallback));
      if (img.parentNode) img.parentNode.replaceChild(b, img);
    };
    if (img.complete && !img.naturalWidth) img.onerror();
  });
}

var T0 = Date.now();
function boot() {
  logoFallback();
  step(15, '설정을 읽는 중…');
  Promise.all([get('/api/config'), get('/api/dates'), get('/api/ops')])
    .then(function (r) {
      S.cfg = r[0]; S.dates = r[1].dates; S.ops = r[2];
      if (!S.dates.length) throw new Error('색인이 없습니다 — python v8/index.py');
      step(45, '판정을 읽는 중…');
      S.date = S.dates[0].date;
      return get('/api/status?date=' + S.date);
    })
    .then(function (st) {
      S.st = st;
      S.method = 'none';        /* 발표 출발점 — 판정 없이 원본만 */
      step(75, '지도를 그리는 중…');
      initUI();
      return drawOverlay();
    })
    .then(function () {
      step(100, '준비됐습니다');
      var wait = Math.max(0, 1100 - (Date.now() - T0));
      setTimeout(function () {
        $('app').hidden = false;
        $('splash').classList.add('out');
        // 스플래시가 덮고 있는 동안 잰 지도 크기는 최종 크기가 아니다 — 다시 재고 다시 맞춘다
        setTimeout(function () {
          map.invalidateSize();
          if (S.split) map2.invalidateSize();
          fitNow();
        }, 60);
      }, wait);
    })
    .catch(function (e) {
      step(100, e.message || '불러오지 못했습니다');
      $('sp-step').style.color = '#ff3b30';
    });
}

/* ── 화면 뼈대 ────────────────────────────────────────────── */
function initUI() {
  initMap();
  Array.prototype.forEach.call($('tabbar').children, function (b) {
    b.onclick = function () { setTab(b.dataset.t); };
  });
  Array.prototype.forEach.call($('now-seg').children, function (b) {
    b.onclick = function () {
      S.view = b.dataset.v;
      Array.prototype.forEach.call($('now-seg').children, function (x) {
        x.classList.toggle('on', x === b);
      });
      S.showPins = (S.view === 'pin');
      drawPins(); renderNowList();
    };
  });
  Array.prototype.forEach.call($('ops-seg').children, function (b) {
    b.onclick = function () {
      S.opsView = b.dataset.v;
      Array.prototype.forEach.call($('ops-seg').children, function (x) {
        x.classList.toggle('on', x === b);
      });
      renderOps();
    };
  });
  $('date-btn').onclick = pickDate;
  $('date-prev').onclick = function () { stepDate(1); };
  $('date-next').onclick = function () { stepDate(-1); };
  initSheet();
  renderAll();
  /* 화면은 **AI 를 누를 때** 둘로 나뉜다 (setMethod → revealAI). 처음엔 한 판이다. */
  // 알림·문자에서 바로 열 수 있게 — /#alert 로 들어오면 경보 탭에서 시작한다
  var h = location.hash.slice(1);
  if (['now', 'alert', 'ops', 'info'].indexOf(h) >= 0) setTab(h);


}

function setTab(t) {
  S.tab = t;
  if (location.hash.slice(1) !== t) history.replaceState(null, '', '#' + t);
  ['now', 'alert', 'ops', 'info'].forEach(function (x) { $('tab-' + x).hidden = (x !== t); });
  Array.prototype.forEach.call($('tabbar').children, function (b) {
    b.classList.toggle('on', b.dataset.t === t);
  });
  $('nav-title').textContent = { now: '현황', alert: '경보', ops: '대응', info: '정보' }[t];
  var dn = document.querySelector('.datenav');
  if (dn) dn.hidden = (t === 'info');
  if ($('side-nav').children.length)
    Array.prototype.forEach.call($('side-nav').children, function (b) {
      b.classList.toggle('on', b.dataset.t === t);
    });
  if (t === 'now') setTimeout(function () {
    map.invalidateSize();
    if (S.split) map2.invalidateSize();
  }, 50);
}

function setMethod(m) {
  if (m === S.method) return;
  S.method = m;
  /* 판정이 화면 배치를 정한다 — 없음·규칙식은 한 판, AI 는 두 판이다.
     발표에서 "AI 가 돌았다" 를 말이 아니라 화면으로 보여주기 위한 것이다. */
  if (m === 'ai') revealAI(); else setSplit(false);
  renderLegend(); renderKPI(); renderNowList(); drawMarkers(); drawOverlay();
  if (S.split) $('tag1').textContent = '판정 · ' + mspec().short;
  renderSide();
}

/* ── AI 를 눌렀을 때 — 화면이 갈라지는 연출 ────────────────────────────
   지도는 그대로 두고 **덧대는 것만** 움직인다. 오른쪽 판은 opacity·transform 으로만
   들어오므로(레이아웃을 안 건드린다) 리플릿 격자가 흔들리지 않는다. 끝나면 크기를
   다시 알려 준다. */
function revealAI() {
  setSplit(true);
  var p1 = $('pane1'), p2 = $('pane2');
  p2.classList.remove('reveal');
  void p2.offsetWidth;                       /* 애니메이션 다시 태우기 */
  p2.classList.add('reveal');

  var sweep = el('div', 'ai-sweep');
  p1.appendChild(sweep);
  var badge = el('div', 'ai-badge', '<b>AI</b> 판정 적용');
  p1.appendChild(badge);
  setTimeout(function () { sweep.remove(); }, 1000);
  setTimeout(function () { badge.classList.add('out'); }, 1500);
  setTimeout(function () { badge.remove(); }, 2000);
  setTimeout(function () {
    map.invalidateSize(); map2.invalidateSize();
    map2.setView(map.getCenter(), map.getZoom(), { animate: false });
  }, 620);
}

/* ── 조작부 — 좌측 메뉴와 (좁은 화면의) 레이어 시트가 같은 것을 쓴다 ─────
   두 벌로 적으면 한쪽만 고쳐져서 화면마다 다른 값이 걸린다. 만드는 곳도, 묶는 곳도 하나다. */
function ctlHTML(withSplit) {
  var bgs = [['sat', '위성'], ['rgb', '드론 RGB'], ['plain', '일반지도'], ['none', '없음']];
  /* 판정은 셋이다 — 없음 · 규칙식 · AI. 고르는 것이 곧 화면 배치다. */
  var ms = [['none', '없음', '원본만 · 한 판'],
            ['ndci', '규칙식', 'NDWI + NDCI · 한 판'],
            ['ai', 'AI', '학습모델 · 두 판으로']].map(function (p) {
    var on = (S.method === p[0] ? ' on' : '');
    if (p[0] === 'none')
      return '<button class="opt' + on + '" data-m="none"><b>없음</b>' +
             '<span>' + esc(p[2]) + '</span></button>';
    var have = !!S.st.methods[p[0]];
    return '<button class="opt' + on + '"' +
      (have ? ' data-m="' + p[0] + '"' : ' disabled') + '>' +
      '<b>' + esc(p[1]) + '</b><span>' + esc(have ? p[2] : offWhy(p[0])) +
      '</span></button>';
  }).join('');

  return (withSplit ?
    '<div class="fld"><label>화면</label><div class="opts">' +
      '<button class="opt' + (S.split ? '' : ' on') + '" data-sp="0">단일</button>' +
      '<button class="opt' + (S.split ? ' on' : '') + '" data-sp="1">판정 + 원본</button>' +
    '</div><p class="note">나란히 보면 <b>줌과 위치를 공유</b>합니다 — 왼쪽은 판정, ' +
    '오른쪽은 그날 찍은 원본 RGB 입니다.</p></div>' : '') +

    '<div class="fld"><label>배경</label><div class="opts">' +
      bgs.map(function (b) {
        var off = (b[0] === 'rgb' && !S.st.rgb_png);
        return '<button class="opt' + (S.bg === b[0] ? ' on' : '') + '"' +
          (off ? ' disabled' : ' data-bg="' + b[0] + '"') + '>' + esc(b[1]) + '</button>';
      }).join('') + '</div></div>' +

    '<div class="fld"><label>판정</label><div class="opts">' + ms + '</div>' +
      '<p class="note">' + (noneOn()
        ? '판정을 끄고 <b>그날 찍은 원본</b>만 봅니다. 화면은 한 판입니다 — ' +
          '<b>AI</b> 를 누르면 화면이 둘로 갈라지며 판정이 얹힙니다. ' +
          '숫자(KPI·경보·지시)는 판정을 꺼도 그대로입니다.'
        : esc(mspec().note)) + '</p></div>' +

    '<div class="fld"><label>판정 투명도 <b class="op-v">' +
      Math.round(S.opacity * 100) + '%</b></label>' +
      '<input class="op-r" type="range" min="20" max="100" step="10" value="' +
      Math.round(S.opacity * 100) + '"></div>' +

    '<div class="fld"><label>경보 표시</label><div class="opts">' +
      '<button class="opt' + (S.showAlert ? ' on' : '') + '" data-al="1">켬</button>' +
      '<button class="opt' + (S.showAlert ? '' : ' on') + '" data-al="0">끔</button>' +
      '</div>' +
      '<p class="note">지도 위의 <b>출동 지시 구역</b>(번호 핀)과 <b>감시지점</b>(취 핀)을 ' +
      '껐다 켭니다. 경보는 이 둘에서 나오므로(<b>' + (blk().hotspots || []).length +
      '개 구역 · ' + (blk().sites || []).length + '개 지점</b>) 끄면 판정 색만 남습니다 — ' +
      '핀에 가린 곳을 볼 때 씁니다. <b>사건 목록과 셈은 안 바뀝니다.</b></p></div>';
}

function bindCtl(root, after) {
  var done = after || function () {};
  Array.prototype.forEach.call(root.querySelectorAll('[data-sp]'), function (b) {
    b.onclick = function () { setSplit(b.dataset.sp === '1'); done(); };
  });
  Array.prototype.forEach.call(root.querySelectorAll('[data-bg]'), function (b) {
    b.onclick = function () { setBg(b.dataset.bg); renderSide(); done(); };
  });
  Array.prototype.forEach.call(root.querySelectorAll('[data-m]'), function (b) {
    b.onclick = function () { setMethod(b.dataset.m); done(); };
  });
  Array.prototype.forEach.call(root.querySelectorAll('[data-al]'), function (b) {
    b.onclick = function () {
      S.showAlert = b.dataset.al === '1';
      drawMarkers(); renderMapChip(); renderSide(); done();
    };
  });
  var r = root.querySelector('.op-r');
  if (r) r.oninput = function () {
    S.opacity = +this.value / 100;
    Array.prototype.forEach.call(document.querySelectorAll('.op-v'), function (e) {
      e.textContent = r.value + '%';
    });
    if (ovLayer) ovLayer.setOpacity(S.opacity);
    renderMapChip();
  };
}

/* 좁은 화면에서는 지도 위 버튼 -> 시트로 같은 조작부를 띄운다 */
function openLayers() {
  modal('<div class="m-title">레이어</div>' +
        '<div class="m-sub">지금 지도에 무엇을 얹을지 고릅니다.</div>' +
        ctlHTML(true) +
        '<button class="btn" id="cl">닫기</button>');
  $('cl').onclick = closeModal;
  bindCtl($('modal-card'), openLayers);
}

/* 좌측 메뉴 */
var NAV = [['now', '현황'], ['alert', '경보'], ['ops', '대응'], ['info', '정보']];

function renderSide() {
  var ev = S.st.events || [];
  var bad = ev.filter(function (e) { return e.level === '위험' || e.level === '경보'; }).length;
  var open = (S.ops.tickets || []).filter(function (t) { return t.status !== '완료'; }).length;
  var badge = { alert: bad, ops: open };

  $('side-nav').innerHTML = NAV.map(function (n) {
    var b = badge[n[0]];
    return '<button class="nv' + (S.tab === n[0] ? ' on' : '') + '" data-t="' + n[0] + '">' +
      '<span>' + esc(n[1]) + '</span>' +
      (b ? '<i class="bdg' + (n[0] === 'alert' ? ' red' : '') + '">' + b + '</i>' : '') +
      '</button>';
  }).join('');
  Array.prototype.forEach.call($('side-nav').children, function (b) {
    b.onclick = function () { setTab(b.dataset.t); };
  });

  $('side-ctl').innerHTML =
    '<div class="fld"><label>촬영일 ' + S.dates.length + '회</label>' +
    '<div class="dlist">' +
      S.dates.map(function (d) { return dateRow(d, S.date); }).join('') +
    '</div></div>' +
    ctlHTML(true);
  bindDateRows($('side-ctl'));
  bindCtl($('side-ctl'), renderSide);
}

function renderAll() {
  renderLegend(); renderBanner(); renderKPI(); renderNowList(); renderSide();
  renderAlerts(); renderOps(); renderInfo(); drawMarkers(); drawPins();
  renderDateNav();
}

/* ── 지도 ─────────────────────────────────────────────────── */
function tiles(kind) {
  var u = kind === 'sat'
    ? 'https://xdworld.vworld.kr/2d/Satellite/service/{z}/{x}/{y}.jpeg'
    : 'https://xdworld.vworld.kr/2d/Base/service/{z}/{x}/{y}.png';
  return L.tileLayer(u, { maxZoom: 19 });
}

function initMap() {
  map = L.map('map', { zoomControl: false, attributionControl: false })
         .setView([36.436, 127.579], 14);
  base.sat = tiles('sat').addTo(map);
  base.plain = tiles('plain');
  // 겹치는 순서를 못 박는다 — 위성 < 드론 RGB < 판정 < 핀
  map.createPane('rgbPane').style.zIndex = 350;
  map.createPane('gradePane').style.zIndex = 450;
  gHot = L.layerGroup().addTo(map);
  gSite = L.layerGroup().addTo(map);
  gPin = L.layerGroup().addTo(map);

  // 오른쪽 판 — **판정을 안 얹은 원본 RGB.** 판정을 믿기 전에 눈으로 보는 그림이다.
  map2 = L.map('map2', { zoomControl: false, attributionControl: false })
          .setView(map.getCenter(), map.getZoom());
  base2 = tiles('sat').addTo(map2);
  map2.createPane('rgbPane').style.zIndex = 350;
  link(map, map2); link(map2, map);

  $('layer-btn').onclick = openLayers;
  $('fit-btn').onclick = fitNow;
  $('split-btn').onclick = function () { setSplit(!S.split); };
  renderLegend();
}

/* 줌·이동을 공유한다 — 같은 자리를 같은 배율로 보지 않으면 대조가 안 된다.
   한쪽을 움직이면 다른 쪽도 움직이고, 그 움직임이 다시 되돌아오지 않게 잠근다. */
function link(a, b) {
  a.on('move zoom', function () {
    if (syncing) return;
    syncing = true;
    b.setView(a.getCenter(), a.getZoom(), { animate: false });
    syncing = false;
  });
}

function setSplit(on) {
  S.split = on;
  $('pane2').hidden = !on;
  $('split-btn').classList.toggle('on', on);
  $('tag1').textContent = on ? '판정 · ' + mspec().short : '판정';
  $('mapwrap').classList.toggle('split', on);
  setTimeout(function () {
    map.invalidateSize();
    if (on) {
      map2.invalidateSize();
      map2.setView(map.getCenter(), map.getZoom(), { animate: false });
      drawRGB2();
    }
  }, 60);
  renderSide();
}

/* 오른쪽 판의 RGB */
function drawRGB2() {
  if (rgbLayer2) { map2.removeLayer(rgbLayer2); rgbLayer2 = null; }
  if (!S.st.rgb_png) return Promise.resolve();
  return fetch('/api/overlay?kind=rgb&date=' + S.date).then(function (r) {
    if (!r.ok) return;
    var b = JSON.parse(r.headers.get('X-Bounds'));
    return r.blob().then(function (blob) {
      rgbLayer2 = L.imageOverlay(URL.createObjectURL(blob), [[b[1], b[0]], [b[3], b[2]]],
                                 { pane: 'rgbPane' }).addTo(map2);
    });
  });
}

function bounds() {
  var b = S.st.bounds;
  return [[b[1], b[0]], [b[3], b[2]]];
}

/* 드론 RGB — 관리자가 육안으로 보는 원본 */
function drawRGB() {
  if (rgbLayer) { map.removeLayer(rgbLayer); rgbLayer = null; }
  if (S.bg !== 'rgb' || !S.st.rgb_png) return Promise.resolve();
  return fetch('/api/overlay?kind=rgb&date=' + S.date).then(function (r) {
    if (!r.ok) return;
    // 원본 RGB 는 판정과 **다른 굽기**에서 온다 — 경계도 자기 것을 쓴다
    var b = JSON.parse(r.headers.get('X-Bounds'));
    return r.blob().then(function (blob) {
      rgbLayer = L.imageOverlay(URL.createObjectURL(blob), [[b[1], b[0]], [b[3], b[2]]],
                                { pane: 'rgbPane' }).addTo(map);
    });
  });
}

function setBg(v) {
  S.bg = v;
  map.removeLayer(base.sat); map.removeLayer(base.plain);
  if (v === 'sat' || v === 'rgb') base.sat.addTo(map);
  else if (v === 'plain') base.plain.addTo(map);
  drawRGB();
}

function renderLegend() {
  if (noneOn()) {                    /* 판정이 없으면 눈금도 없다 */
    $('legend').innerHTML = '';
    $('legend').hidden = true;
    renderMapChip();
    return;
  }
  $('legend').hidden = false;
  var sc = scale(), m = mspec();
  var grad = sc.ramp.map(function (st) {
    return st[1] + ' ' + (st[0] * 100).toFixed(0) + '%';
  }).join(', ');
  var ticks = sc.ticks.filter(function (t) { return t.act; }).map(function (t) {
    return '<i style="left:' + (t.t * 100).toFixed(1) + '%"><b>' + esc(t.name) + '</b></i>';
  }).join('');

  $('legend').innerHTML =
    '<div class="lgh">' + esc(m.label) + (m.unit ? ' <span>' + esc(m.unit) + '</span>' : '') +
      (isPrimary() ? '' : '<em>대조용</em>') + '</div>' +
    '<div class="cbar"><span class="ramp" style="background:linear-gradient(90deg,' +
      grad + ')"></span>' + ticks + '</div>' +
    '<div class="cnum"><span>' + sc.range[0] + '</span><span>' + sc.range[1] + '</span></div>' +
    '<div class="cap">고정 구간 · 촬영일이 달라도 같은 값이면 같은 색<br>농도가 아닙니다</div>' +
    '<div class="mapchip" id="mapchip" hidden></div>';
  renderMapChip();
}

function drawOverlay() {
  if (noneOn()) {                       /* 판정 없음 — 그림만 걷는다 */
    if (ovLayer) { map.removeLayer(ovLayer); ovLayer = null; }
    renderMapChip();
    return Promise.resolve(false);
  }
  var u = '/api/overlay?date=' + S.date + '&method=' + S.method + '&shore=' + S.shore;
  return fetch(u).then(function (r) {
    var b = JSON.parse(r.headers.get('X-Bounds'));
    return r.blob().then(function (blob) {
      if (ovLayer) map.removeLayer(ovLayer);
      ovLayer = L.imageOverlay(URL.createObjectURL(blob), [[b[1], b[0]], [b[3], b[2]]],
                               { opacity: S.opacity, pane: 'gradePane' }).addTo(map);
      if (!fitted) { map.fitBounds([[b[1], b[0]], [b[3], b[2]]], { padding: [10, 10] }); fitted = true; }
      renderMapChip();
      return true;
    });
  });
}

/* 범례 아래 한 줄 — 지금 무엇을 보고 있나 (기본과 다른 것만) */
function renderMapChip() {
  if (!$('mapchip')) return;
  var t = [];
  if (S.bg === 'rgb') t.push('드론 RGB');
  if (S.shore > 0) t.push('물가 ' + S.shore + 'm 제외');
  if (!S.showAlert) t.push('경보 표시 끔');
  if (noneOn()) t.push('판정 없음');
  else if (!isPrimary()) t.push(mspec().short + ' 대조');
  if (S.opacity < 0.99) t.push('투명도 ' + Math.round(S.opacity * 100) + '%');
  $('mapchip').innerHTML = t.map(function (x) {
    return '<span>' + esc(x) + '</span>';
  }).join('');
  $('mapchip').hidden = !t.length;
}

function pin(cls, txt, size, color) {
  return L.divIcon({ className: '', iconSize: [size, size], iconAnchor: [size / 2, size / 2],
    html: '<div class="' + cls + '" style="width:' + size + 'px;height:' + size + 'px' +
          (color ? ';background:' + color : '') + '">' + txt + '</div>' });
}

function drawMarkers() {
  gHot.clearLayers(); gSite.clearLayers();
  if (!S.showAlert) return;          /* 켬/끔은 그림만 바꾼다 — 셈과 사건 목록은 그대로 */
  (blk().hotspots || []).forEach(function (h, i) {
    var col = rampHex(h.value.p90);
    L.circle([h.lat, h.lon], { radius: h.radius_m, color: col, weight: 1,
      fillColor: col, fillOpacity: .12 }).addTo(gHot);
    L.marker([h.lat, h.lon], { icon: pin('hot-pin', i + 1, 26, col) })
      .on('click', function () { openHotspot(h); }).addTo(gHot);
  });
  (blk().sites || []).forEach(function (s) {
    L.circle([s.lat, s.lon], { radius: s.radius_m, color: '#0a84ff', weight: 1,
      dashArray: '4 4', fillOpacity: .05 }).addTo(gSite);
    L.marker([s.lat, s.lon], { icon: pin('site-pin', '취', 26) })
      .on('click', function () { openSite(s); }).addTo(gSite);
  });
}

function drawPins() {
  gPin.clearLayers();
  if (!S.showPins) return;
  (S.ops.crew || []).forEach(function (c) {
    if (c.lat == null) return;
    L.marker([c.lat, c.lon], { icon: pin('ops-pin', c.name.slice(0, 2), 30) })
      .bindTooltip(c.name + ' · ' + c.status).addTo(gPin);
  });
  (S.ops.assets || []).forEach(function (a) {
    if (a.lat == null) return;
    L.marker([a.lat, a.lon], { icon: pin('ops-pin asset', a.kind.slice(0, 1), 26) })
      .bindTooltip(a.name + ' · ' + a.state).addTo(gPin);
  });
}

function fitNow() {
  var b = S.st && S.st.bounds;
  if (b) map.fitBounds([[b[1], b[0]], [b[3], b[2]]], { padding: [10, 10] });
}

function focus(lat, lon, zoom) {
  setTab('now');
  setTimeout(function () { map.setView([lat, lon], zoom || 16, { animate: true }); }, 60);
  setSheet('peek');
}

/* ── 상단 배너 ────────────────────────────────────────────── */
function renderBanner() {
  var ev = (S.st.events || [])[0];
  var bad = (S.st.events || []).filter(function (e) {
    return e.level === '위험' || e.level === '경보';
  }).length;
  $('tab-dot').hidden = !bad;
  if (!ev || ev.level === '확인') { $('banner').hidden = true; return; }
  $('banner').hidden = false;
  $('banner').style.background = LEVEL_COLOR[ev.level];
  $('banner').innerHTML = '<span class="lv">' + esc(ev.level) + '</span><span><b>' +
    esc(ev.title) + '</b> · ' + esc(ev.detail) + '</span>';
  $('banner').onclick = function () { setTab('alert'); };
}

/* ── 요약 ─────────────────────────────────────────────────── */
/* KPI 줄 — 스크롤 없이 항상 보이는 네 숫자. 모니터링은 이게 먼저다. */
function renderKPI() {
  var b = blk(), d = S.st.delta;
  var ev = S.st.events || [];
  var bad = ev.filter(function (e) { return e.level === '위험' || e.level === '경보'; }).length;
  var open = (S.ops.tickets || []).filter(function (t) { return t.status !== '완료'; }).length;

  var dl = !d ? '<i class="sub">직전 없음</i>'
    : '<i class="sub ' + (d.act_ha > 0 ? 'up' : 'dn') + '">' +
      (d.act_ha > 0 ? '▲' : '▼') + ' ' + ha(Math.abs(d.act_ha)) + '</i>';

  var tiles = [
    { k: '대응 대상', v: ha(b.act_ha), u: 'ha', sub: dl, go: null },
    { k: '심각', v: ha(b.severe_ha), u: 'ha', hot: b.severe_ha > 0,
      sub: '<i class="sub">' + (b.water_ha ? (b.severe_ha / b.water_ha * 100).toFixed(1) : 0) + '%</i>' },
    { k: '경보', v: bad, u: '건', hot: bad > 0,
      sub: '<i class="sub">전체 ' + ev.length + '</i>', go: 'alert' },
    { k: '지시', v: open, u: '건',
      sub: '<i class="sub">진행 중</i>', go: 'ops' }
  ];
  $('kpi').innerHTML = tiles.map(function (t, i) {
    return '<button class="kt' + (t.hot ? ' hot' : '') + '"' +
      (t.go ? ' data-go="' + t.go + '"' : '') + '>' +
      '<span class="k">' + esc(t.k) + '</span>' +
      '<span class="v">' + t.v + '<em>' + t.u + '</em></span>' +
      (t.sub || '') + '</button>';
  }).join('');
  Array.prototype.forEach.call($('kpi').children, function (b2) {
    if (b2.dataset.go) b2.onclick = function () { setTab(b2.dataset.go); };
  });

  var q = S.st.quality || {}, f = S.st.flight;
  var ago = daysAgo(S.st.date);
  var m = mspec();
  $('meta-line').innerHTML =
    '<b>' + esc(m.short) + '</b> · 촬영 ' + fmtDate(S.st.date) +
    (f ? ' ' + hm(f.start) : '') + ' (' + (ago <= 0 ? '오늘' : ago + '일 전') + ')' +
    ' · 수면 ' + ha(b.water_ha) + ' ha · 겹침 ' + (q.count_median || '—') + '장' +
    (q.shore_ratio ? ' · <span class="warn">물가 편중 ' + q.shore_ratio.toFixed(1) + '배</span>' : '');
}

/* ── 현황 리스트 ──────────────────────────────────────────── */
function renderNowList() {
  var box = $('now-list');
  box.innerHTML = '';
  if (S.view === 'hot') return renderHotList(box);
  if (S.view === 'site') return renderSiteList(box);
  return renderPinList(box);
}

function renderHotList(box) {
  var hs = blk().hotspots || [];
  if (!hs.length) { box.innerHTML = '<div class="empty">짙음 이상 구역이 없습니다.</div>'; return; }
  hs.forEach(function (h, i) {
    var r = el('button', 'row');
    r.innerHTML =
      '<span class="ic" style="background:' + rampHex(h.value.p90) + '">' + (i + 1) + '</span>' +
      '<span class="tx"><span class="t1">구역 ' + esc(h.id) + ' · ' +
      esc(gname(h.value.p90)) + '</span>' +
      '<span class="t2">p90 ' + val(h.value.p90) + esc(unit()) + ' · 최대 ' +
      val(h.value.max) + ' · 반경 약 ' + h.radius_m + ' m</span></span>' +
      '<span class="rt"><b>' + ha(h.ha) + '</b>ha</span>';
    r.onclick = function () { openHotspot(h); };
    box.appendChild(r);
  });
  box.insertAdjacentHTML('afterend', '');
}

function renderSiteList(box) {
  var ss = blk().sites || [];
  if (!ss.length) {
    box.innerHTML = '<div class="empty">감시지점이 등록되어 있지 않습니다.<br>' +
      '<span style="font-size:12px">v8/data/ndci/config/sites.json</span></div>';
    return;
  }
  ss.forEach(function (s) {
    var has = s.value != null;
    var r = el('button', 'row');
    r.innerHTML =
      '<span class="ic" style="background:' +
        (has ? rampHex(s.value.p90) : 'var(--gray)') + '">' +
        (has ? esc(gname(s.value.p90).slice(0, 1)) : '—') + '</span>' +
      '<span class="tx"><span class="t1">' + esc(s.name) +
        (s.sample ? '<span class="sample">샘플</span>' : '') + '</span>' +
      '<span class="t2">반경 ' + s.radius_m + ' m · 짙음이상 ' + ha(s.act_ha) +
        ' ha · 심각 ' + ha(s.severe_ha) + ' ha' +
        (s.severe_m != null ? ' · 심각구역 ' + s.severe_m + ' m 앞' : '') + '</span></span>';
    r.onclick = function () { openSite(s); };
    box.appendChild(r);
  });
}

function renderPinList(box) {
  var rows = (S.ops.crew || []).map(function (c) {
    return { t1: c.name + (c.sample ? '<span class="sample">샘플</span>' : ''),
             t2: c.role + ' · ' + c.people + '명' + (c.boat ? ' · ' + c.boat : ''),
             rt: c.status, ic: '반', col: '#5856d6', on: function () { openCrew(c); } };
  }).concat((S.ops.assets || []).map(function (a) {
    return { t1: a.name + (a.sample ? '<span class="sample">샘플</span>' : ''),
             t2: a.kind, rt: a.state, ic: a.kind.slice(0, 1), col: '#30b0c7',
             on: function () { focus(a.lat, a.lon, 17); } };
  }));
  rows.forEach(function (o) {
    var r = el('button', 'row');
    r.innerHTML = '<span class="ic" style="background:' + o.col + '">' + esc(o.ic) + '</span>' +
      '<span class="tx"><span class="t1">' + o.t1 + '</span><span class="t2">' +
      esc(o.t2) + '</span></span><span class="rt">' + esc(o.rt) + '</span>';
    r.onclick = o.on;
    box.appendChild(r);
  });
}

/* ── 경보 ─────────────────────────────────────────────────── */
function renderAlerts() {
  var box = $('alert-scroll');
  var ev = S.st.events || [];
  var real = ev.filter(function (e) { return e.level !== '확인'; });
  var chk = ev.filter(function (e) { return e.level === '확인'; });

  box.innerHTML = '<div class="sec-h">' + fmtDate(S.date) + ' 비행 · 발령 ' + real.length +
    '건 · 확인 ' + chk.length + '건</div>';
  box.appendChild(evList(real, '발령된 경보가 없습니다.'));
  box.insertAdjacentHTML('beforeend',
    '<button class="fold" id="fold">판정을 믿기 전에 볼 것 ' + chk.length + '건<i></i></button>');
  var wrap = el('div', 'folded');
  wrap.appendChild(evList(chk, '따로 확인할 것이 없습니다.'));
  box.appendChild(wrap);
  $('fold').onclick = function () {
    var on = wrap.classList.toggle('open');
    $('fold').classList.toggle('open', on);
  };
  box.insertAdjacentHTML('beforeend',
    '<p class="note">경보 임계값은 <b>v8/service/alert/rules.py</b> 한 곳에 있습니다. ' +
    '여기서 발령하는 것은 드론 분포 기반 내부 경보이며, 법정 조류경보(관심·경계·조류대발생)는 ' +
    '채수 지점 남조류 세포수 기준이라 이 규칙으로 발령할 수 없습니다.</p>');
}

function evList(evs, emptyMsg) {
  var box = el('div', 'list');
  if (!evs.length) { box.innerHTML = '<div class="empty">' + emptyMsg + '</div>'; return box; }
  evs.forEach(function (e) {
    var c = LEVEL_COLOR[e.level];
    var d = el('div', 'ev');
    d.innerHTML = '<span class="lvbar" style="background:' + c + '"></span>' +
      '<div class="in"><div class="h"><span class="lv" style="background:' + c + '">' +
      esc(e.level) + '</span><span class="t">' + esc(e.title) + '</span></div>' +
      '<div class="d">' + esc(e.detail) + '</div>' +
      (e.target ? '<div class="go">지도에서 보기 ›</div>' : '') + '</div>';
    if (e.target) d.onclick = function () { focus(e.target.lat, e.target.lon, 16); };
    box.appendChild(d);
  });
  return box;
}

/* ── 대응 ─────────────────────────────────────────────────── */
function renderOps() {
  var box = $('ops-body');
  box.innerHTML = '';
  if (S.opsView === 'ticket') return renderTickets(box);
  return renderCrew(box);
}

function renderTickets(box) {
  var ts = (S.ops.tickets || []).slice().sort(function (a, b) {
    var o = { '진행': 0, '대기': 1, '완료': 2 };
    return (o[a.status] - o[b.status]) || (a.id < b.id ? -1 : 1);
  });
  var open = ts.filter(function (t) { return t.status !== '완료'; });
  box.insertAdjacentHTML('beforeend',
    '<div class="sec-h">진행 중 ' + open.length + '건 · 전체 ' + ts.length + '건</div>');
  if (!ts.length) {
    box.insertAdjacentHTML('beforeend',
      '<div class="list"><div class="empty">발행된 지시가 없습니다.<br>' +
      '현황 탭에서 핫스팟을 눌러 발행하십시오.</div></div>');
  } else {
    var list = el('div', 'list');
    ts.forEach(function (t) {
      var col = t.value_p90 == null ? 'var(--gray)' : rampHex(t.value_p90, t.method);
      var r = el('button', 'row');
      r.innerHTML =
        '<span class="ic" style="background:' + col + '">' +
          esc((WORK_ICON[t.work] || '작업').slice(0, 2)) + '</span>' +
        '<span class="tx"><span class="t1">' + esc(t.id + ' · ' + t.work) + '</span>' +
        '<span class="t2">' + esc(t.source) + ' · ' + ha(t.ha) + ' ha · ' +
          esc(assigneeName(t.assignee) || '미배정') +
          (t.due ? ' · 기한 ' + esc(t.due) : '') + '</span></span>' +
        '<span class="rt"><b>' + esc(t.status) + '</b>' +
          esc((t.created_at || '').slice(5, 10)) + '</span>';
      r.onclick = function () { openTicket(t); };
      list.appendChild(r);
    });
    box.appendChild(list);
  }
  box.insertAdjacentHTML('beforeend',
    '<p class="note">지시의 대상 좌표는 판정에서 그대로 옵니다 — 사람이 지도를 보고 옮겨 적지 않습니다. ' +
    '대응 전후를 같은 좌표로 되짚을 수 있어야 효과를 잴 수 있기 때문입니다. ' +
    '좌표는 물가 ' + S.cfg.shore_m + ' m 를 깎고 뽑았습니다(혼합화소 오탐으로 헛출동하지 않도록).</p>');
}

function assigneeName(id) {
  var c = (S.ops.crew || []).filter(function (x) { return x.id === id; })[0];
  return c ? c.name : null;
}

function renderCrew(box) {
  box.insertAdjacentHTML('beforeend', '<div class="sec-h">대응 인력</div>');
  var l1 = el('div', 'list');
  (S.ops.crew || []).forEach(function (c) {
    var r = el('button', 'row');
    r.innerHTML = '<span class="ic" style="background:#5856d6">반</span>' +
      '<span class="tx"><span class="t1">' + esc(c.name) +
      (c.sample ? '<span class="sample">샘플</span>' : '') + '</span>' +
      '<span class="t2">' + esc(c.role) + ' · ' + c.people + '명' +
      (c.boat ? ' · ' + esc(c.boat) : '') + ' · ' + esc(c.tel || '') + '</span></span>' +
      '<span class="rt"><b>' + esc(c.status) + '</b>' +
      (c.reported_at ? hm(c.reported_at) : '') + '</span>';
    r.onclick = function () { openCrew(c); };
    l1.appendChild(r);
  });
  box.appendChild(l1);

  box.insertAdjacentHTML('beforeend', '<div class="sec-h">대응 장비</div>');
  var l2 = el('div', 'list');
  (S.ops.assets || []).forEach(function (a) {
    var r = el('button', 'row');
    r.innerHTML = '<span class="ic" style="background:#30b0c7">' + esc(a.kind.slice(0, 1)) + '</span>' +
      '<span class="tx"><span class="t1">' + esc(a.name) +
      (a.sample ? '<span class="sample">샘플</span>' : '') + '</span>' +
      '<span class="t2">' + esc(a.kind) + '</span></span>' +
      '<span class="rt"><b>' + esc(a.state) + '</b></span>';
    r.onclick = function () { focus(a.lat, a.lon, 17); };
    l2.appendChild(r);
  });
  box.appendChild(l2);
  box.insertAdjacentHTML('beforeend',
    '<p class="note">인력·장비는 아직 <b>샘플</b>입니다. 실제 편성표·장비 대장을 받으면 ' +
    'v8/data/ndci/ops/*.json 을 교체하고 v8/service/ops/seed.py 를 지웁니다. ' +
    '현장 앱이 붙으면 위치·상태는 POST /api/crew 로 들어옵니다.</p>');
}

/* ── 정보 ─────────────────────────────────────────────────── */
function renderInfo() {
  var st = S.st, q = st.quality || {};

  var scales = S.cfg.methods.filter(function (m) { return st.methods[m.id]; })
    .map(function (m) {
      var b = st.methods[m.id], sc = m.scale;
      var grad = sc.ramp.map(function (x) {
        return x[1] + ' ' + (x[0] * 100).toFixed(0) + '%';
      }).join(', ');
      var ticks = sc.ticks.map(function (t) {
        return '<i style="left:' + (t.t * 100).toFixed(1) + '%"></i>';
      }).join('');
      var rows = sc.ticks.slice().reverse().map(function (t, k) {
        var i = sc.ticks.length - k;              // 이 기준선 이상인 등급 칸
        var cum = 0;
        for (var q = i; q < b.grade_ha.length; q++) cum += b.grade_ha[q];
        return '<div class="row"><span class="ic" style="background:' +
          rampHex(t.v, m.id) + '"></span>' +
          '<span class="tx"><span class="t1">' + esc(t.name) + ' 이상' +
          (t.name === '짙음' ? ' — 대응 대상' : (t.name === '심각' ? ' — 경보' : '')) + '</span>' +
          '<span class="t2">' + (m.unit ? t.v + ' ' + m.unit : t.v) + ' 이상</span></span>' +
          '<span class="rt">' + ha(cum) + ' ha</span></div>';
      }).join('');
      return '<div class="sec-h">' + esc(m.label) +
             (m.id === st.primary ? ' · 경보 기준' : ' · 대조용') + '</div>' +
             '<div class="card doc"><div class="cbar big">' +
               '<span class="ramp" style="background:linear-gradient(90deg,' + grad + ')"></span>' +
               ticks + '</div>' +
             '<div class="cnum"><span>' + sc.range[0] + (m.unit ? ' ' + m.unit : '') +
               '</span><span>' + sc.range[1] + '</span></div>' +
             '<p style="margin-top:8px">화면은 이 구간을 <b>연속</b>으로 칠합니다. ' +
             '아래 기준선은 색이 아니라 <b>면적 집계·핫스팟·경보</b>가 쓰는 값입니다.</p></div>' +
             '<div class="list">' + rows + '</div>' +
             '<p class="note">' + esc(m.note) + '<br><b>기준선 근거</b> ' + esc(sc.basis) + '</p>';
    }).join('');

  var cmp = '';
  if (st.compare && st.compare.act && st.compare.act.iou != null) {
    var c = st.compare, A = st.methods[c.a], B = st.methods[c.b];
    cmp = '<div class="sec-h">두 판정은 얼마나 같은가</div>' +
      '<div class="list">' +
        infoRow('짙음 이상 겹침', Math.round(c.act.iou * 100) + '% (' + ha(c.act.both_ha) + ' ha)') +
        infoRow('심각 겹침', (c.severe.iou == null ? '—' :
          Math.round(c.severe.iou * 100) + '% (' + ha(c.severe.both_ha) + ' ha)')) +
        infoRow('공통 수면', ha(c.common_ha) + ' ha') +
      '</div>' +
      '<p class="note"><b>물 판별은 둘이 같은 것을 씁니다</b> — NDWI(Green, NIR) &gt; 0. ' +
      '그래서 차이는 "물의 범위"가 아니라 그 물 안에서 <b>어디를 녹조로 보나</b> 뿐입니다. ' +
      '단위가 다르므로(무차원 vs µg/L) 등급 면적을 맞춘 뒤 자리를 비교합니다.</p>';
  }

  var off = S.cfg.methods.filter(function (m) { return !st.methods[m.id]; })
    .map(function (m) {
      var why = (st.skipped || {})[m.id];
      return '<div class="sec-h">' + esc(m.label) + (why ? ' — 이 굽기에서 제외' : ' — 준비 중') +
             '</div><div class="card doc">' +
             (why ? '<b class="warn">색인이 뺐습니다.</b><p>' + esc(why) + '</p>' : '') +
             '<p>' + esc(m.note) + '</p></div>';
    }).join('');

  $('info-scroll').innerHTML =
    scales + cmp + off +

    '<div class="sec-h">이 등급이 아닌 것</div>' +
    '<div class="card doc">' +
      '<b>농도가 아닙니다.</b><p>반사율 절대 스케일이 실제의 1/50~1/100 이라 ' +
      'Chl-a 기존식이 µg/L 로 나와도 그 절대값은 못 믿습니다(같은 날 물화소 중앙 ' +
      val(st.methods.chla ? st.methods.chla.value.p50 : 0, 'chla') + ' µg/L). ' +
      '실측 채수값과 회귀 보정을 붙이기 전까지는 <b>순서만</b> 쓰십시오.</p>' +
      '<b style="display:block;margin-top:12px">조류경보제 단계가 아닙니다.</b>' +
      '<p>법정 조류경보(관심·경계·조류대발생)는 채수 지점의 남조류 세포수 2회 연속 기준입니다. ' +
      '드론이 주는 것은 지점 농도가 아니라 <b>면적과 분포</b>입니다.</p>' +
    '</div>' +

    '<div class="sec-h">이 판정의 한계</div>' +
    '<div class="card doc">' +
      '<b class="warn">물가는 부풀려집니다.</b><p>물·육지가 섞인 화소는 육지 식생의 RedEdge 가 들어와 ' +
      '값이 치솟습니다. 이 비행 상위 10% 판정의 물가 편중은 ' +
      (q.shore_ratio || '—') + '배입니다. 그래서 <b>대응 좌표는 물가 ' +
      S.cfg.shore_m + ' m 를 깎고</b> 뽑고, 화면 레이어는 깎지 않은 값을 그립니다.</p>' +
      '<b style="display:block;margin-top:12px">안 찍은 곳은 "없음"이 아닙니다.</b>' +
      '<p>이 비행이 덮은 격자는 ' +
      (q.cov_frac == null ? '—' : Math.round(q.cov_frac * 100) + '%') +
      ' 입니다. 비어 있는 곳은 판정이 없는 것입니다.</p>' +
    '</div>' +

    '<div class="sec-h">이 화면의 자료</div>' +
    '<div class="list">' +
      infoRow('촬영', fmtDate(st.date) + (st.flight ?
        ' ' + hm(st.flight.start) + '–' + hm(st.flight.end) : '')) +
      infoRow('프레임', (q.frames_used || '—') + '장 사용' +
        (st.flight ? ' / ' + st.flight.frames + '장 촬영' : '')) +
      infoRow('격자', st.res_m + ' m/화소 · 겹침 중앙 ' + q.count_median + '장') +
      infoRow('센서', 'MicaSense RedEdge-M 5밴드') +
      infoRow('물 판별', 'NDWI(Green, NIR) > 0') +
      infoRow('판정 굽기', (st.source || 'v5') + ' — ' +
        (st.source === 'v3' ? 'map-tool 방사보정' : 'v1 반사율 + v3 매핑')) +
      infoRow('원본 RGB 굽기', (st.rgb_src || '—') +
        ' — map-tool 반사보정 (밴드 비율이 맞는 쪽)') +
      infoRow('합성', 'v3 — 물은 가중평균, 육지는 최선뷰') +
    '</div>' +
    '<p class="note">판정 산출은 v3 파이프라인이 굽고, 이 서비스는 구운 파일만 읽습니다. ' +
    '눈금을 바꾸면 <b>python v8/index.py --all</b> 로 과거 색인도 다시 구워야 합니다.</p>' +

    '<div class="brandline">' +
      '<img src="assets/logo_uos.png" alt="서울시립대학교" data-fallback="UOS">' +
      '<img src="assets/logo_kwater.png" alt="한국수자원공사" data-fallback="K-water">' +
    '</div>' +
    '<p class="note" style="text-align:center">서울시립대학교 · 한국수자원공사</p>';
  logoFallback();
}

function infoRow(k, v) {
  return '<div class="row"><span class="tx"><span class="t1">' + esc(k) + '</span></span>' +
         '<span class="rt">' + esc(v) + '</span></div>';
}

/* ── 바텀시트 ─────────────────────────────────────────────── */
var SNAP = ['peek', 'mid', 'full'], snapAt = 0;
function setSheet(s) {
  snapAt = SNAP.indexOf(s);
  $('sheet').className = 'sheet' + (s === 'peek' ? '' : ' ' + s);
}
function initSheet() {
  var g = $('grab'), y0 = 0, at = 0, moved = false;
  g.addEventListener('pointerdown', function (e) {
    y0 = e.clientY; at = snapAt; moved = false; g.setPointerCapture(e.pointerId);
  });
  g.addEventListener('pointermove', function (e) {
    if (!y0) return;
    var dy = e.clientY - y0;
    if (Math.abs(dy) > 26) {
      moved = true;
      setSheet(SNAP[Math.max(0, Math.min(2, at + (dy < 0 ? 1 : -1)))]);
      y0 = e.clientY; at = snapAt;
    }
  });
  g.addEventListener('pointerup', function () {
    if (!moved) setSheet(SNAP[(snapAt + 1) % 3]);
    y0 = 0;
  });
}

/* ── 모달 ─────────────────────────────────────────────────── */
function modal(html) {
  $('modal').hidden = false;
  $('modal-card').innerHTML = '<div class="m-grab"></div>' + html;
  $('modal').querySelector('.mask').onclick = closeModal;
}
function closeModal() { $('modal').hidden = true; }

/* 클릭한 자리만 원본 해상도로 다시 구워 보여 준다 (/api/crop).
   지도에 깔린 그림은 1.58 m/화소인데 원본은 0.297 m 다 — 물 위에 무엇이 떠 있는지는
   여기서만 보인다. 굽는 데 4~6초 걸리므로 버튼이 그동안 상태를 말한다. */
function loadCrop(lat, lon, btn) {
  var wrap = $('zoomwrap');
  if (!wrap) return;
  btn.disabled = true;
  btn.textContent = '원본을 굽는 중… (4~6초)';
  fetch('/api/crop?date=' + S.date + '&lat=' + lat + '&lon=' + lon + '&m=150')
    .then(function (r) {
      if (!r.ok) throw new Error('no crop');
      var res = r.headers.get('X-Res-M');
      return r.blob().then(function (b) { return [b, res]; });
    })
    .then(function (x) {
      wrap.innerHTML = '<img class="crop" src="' + URL.createObjectURL(x[0]) + '">' +
        '<div class="sub crop-cap">원본 ' + x[1] + ' m/화소 · 한 변 300 m · ' +
        '겹침 평균을 안 한 <b>한 장</b>이라 물결·부유물·태양반사가 그대로 보입니다.</div>';
      btn.textContent = '원본 확대 — 다시 굽기';
      btn.disabled = false;
    })
    .catch(function () {
      wrap.innerHTML = '<div class="sub">그 자리에는 원본이 없습니다.</div>';
      btn.textContent = '원본 확대 — 물 위를 눈으로 확인';
      btn.disabled = false;
    });
}

function openHotspot(h) {
  focus(h.lat, h.lon, 17);
  modal(
    '<div class="m-title">구역 ' + esc(h.id) + ' · ' + esc(gname(h.value.p90)) + '</div>' +
    '<div class="m-sub">면적 ' + ha(h.ha) + ' ha · 반경 약 ' + h.radius_m + ' m · ' +
      h.lat.toFixed(5) + ', ' + h.lon.toFixed(5) + '</div>' +
    '<div class="list">' +
      infoRow('판정', mspec().label + (isPrimary() ? ' (경보 기준)' : ' (대조용)')) +
      infoRow('값 중앙', val(h.value.p50) + unit()) +
      infoRow('값 p90 / 최대', val(h.value.p90) + ' / ' + val(h.value.max)) +
      infoRow('겹친 프레임', h.count_median + '장 (산포 ' + h.std_median.toFixed(3) + ')') +
      infoRow('UTM 52N', h.utm[0] + ', ' + h.utm[1]) +
    '</div>' +
    '<div id="zoomwrap"></div>' +
    '<button class="btn" id="zm">원본 확대 — 물 위를 눈으로 확인</button>' +
    '<button class="btn" id="mk">이 구역으로 출동 지시</button>' +
    '<button class="btn sec" id="cl">닫기</button>');
  $('zm').onclick = function () { loadCrop(h.lat, h.lon, this); };
  $('mk').onclick = function () { openTicketForm(h); };
  $('cl').onclick = closeModal;
}

function openSite(s) {
  focus(s.lat, s.lon, 16);
  var has = s.value != null;
  modal(
    '<div class="m-title">' + esc(s.name) + (s.sample ? '<span class="sample">샘플</span>' : '') + '</div>' +
    '<div class="m-sub">' + esc(s.kind) + ' · 반경 ' + s.radius_m + ' m 안을 봅니다.' +
      (s.note ? '<br>' + esc(s.note) : '') + '</div>' +
    '<div class="list">' +
      infoRow('반경 안 값', has ? val(s.value.p90) + unit() + ' (p90 · ' +
              gname(s.value.p90) + ')' : '판정 없음') +
      infoRow('짙음 이상', ha(s.act_ha) + ' ha') +
      infoRow('심각', ha(s.severe_ha) + ' ha') +
      infoRow('심각구역까지', s.severe_m == null ? '800 m 밖' : s.severe_m + ' m') +
      infoRow('반경 안 수면', ha(s.water_ha) + ' ha') +
    '</div>' +
    '<button class="btn sec" id="cl">닫기</button>');
  $('cl').onclick = closeModal;
}

function openTicketForm(h) {
  var works = S.cfg.works.map(function (w) {
    return '<option value="' + esc(w) + '">' + esc(w) + '</option>';
  }).join('');
  var crew = '<option value="">미배정</option>' + (S.ops.crew || []).map(function (c) {
    return '<option value="' + esc(c.id) + '">' + esc(c.name + ' · ' + c.role) + '</option>';
  }).join('');
  var today = new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10);
  modal(
    '<div class="m-title">출동 지시</div>' +
    '<div class="m-sub">대상 ' + esc(h.id) + ' · ' + ha(h.ha) + ' ha · ' +
      h.lat.toFixed(5) + ', ' + h.lon.toFixed(5) + '<br>' + esc(mspec().label) +
      ' 판정 · 좌표는 판정에서 그대로 옵니다.' +
      (isPrimary() ? '' : '<br><b>대조용 판정입니다 — 경보는 ' +
        esc(S.st.methods[S.st.primary].short) + ' 기준입니다.</b>') + '</div>' +
    '<div class="fld"><label>작업</label><select id="f-work">' + works + '</select></div>' +
    '<div class="fld"><label>담당</label><select id="f-who">' + crew + '</select></div>' +
    '<div class="fld"><label>기한</label><input id="f-due" type="date" value="' + today + '"></div>' +
    '<div class="fld"><label>메모</label><input id="f-memo" type="text" placeholder="선택"></div>' +
    '<button class="btn" id="ok">지시 발행</button>' +
    '<button class="btn sec" id="cl">취소</button>');
  $('cl').onclick = closeModal;
  $('ok').onclick = function () {
    $('ok').textContent = '발행 중…';
    post('/api/ticket', { date: S.date, method: S.method, hotspot: h.id, work: $('f-work').value,
                          assignee: $('f-who').value || null, due: $('f-due').value,
                          memo: $('f-memo').value })
      .then(reloadOps).then(function () { closeModal(); S.opsView = 'ticket'; setTab('ops'); });
  };
}

function openTicket(t) {
  var next = { '대기': '진행', '진행': '완료' }[t.status];
  modal(
    '<div class="m-title">' + esc(t.id) + ' · ' + esc(t.work) + '</div>' +
    '<div class="m-sub">' + esc(t.source) + ' · ' + fmtDate(t.date) + ' 비행 판정 기준</div>' +
    '<div class="list">' +
      infoRow('상태', t.status) +
      infoRow('담당', assigneeName(t.assignee) || '미배정') +
      infoRow('대상', ha(t.ha) + ' ha' +
              (t.value_p90 == null ? '' : ' · ' + gname(t.value_p90, t.method))) +
      infoRow('좌표', t.lat.toFixed(5) + ', ' + t.lon.toFixed(5)) +
      infoRow('기한', t.due || '—') +
      infoRow('발행', (t.created_at || '').replace('T', ' ').slice(0, 16)) +
      (t.done_at ? infoRow('완료', t.done_at.replace('T', ' ').slice(0, 16)) : '') +
      (t.memo ? infoRow('메모', t.memo) : '') +
    '</div>' +
    '<button class="btn sec" id="go">지도에서 보기</button>' +
    (next ? '<button class="btn" id="nx">' + next + ' 로 바꾸기</button>' : '') +
    '<button class="btn sec" id="cl">닫기</button>');
  $('cl').onclick = closeModal;
  $('go').onclick = function () { closeModal(); focus(t.lat, t.lon, 17); };
  if (next) $('nx').onclick = function () {
    post('/api/ticket', { id: t.id, status: next }).then(reloadOps).then(closeModal);
  };
}

function openCrew(c) {
  var btns = S.cfg.crew_status.map(function (s) {
    return '<button class="btn' + (s === c.status ? '' : ' sec') + '" data-s="' + esc(s) + '">' +
           esc(s) + '</button>';
  }).join('');
  modal(
    '<div class="m-title">' + esc(c.name) + '</div>' +
    '<div class="m-sub">' + esc(c.role) + ' · ' + c.people + '명' +
      (c.boat ? ' · ' + esc(c.boat) : '') + ' · ' + esc(c.tel || '') +
      (c.reported_at ? '<br>최종 보고 ' + c.reported_at.replace('T', ' ').slice(0, 16) : '') + '</div>' +
    '<div class="fld"><label>상태 바꾸기</label>' + btns + '</div>' +
    '<button class="btn sec" id="cl">닫기</button>');
  $('cl').onclick = closeModal;
  Array.prototype.forEach.call($('modal-card').querySelectorAll('[data-s]'), function (b) {
    b.onclick = function () {
      post('/api/crew', { id: c.id, status: b.dataset.s }).then(reloadOps).then(closeModal);
    };
  });
}

function reloadOps() {
  return get('/api/ops').then(function (o) {
    S.ops = o; renderOps(); renderNowList(); renderKPI(); renderSide(); drawPins();
  });
}

/* ── 촬영일 고르기 ────────────────────────────────────────────
   S.dates 는 **최신 먼저**다. 이전 비행(더 과거)은 뒤쪽에 있다. */
function dateIndex() {
  for (var i = 0; i < S.dates.length; i++) if (S.dates[i].date === S.date) return i;
  return 0;
}

function stepDate(dir) {          // dir = +1 과거로, -1 최신으로
  var i = dateIndex() + dir;
  if (i < 0 || i >= S.dates.length) return;
  loadDate(S.dates[i].date);
}

function loadDate(d) {
  if (d === S.date) return;
  S.date = d; fitted = false;
  say('불러오는 중…');
  get('/api/status?date=' + d).then(function (st) {
    S.st = st;
    if (!st.methods[S.method]) S.method = st.primary;
    renderAll();
    if (S.split) drawRGB2();
    return drawOverlay();
  });
}

function say(m) {
  var e = $('date-lbl');
  if (e) e.textContent = m === '불러오는 중…' ? '…' : fmtDate(S.date);
}

function renderDateNav() {
  var i = dateIndex();
  $('date-prev').disabled = (i >= S.dates.length - 1);   // 더 과거가 없다
  $('date-next').disabled = (i <= 0);                    // 더 최신이 없다
  $('date-lbl').textContent = fmtDate(S.date);
  var f = S.st.flight;
  $('date-sub').textContent = (f ? hm(f.start) + '–' + hm(f.end) : '') +
    ' · ' + (i + 1) + '/' + S.dates.length + ' 회차';
}

/* 목록 한 줄 — 날짜 고르는 곳 어디서나 같은 모양 */
function dateRow(d, cur) {
  var t = d.top, dl = d.delta;
  return '<button class="row drow' + (d.date === cur ? ' on' : '') + '" data-d="' + d.date + '">' +
    '<span class="ic" style="background:' + (t ? LEVEL_COLOR[t.level] : 'var(--gray)') + '">' +
      (t ? esc(t.level.slice(0, 1)) : '—') + '</span>' +
    '<span class="tx"><span class="t1">' + fmtDate(d.date) +
      (d.flight ? ' <span style="font-weight:400;color:var(--sec)">' +
        hm(d.flight.start) + '</span>' : '') + '</span>' +
    '<span class="t2">' + (t ? esc(t.title) : '사건 없음') + '</span></span>' +
    '<span class="rt"><b>' + ha(d.act_ha) + '</b>ha' +
      (dl && dl.act_ha != null ? '<em class="' + (dl.act_ha > 0 ? 'up' : 'dn') + '">' +
        (dl.act_ha > 0 ? '▲' : '▼') + ha(Math.abs(dl.act_ha)) + '</em>' : '') +
    '</span></button>';
}

function bindDateRows(root) {
  Array.prototype.forEach.call(root.querySelectorAll('[data-d]'), function (b) {
    b.onclick = function () { closeModal(); loadDate(b.dataset.d); };
  });
}

function pickDate() {
  modal('<div class="m-title">촬영일</div>' +
        '<div class="m-sub">고정 눈금이라 날짜끼리 바로 비교됩니다. ' +
        '오른쪽 수치는 대응 대상 면적과 직전 비행 대비 증감입니다.</div>' +
        '<div class="list">' +
          S.dates.map(function (d) { return dateRow(d, S.date); }).join('') +
        '</div>' +
        '<button class="btn sec" id="cl">닫기</button>');
  $('cl').onclick = closeModal;
  bindDateRows($('modal-card'));
}

document.addEventListener('DOMContentLoaded', boot);

