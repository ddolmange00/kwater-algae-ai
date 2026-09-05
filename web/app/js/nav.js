/* 길찾기 — 레일(큰 갈래) · 사이드바(그 갈래의 화면) · 주소(#화면/인자).
 *
 * 앱 넷이 한 화면이 되면서 GNB 네 탭이 갈래 넷 × 화면 열여덟이 됐다. 갈래는 **누가
 * 언제 쓰나**로 나눴다 — 현장(담당자가 매일) · 산출·모델·설정(관리자가 가끔). 현장
 * 사람이 라벨링·학습 옆에서 헤매지 않게 하려는 것이다.
 *
 * 화면 하나 = 판(pane) 하나 = `#pane-<id>`. 주소는 `#<id>` 또는 `#<id>/<인자>`
 * (예: #label/20221013 → 라벨링 그 날짜). 상황실이 「경보 화면」 링크를 그대로 붙여
 * 보낼 수 있어야 하므로 옛 주소(#now #alert #ops #info)는 그대로 통한다. */
'use strict';

var ICON = {
  waves: '<path d="M3 7c2 0 2-1.6 4-1.6s2 1.6 4 1.6 2-1.6 4-1.6 2 1.6 4 1.6"/><path d="M3 12c2 0 2-1.6 4-1.6s2 1.6 4 1.6 2-1.6 4-1.6 2 1.6 4 1.6"/><path d="M3 17c2 0 2-1.6 4-1.6s2 1.6 4 1.6 2-1.6 4-1.6 2 1.6 4 1.6"/>',
  layers: '<path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/><path d="M3 18l9 5 9-5"/>',
  nodes: '<circle cx="6" cy="6" r="2.6"/><circle cx="18" cy="6" r="2.6"/><circle cx="12" cy="18" r="2.6"/><path d="M8.6 6h6.8M7.3 8.3l3.4 7.3M16.7 8.3l-3.4 7.3"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M18.7 5.3l-2.1 2.1M7.4 16.6l-2.1 2.1"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  map: '<path d="M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2z"/><path d="M9 4v14M15 6v14"/>',
  bell: '<path d="M6 16v-5a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
  flag: '<path d="M5 21V4"/><path d="M5 4h12l-2 4 2 4H5"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  grid: '<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M12 15h5"/>',
  book: '<path d="M4 4h6a3 3 0 0 1 3 3v13a2 2 0 0 0-2-2H4z"/><path d="M20 4h-6a3 3 0 0 0-3 3v13a2 2 0 0 1 2-2h7z"/>',
  pen: '<path d="M4 20l4-1L18 9l-3-3L5 16z"/><path d="M13 8l3 3"/>',
  play: '<path d="M7 4l12 8-12 8z"/>',
  cube: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12v9M12 12L4 7.5"/>',
  eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  bars: '<path d="M4 20v-9M10 20V4M16 20v-7M2 20h20"/>',
  sliders: '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
  folder: '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  pin: '<path d="M12 21s7-6.1 7-11a7 7 0 1 0-14 0c0 4.9 7 11 7 11z"/><circle cx="12" cy="10" r="2.6"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><circle cx="17" cy="9" r="2.5"/><path d="M15.5 14.5a5 5 0 0 1 6 5"/>',
  download: '<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 20h16"/>',
  chev: '<path d="M6 9l6 6 6-6"/>',
  cloud: '<path d="M7 18a4 4 0 0 1-.5-8A5.5 5.5 0 0 1 17 8.5a3.5 3.5 0 0 1 .5 7z"/><path d="M7 18h10.5"/>',
  sun: '<circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.2 5.2l1.4 1.4M17.4 17.4l1.4 1.4M18.8 5.2l-1.4 1.4M6.6 17.4l-1.4 1.4"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.5 3 14.5 0 18M12 3c-3 3.5-3 14.5 0 18"/>',
  mark: '<path d="M3 15c2 0 2-1.6 4-1.6s2 1.6 4 1.6 2-1.6 4-1.6 2 1.6 4 1.6"/><path d="M3 19.5c2 0 2-1.6 4-1.6s2 1.6 4 1.6 2-1.6 4-1.6 2 1.6 4 1.6"/><path d="M12 3.5c2.3 2.4 3.5 4.4 3.5 6a3.5 3.5 0 1 1-7 0c0-1.6 1.2-3.6 3.5-6z"/>',
  check: '<path d="M4 12.5l5 5L20 6.5"/>',
  pen: '<path d="M4 20h4L18.5 9.5a2.1 2.1 0 0 0-4-4L4 16v4z"/><path d="M13 7l4 4"/>',
};
function ico(n) {
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
    + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICON[n] || '') + '</svg>';
}

/* 갈래 → 묶음 → 화면. `count` 는 오른쪽 작은 숫자, `app` 은 도구 판(라벨링·학습·뷰어). */
var NAV = [
  { id: 'field', label: '현장', icon: 'waves', groups: [
    { title: '대응', items: [
      { id: 'now',   label: '현황', icon: 'map' },
      { id: 'alert', label: '경보', icon: 'bell', hot: true,
        count: function () { return (S.st && S.st.alerts) ? S.st.alerts.length : 0; } },
      { id: 'ops',   label: '대응', icon: 'flag',
        count: function () {
          return ((S.ops && S.ops.tickets) || []).filter(function (t) { return t.status !== '완료'; }).length;
        } },
      { id: 'hist',  label: '이력', icon: 'calendar',
        count: function () { return S.cfg ? (S.cfg.dates || []).length : 0; } },
    ] },
    { title: '분석', items: [
      { id: 'stats',    label: '통계', icon: 'bars' },
      { id: 'forecast', label: '예측', icon: 'sun' },
      { id: 'wx', label: '날씨', icon: 'cloud' },
    ] },
  ] },
  { id: 'make', label: '산출', icon: 'layers', groups: [
    { title: '산출', items: [
      { id: 'dates',   label: '촬영일', icon: 'grid',
        count: function () { return S.pipe ? S.pipe.dates.length : 0; }, job: 'pipe' },
      { id: 'joblog',  label: '실행 로그', icon: 'terminal' },
      { id: 'methods', label: '판정 방법', icon: 'book' },
    ] },
  ] },
  { id: 'model', label: '모델', icon: 'nodes', groups: [
    { title: '자료', items: [
      { id: 'label',  label: '라벨링', icon: 'pen', app: 'LABEL', job: 'label' },
    ] },
    { title: '모델', items: [
      { id: 'train',  label: '학습', icon: 'play', app: 'TRAIN', job: 'train' },
      { id: 'models', label: '모델 목록', icon: 'cube',
        count: function () { return S.models ? S.models.models.length : 0; } },
      { id: 'compare', label: '결과 비교', icon: 'bars' },
    ] },
    /* 진단 뷰어(viewer)는 2026-08-26 메뉴에서 뺐다 — 코드(js/viewer · css/viewer.css · /api/viewer)는 둔다.
       다시 넣으려면 아래 한 줄: { title: '검토', items: [{ id: 'viewer', label: '진단 뷰어', icon: 'eye', app: 'VIEWER' }] } */
  ] },
  { id: 'setup', label: '설정', icon: 'gear', groups: [
    { title: '기준', items: [
      { id: 'rules', label: '판정·경보 기준', icon: 'sliders' },
    ] },
    { title: '환경', items: [
      { id: 'regions', label: '지역', icon: 'globe',
        count: function () { return S.regions ? S.regions.regions.length : 0; } },
      { id: 'paths', label: '폴더·포트', icon: 'folder' },
      { id: 'weather', label: '기상청 API', icon: 'sun' },
      { id: 'sites', label: '감시구역', icon: 'pin',
        count: function () { return S.settings ? S.settings.sites.length : 0; } },
      { id: 'crew',  label: '담당자·장비', icon: 'users' },
      { id: 'audit', label: '작업 기록', icon: 'terminal' },
    ] },
  ] },
  { id: 'help', label: '도움말', icon: 'book', bottom: true, groups: [
    { title: '도움말', items: [
      { id: 'g-start',   label: '시작하기', icon: 'play' },
      { id: 'g-field',   label: '현장', icon: 'waves' },
      { id: 'g-make',    label: '산출', icon: 'layers' },
      { id: 'g-model',   label: '모델', icon: 'nodes' },
      { id: 'g-setup',   label: '설정', icon: 'gear' },
      { id: 'g-trouble', label: '문제 해결', icon: 'info' },
    ] },
  ] },
  { id: 'about', label: '정보', icon: 'info', bottom: true, groups: [
    { title: '정보', items: [
      { id: 'info',    label: '눈금·출처', icon: 'info' },
      { id: 'wizard',  label: '설치 마법사', icon: 'download', job: 'pip' },
    ] },
  ] },
];

var PAGES = {}, CATS = {};
NAV.forEach(function (c) {
  CATS[c.id] = c;
  c.groups.forEach(function (g) {
    g.items.forEach(function (it) { it.cat = c.id; PAGES[it.id] = it; });
  });
});
/* 옛 주소 — GNB 시절 탭 이름은 그대로 살린다 */
var ALIAS = { field: 'now', make: 'dates', model: 'label', setup: 'rules', about: 'info', help: 'g-start' };

function catFirst(cid) { return CATS[cid].groups[0].items[0].id; }

/* ── 2차 사이드바 접기 ──────────────────────────────────────────────
 * 마크(레일 맨 위)가 접고 편다. 접힌 채로 레일 아이콘을 누르면 펴진다 — 갈래를 골랐다는
 * 것은 그 안의 화면 목록을 보겠다는 뜻이다. 라벨링 작업 화면이 열리면 알아서 접힌다
 * (캔버스가 넓어야 한다 · 라벨링 app.js 가 nuri:work 를 쏜다). */
function sideOpen(open) {
  document.querySelector('.shell').classList.toggle('side-off', !open);
  if (open && window.map && S.tab === 'now') setTimeout(function () { map.invalidateSize(); }, 200);
}
function sideIsOpen() { return !document.querySelector('.shell').classList.contains('side-off'); }

/* ── 레일 ────────────────────────────────────────────────────────── */
function renderRail() {
  var box = $('rail');
  if (!box.dataset.done) {
    box.dataset.done = '1';
    on($('rail-mark'), 'click', function () { sideOpen(!sideIsOpen()); });
    on($('pane-label'), 'nuri:work', function () { sideOpen(false); });
    NAV.forEach(function (c) {
      var b = el('button', 'sh-rail-i' + (c.bottom ? ' bottom' : ''));
      b.dataset.cat = c.id;
      b.title = c.label;
      b.innerHTML = ico(c.icon) + '<span>' + esc(c.label) + '</span><i class="dot" hidden></i>';
      on(b, 'click', function () {
        sideOpen(true);
        setPage(S.cat === c.id && PAGES[S.tab].cat === c.id ? S.tab : catFirst(c.id));
      });
      (c.bottom ? $('rail-bottom') : $('rail-top')).appendChild(b);
    });
  }
  var n = (S.st && S.st.alerts) ? S.st.alerts.length : 0;
  Array.prototype.forEach.call(box.querySelectorAll('.sh-rail-i[data-cat]'), function (b) {
    b.classList.toggle('on', b.dataset.cat === S.cat);
    if (b.dataset.cat === 'field') {
      var d = b.querySelector('.dot');
      d.hidden = !n; d.textContent = n;
    }
  });
}

/* ── 사이드바 ────────────────────────────────────────────────────── */
function groupKey(cid, i) { return 'nuri-sg-' + cid + '-' + i; }

function renderSide() {
  var c = CATS[S.cat], box = clear($('side'));
  if (!c) return;
  c.groups.forEach(function (g, gi) {
    var closed = false;
    try { closed = localStorage.getItem(groupKey(c.id, gi)) === '1'; } catch (e) { /* 사생활 모드 */ }
    var G = el('div', 'side-g' + (closed ? ' closed' : ''));
    var h = el('button', 'side-gh', esc(g.title) + ico('chev'));
    on(h, 'click', function () {
      G.classList.toggle('closed');
      try { localStorage.setItem(groupKey(c.id, gi), G.classList.contains('closed') ? '1' : '0'); } catch (e) { /* */ }
    });
    G.appendChild(h);
    g.items.forEach(function (it) {
      var b = el('button', 'side-i' + (it.id === S.tab ? ' on' : ''));
      b.dataset.page = it.id;
      var extra = '';
      var cnt = it.count ? it.count() : 0;
      var job = it.job ? jobFor(it.job) : null;
      if (job) {
        extra = '<i class="run' + (job.state === 'error' ? ' err' : '') + '" title="'
          + esc(job.label + ' ' + (job.target || '') + ' · ' + (job.state === 'running' ? '진행 중' : '실패')) + '"></i>';
      } else if (cnt) {
        extra = '<span class="cnt' + (it.hot ? ' hot' : '') + '">' + cnt + '</span>';
      }
      b.innerHTML = ico(it.icon) + '<span>' + esc(it.label) + '</span>' + extra;
      on(b, 'click', function () { setPage(it.id); });
      G.appendChild(b);
    });
    box.appendChild(G);
  });
  /* 좁은 화면(사이드바가 가로 띠)에서는 고른 줄이 띠 밖에 있을 수 있다 — 보이게 민다.
     화면이 **바뀐 그때 한 번**만. 작업 폴링(jobsui.js)도 이 함수를 1.5초마다 부르는데,
     그때마다 밀면 손으로 띠를 넘기는 사람과 싸운다. block:'nearest' 라 본문은 안 움직인다. */
  if (renderSide.scrolledFor !== S.tab && window.matchMedia && window.matchMedia('(max-width: 960px)').matches) {
    renderSide.scrolledFor = S.tab;
    var cur = box.querySelector('.side-i.on');
    if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: 'nearest', inline: 'center' });
  }
}

/** 이 화면과 얽힌 작업 — 사이드바 줄 끝의 점. 도는 것이 우선, 그다음 실패한 것. */
function jobFor(kind) {
  var list = (window.JOBS && JOBS.list) || [];
  var mine = list.filter(function (j) {
    if (kind === 'pipe') return ['auto', 'sfm', 'build', 'rgbview', 'infer', 'index'].indexOf(j.kind) >= 0;
    if (kind === 'label') return j.kind === 'pre' || j.kind === 'ai';
    return j.kind === kind;   /* train · pip */
  });
  return mine.filter(function (j) { return j.state === 'running'; })[0]
    || mine.filter(function (j) { return j.state === 'error' && !JOBS.dismissed[j.id]; })[0] || null;
}

function renderCrumb() {
  var pg = PAGES[S.tab], c = CATS[S.cat];
  $('crumb').innerHTML = '<span>' + esc(c.label) + '</span><i>›</i>' + esc(pg.label);
  document.title = pg.label + ' · 녹조누리';
}

/* ── 화면 바꾸기 ─────────────────────────────────────────────────── */
function setPage(id, arg, silent) {
  if (ALIAS[id]) id = ALIAS[id];
  var pg = PAGES[id];
  if (!pg) return;
  var prev = PAGES[S.tab];
  if (prev && prev !== pg && prev.leave) prev.leave();
  S.tab = id; S.cat = pg.cat;
  Object.keys(PAGES).forEach(function (k) {
    var p = $('pane-' + k);
    if (p) p.hidden = k !== id;
  });
  document.querySelector('.shell').classList.toggle('tool', !!pg.app);
  renderRail(); renderSide(); renderCrumb();
  if (pg.enter) pg.enter(arg);
  if (!silent) {
    var h = '#' + id + (arg ? '/' + arg : '');
    if (location.hash !== h) history.replaceState(null, '', h);
    window.scrollTo(0, 0);
  }
}
/* 옛 이름 — detail.js 가 지시를 만든 뒤 setTab('ops') 를 부른다 */
function setTab(id, silent) { setPage(id, null, silent); }

function routeFromHash() {
  var h = location.hash.slice(1);
  if (!h) return null;
  var parts = h.split('/');
  var id = ALIAS[parts[0]] || parts[0];
  return PAGES[id] ? { id: id, arg: parts[1] || null } : null;
}
