/* 진단 뷰어 — 녹조누리 판(#pane-viewer) 안에서 돈다.
 *
 * 원본 greenalgae/viewer/web/app.js (얹기 로직) + nuri.js (검사대 어댑터) 를 한 IIFE 로 합쳤다.
 * 전역에 남는 것은 window.VIEWER 하나다:
 *
 *     VIEWER.mount(root)   조각(viewer.html)을 root 에 넣고 지도·배선·첫 자료 읽기. 한 번.
 *     VIEWER.show()        판이 보인다 — 지도 크기 다시 재기 · 미뤄 둔 범위 맞추기
 *     VIEWER.hide()        판이 숨는다 — 지도 상태는 그대로
 *     VIEWER.open(date)    촬영일 바로 열기 (없는 날이면 무시)
 *
 * 서버는 PNG 를 EPSG:4326 으로 워핑해서 주고, 경계는 X-Bounds 헤더에 [w,s,e,n] 로 온다.
 * 주소는 api/viewer/… (셸 서버가 옛 /api/… 로 넘긴다).
 *
 * ⚠ 판이 display:none 인 동안 만든 지도는 크기가 0 이다 — 그때 fitBounds 를 부르면
 *   줌이 망가진다. 범위 맞추기는 needFit 에 적어 두고 show() 에서 한다. */
(function () {
  'use strict';

  var root = null, active = false;
  var map = null, base = {}, baseKind = 'sat';
  var dates = [], curDate = null, layers = [], st = {};
  var fitted = false, needFit = false;
  var mode = 'warp', shoreM = 0;
  /* 나눠 보기 — 오른쪽에 드론 RGB. sp.f 는 경계의 가로 위치(0~1). */
  var sp = { on: false, f: 0.5, id: null, layer: null, url: null, busy: false };

  var MODE_NOTE = {
    warp:    'EPSG:4326 재투영 후 표시 (기본) · V-World 위성 타일 대조: 회전 −0.079°, '
           + '이동 3.8 m (산포 ±6.2 m, 0과 구분 불가)',
    maptool: 'map/run.py 방식 · UTM 격자 직접 표시 · 격자북–진북 차이만큼 회전 '
           + '(수렴각 −0.84° · 실측 회전 −0.356° · 모서리 32~42 m) · map/ 화면 대조용'
  };
  var BASE = [{ b: 'sat', n: '위성' }, { b: 'plain', n: '일반' }, { b: 'none', n: '없음' }];

  /* 찾기는 전부 판 안에서만 — 셸과 다른 앱이 같은 문서에 있다 */
  function $(id) { return root ? root.querySelector('#' + id) : null; }
  function each(list, fn) { Array.prototype.forEach.call(list, fn); }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function fmtDate(d) {
    return d.length === 8 ? d.slice(0, 4) + '-' + d.slice(4, 6) + '-' + d.slice(6) : d;
  }
  function say(m) { var e = $('status'); if (e) e.textContent = m; }
  function visible() {
    var el = $('vw-map');
    return !!(active && el && el.clientWidth > 0 && el.clientHeight > 0);
  }

  function tiles(kind) {
    var u = kind === 'sat'
      ? 'https://xdworld.vworld.kr/2d/Satellite/service/{z}/{x}/{y}.jpeg'
      : 'https://xdworld.vworld.kr/2d/Base/service/{z}/{x}/{y}.png';
    return L.tileLayer(u, { maxZoom: 19, attribution: 'V-World' });
  }

  /* ── 시작 ─────────────────────────────────────────────────── */
  function init() {
    map = L.map($('vw-map'), { zoomControl: true }).setView(
      (window.NURI && NURI.region && NURI.region.center) || [36.436, 127.579],
      (window.NURI && NURI.region && NURI.region.zoom) ? Math.max(NURI.region.zoom - 1, 10) : 13);
    base.sat = tiles('sat');
    base.plain = tiles('plain');
    base.sat.addTo(map);

    buildChips();
    $('mode-note').textContent = MODE_NOTE[mode];
    each($('mode').children, function (b) {
      b.onclick = function () {
        if (mode === b.dataset.m) return;
        each($('mode').children, function (x) { x.classList.remove('on'); });
        b.classList.add('on');
        mode = b.dataset.m;
        $('mode-note').textContent = MODE_NOTE[mode];
        redraw();
      };
    });
    $('shore').oninput = function () {
      $('shore-v').textContent = this.value + ' m';
      $('roCut').textContent = this.value + ' m';       /* 판독의 「물가 제외」도 같이 */
    };
    $('shore').onchange = function () { shoreM = +this.value; redraw(); };
    $('fit').onclick = fit;
    $('dSel').onchange = function () { pickDate(this.value); };
    $('dPrev').onclick = function () { step(-1); };
    $('dNext').onclick = function () { step(1); };
    splitInit();
    fillReadout(null);
  }

  function loadDates() {
    return fetch('api/viewer/dates').then(function (r) { return r.json(); }).then(function (j) {
      dates = j.dates || [];
      if (!dates.length) { say('sfm/<YYYYMMDD>/ 정사영상 없음'); syncDates(); return; }
      var sel = $('dSel');
      sel.innerHTML = dates.map(function (d) {
        return '<option value="' + d + '">' + fmtDate(d) + '</option>';
      }).join('');
      pickDate(dates[0]);
    }).catch(function () { say('서버 연결 실패'); });
  }

  /* ── 배경 칩 — 지도 위 ───────────────────────────────────── */
  function buildChips() {
    var box = $('baseChips');
    box.innerHTML = '';
    BASE.forEach(function (o) {
      var c = document.createElement('button');
      c.className = 'chip' + (o.b === baseKind ? ' on' : '');
      c.innerHTML = '<span>' + o.n + '</span>';
      c.onclick = function () {
        baseKind = o.b;
        each(box.children, function (x) { x.classList.toggle('on', x === c); });
        map.removeLayer(base.sat); map.removeLayer(base.plain);
        if (base[o.b]) base[o.b].addTo(map);
      };
      box.appendChild(c);
    });
  }

  /* ── 촬영일 ──────────────────────────────────────────────── */
  function syncDates() {
    var i = dates.indexOf(curDate);
    if (curDate) $('dSel').value = curDate;
    $('dPrev').disabled = i <= 0;
    $('dNext').disabled = i < 0 || i >= dates.length - 1;
  }
  function step(dir) {
    var j = dates.indexOf(curDate) + dir;
    if (j >= 0 && j < dates.length) pickDate(dates[j]);
  }

  function pickDate(d) {
    if (curDate === d || dates.indexOf(d) < 0) return;
    curDate = d; fitted = false; needFit = false;
    syncDates();
    Object.keys(st).forEach(function (k) {
      if (st[k].layer) map.removeLayer(st[k].layer);
      if (st[k].url) URL.revokeObjectURL(st[k].url);
    });
    st = {};
    splitClear();
    fillReadout(null);

    say('레이어 목록을 읽는 중…');
    fetch('api/viewer/layers?date=' + d).then(function (r) { return r.json(); }).then(function (j) {
      if (curDate !== d) return;                 /* 그새 다른 날로 넘어갔다 */
      layers = j.layers || [];
      buildPanel();
      // 첫 화면 — 정사영상 한 장은 켜 둔다
      if (layers.length) toggle(layers[0].id, true);
      splitLoad();
      say('레이어 ' + layers.length + '개 · 체크 시 지도 표시');
    }).catch(function () { say('레이어 목록 읽기 실패'); });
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
    $('ly-' + id).classList.toggle('on', on);
    if (!on) {
      if (s.layer) { map.removeLayer(s.layer); s.layer = null; }
      fillReadout(null);
      return;
    }
    if (s.layer) { s.layer.addTo(map); return; }
    if (s.busy) return;

    s.busy = true;
    $('ly-' + id).classList.add('busy');
    say('그리는 중… (' + (layers.find(function (l) { return l.id === id; }) || {}).label + ')');

    var d = curDate;
    fetch('api/viewer/layer?date=' + d + '&id=' + id + '&mode=' + mode + '&shore=' + shoreM)
      .then(function (r) {
        if (!r.ok) throw new Error('layer ' + r.status);
        var b = JSON.parse(r.headers.get('X-Bounds'));   // [w, s, e, n]
        var hdr = r.headers.get('X-Stats');
        if (hdr) showStats(JSON.parse(hdr));
        return r.blob().then(function (bl) { return { b: b, u: URL.createObjectURL(bl) }; });
      })
      .then(function (o) {
        if (curDate !== d || !st[id]) { URL.revokeObjectURL(o.u); return; }
        var bd = [[o.b[1], o.b[0]], [o.b[3], o.b[2]]];   // [[s,w],[n,e]]
        s.url = o.u;
        s.layer = L.imageOverlay(o.u, bd, { opacity: s.opacity, interactive: false });
        s.bounds = bd;
        if ($('ck-' + id).checked) s.layer.addTo(map);
        if (!fitted) { fitted = true; fitTo(bd); }
        say('표시 완료');
        splitLoad();               // 출처가 바뀌었으면 오른쪽 RGB 도 따라간다
      })
      .catch(function (e) {
        say('실패: ' + e.message);
        var ck = $('ck-' + id); if (ck) ck.checked = false;
        var ly = $('ly-' + id); if (ly) ly.classList.remove('on');
      })
      .finally(function () {
        s.busy = false;
        var ly = $('ly-' + id); if (ly) ly.classList.remove('busy');
      });
  }

  /* 판이 안 보이면 크기가 0 이라 지금 맞출 수 없다 — show() 로 미룬다 */
  function fitTo(bd) {
    if (visible()) { needFit = false; map.fitBounds(bd, { padding: [24, 24] }); }
    else needFit = true;
  }

  /* 방식을 바꾸면 켜져 있던 것만 다시 받아 온다 (지도 위치는 그대로 둔다) */
  function redraw() {
    var on = Object.keys(st).filter(function (k) { return st[k].layer; });
    Object.keys(st).forEach(function (k) {
      if (st[k].layer) map.removeLayer(st[k].layer);
      if (st[k].url) URL.revokeObjectURL(st[k].url);
      st[k].layer = null; st[k].url = null; st[k].bounds = null;
    });
    splitClear();
    splitLoad();
    if (!on.length) { say('표시 방식: ' + mode); return; }
    on.forEach(function (k) { toggle(k, true); });
  }

  /* ── 나눠 보기 ────────────────────────────────────────────────
     오른쪽 절반만 드론 RGB 로 덮는다. 판정 레이어 위에 와야 하므로 전용 pane 을 쓴다.

     ⚠ clip-path 는 요소 좌표계에서 잰다. pane 은 지도와 함께 끌려다니므로 화면좌표를
       그대로 쓰면 지도를 움직일 때 경계가 같이 밀린다. 매 프레임 pane 좌표로 환산한다. */
  function splitPane() {
    if (!map.getPane('rgbSplit')) {
      var p = map.createPane('rgbSplit');
      p.style.zIndex = 450;                      // overlayPane(400) 위 · marker(600) 아래
      p.style.pointerEvents = 'none';
    }
    return map.getPane('rgbSplit');
  }

  function splitClip() {
    var w = map.getSize().x, x = Math.round(w * sp.f);
    $('swipe').style.left = x + 'px';
    var pane = map.getPane('rgbSplit');
    if (!pane) return;
    // 화면 x → pane(레이어) x. 지도를 끌어도 경계가 화면에 고정된다.
    var lx = map.containerPointToLayerPoint([x, 0]).x;
    pane.style.clipPath = 'inset(0 0 0 ' + lx + 'px)';
  }

  /* 어떤 RGB 를 오른쪽에 둘까 — 지금 켜 둔 판정과 **같은 출처**의 것을 고른다.
     출처가 다르면 자세·평면이 달라 두 반쪽이 어긋난 그림이 된다. */
  function splitPick() {
    var rgbs = layers.filter(function (l) { return l.kind === 'rgba' || l.kind === 'rgb'; });
    if (!rgbs.length) return null;
    var on = Object.keys(st).filter(function (k) { return st[k].layer; });
    for (var i = 0; i < on.length; i++) {
      var src = (layers.find(function (l) { return l.id === on[i]; }) || {}).src;
      var m = rgbs.find(function (l) { return l.src === src; });
      if (m) return m.id;
    }
    return rgbs[0].id;
  }

  function splitClear() {
    if (sp.layer) { map.removeLayer(sp.layer); sp.layer = null; }
    if (sp.url) { URL.revokeObjectURL(sp.url); sp.url = null; }
    sp.id = null;
  }

  function splitLoad() {
    if (!sp.on || !curDate) return;
    var want = splitPick();
    if (!want) { $('split-src').textContent = '해당 촬영일 RGB 없음'; return; }
    if (want === sp.id && sp.layer) { splitClip(); return; }
    splitClear();
    sp.id = want;
    var ly = layers.find(function (l) { return l.id === want; }) || {};
    $('split-src').textContent = '오른쪽: ' + (ly.label || want);
    if (sp.busy) return;

    sp.busy = true;
    fetch('api/viewer/layer?date=' + curDate + '&id=' + want + '&mode=' + mode)
      .then(function (r) {
        if (!r.ok) throw new Error('split ' + r.status);
        var b = JSON.parse(r.headers.get('X-Bounds'));
        return r.blob().then(function (bl) { return { b: b, u: URL.createObjectURL(bl) }; });
      })
      .then(function (o) {
        if (!sp.on || sp.id !== want) { URL.revokeObjectURL(o.u); return; }
        sp.url = o.u;
        sp.layer = L.imageOverlay(o.u, [[o.b[1], o.b[0]], [o.b[3], o.b[2]]],
                                  { pane: 'rgbSplit', interactive: false }).addTo(map);
        splitClip();
      })
      .catch(function (e) { $('split-src').textContent = '오른쪽 RGB 실패: ' + e.message; })
      .finally(function () { sp.busy = false; });
  }

  function splitSet(on) {
    sp.on = on;
    $('split').checked = on;
    $('swipe').hidden = !on;
    if (!on) { splitClear(); $('split-src').textContent = ''; return; }
    splitPane();
    splitClip();          // 그림이 오기 전에도 선은 바로 보이게
    splitLoad();
  }

  function splitInit() {
    $('split').onchange = function (e) { splitSet(e.target.checked); };

    var bar = $('swipe'), dragging = false;
    function at(ev) {
      var r = $('vw-map').getBoundingClientRect();
      var x = (ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left;
      sp.f = Math.min(0.98, Math.max(0.02, x / r.width));
      splitClip();
    }
    bar.addEventListener('pointerdown', function (ev) {
      dragging = true; bar.classList.add('drag');
      bar.setPointerCapture(ev.pointerId); ev.preventDefault();
    });
    bar.addEventListener('pointermove', function (ev) { if (dragging) at(ev); });
    bar.addEventListener('pointerup', function (ev) {
      dragging = false; bar.classList.remove('drag');
      try { bar.releasePointerCapture(ev.pointerId); } catch (e) { /* 이미 놓였다 */ }
    });
    map.on('move zoom zoomend resize viewreset', splitClip);
  }

  /* ── 판독 — 물가 편중 한 줄(패널) + 지도 아래 스트립 ───────────
     1.0 이면 편중 없음. map-tool 은 3 이상을 경고로 본다.
     스트립의 큰 숫자는 **표시 화소 중앙값** — 지금 얹은 층이 대체로 어느 값인가다. */
  function showStats(s) {
    if (s.shore_ratio == null) { $('shore-stat').textContent = ''; }
    else {
      var r = s.shore_ratio;
      $('shore-stat').innerHTML =
        '상위 10% 판정의 <b>물가 편중 ' + r.toFixed(2) + '배</b>' +
        (r >= 3 ? ' · 경계 인공물 의심' : '') +
        ' · 표시 화소 ' + s.n.toLocaleString() +
        ' · 중앙 ' + s.median.toFixed(4);
      $('shore-stat').className = 'note' + (r >= 3 ? ' warn' : '');
    }
    fillReadout(s);
  }

  function fillReadout(s) {
    var big = $('roBig');
    if (!big) return;
    $('roCut').textContent = shoreM + ' m';

    if (!s || s.median == null) {
      /* 드론 RGB 처럼 값이 아닌 층만 켜져 있으면 잴 것이 없다. 빈 칸을 두지 말고
         무엇을 켜야 숫자가 나오는지 적는다 — 화면이 고장 난 줄 알면 안 된다. */
      big.textContent = '—';
      $('roShore').textContent = '—';
      $('roN').textContent = '—';
      var onCount = Array.prototype.filter.call(
        root.querySelectorAll('#layers input[type="checkbox"]'),
        function (c) { return c.checked; }).length;
      $('roNote').innerHTML = onCount
        ? '현재 레이어는 값 없는 영상 · <b>NDCI</b> 레이어 선택 시 분포 표시'
        : '오른쪽에서 레이어 선택';
      return;
    }

    big.textContent = s.median.toFixed(3);
    $('roN').textContent = s.n == null ? '—' : s.n.toLocaleString();

    var r = s.shore_ratio, el = $('roShore');
    el.textContent = r == null ? '—' : r.toFixed(2) + '배';
    el.className = 'num' + (r != null && r >= 3 ? ' hi' : '');

    $('roNote').innerHTML = r == null ? ''
      : r >= 3
        ? '상위 10% 판정의 물가 편중 <b>' + r.toFixed(2) + '배</b> · 경계 인공물 의심'
        : '물가 편중 양호';
  }

  function fit() {
    var b = null;
    Object.keys(st).forEach(function (k) {
      if (st[k].bounds && st[k].layer) b = b ? b.extend(st[k].bounds) : L.latLngBounds(st[k].bounds);
    });
    if (b) { if (visible()) map.fitBounds(b, { padding: [24, 24] }); else needFit = true; }
  }

  /* ── 셸이 부르는 것 ──────────────────────────────────────── */
  function mount(el) {
    root = el;
    return fetch('viewer.html').then(function (r) { return r.text(); }).then(function (html) {
      root.innerHTML = html;
      init();
      return loadDates();
    });
  }
  function show() {
    active = true;
    if (!map) return;
    /* 숨겨진 동안 크기가 0 이었다 — 다시 재고, 미뤄 둔 범위 맞추기를 한다.
       셸이 hidden 을 떼는 것과 순서가 어긋날 수 있어 몇 번 더 살핀다. */
    (function settle(n) {
      setTimeout(function () {
        if (!active) return;
        if (!visible()) { if (n < 6) settle(n + 1); return; }
        map.invalidateSize();
        if (needFit) fit();
        if (sp.on) splitClip();
      }, n ? 120 : 30);
    })(0);
  }
  function hide() { active = false; }
  function open(d) {
    if (!map) return;
    if (d) pickDate(d);
    else if (!curDate && dates.length) pickDate(dates[0]);
  }

  window.VIEWER = { mount: mount, show: show, hide: hide, open: open };
})();
