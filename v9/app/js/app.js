/* 부트 · 탭 · 배선.
 *
 * 그리기 순서는 하나다: 상태를 바꾸고 `render()` 를 부른다. 조각들은 자기가 무엇을
 * 다시 그릴지만 알고 서로를 안 부른다 — 조각끼리 부르기 시작하면 어느 것이 먼저
 * 도는지에 결과가 달라진다. */
'use strict';

/* 상단 유틸 탭 — 원본 [날씨·전국·폭염·태풍].
 * 지금 자료가 있는 것은 회남수역 하나뿐이라 나머지는 **왜 못 쓰는지**를 달고 잠근다.
 * 잠긴 탭을 아예 지우지 않는 이유는, 무엇이 들어오면 켜지는지가 화면에 남아야
 * 자료를 받아 올 사람이 무엇을 달라고 할지 알기 때문이다. */
var SCOPES = [
  { id: 'hoenam', label: '회남수역', why: null },
  { id: 'all', label: '대청호 전역',
    why: '회남수역 밖은 아직 촬영하지 않았습니다' },
  { id: 'scum', label: '스컴',
    why: '스컴 후처리(v8/scum)를 돌린 촬영일이 아직 색인에 없습니다' },
  { id: 'compare', label: '판정 비교',
    why: '이 촬영일에는 견줄 판정이 하나뿐입니다 (AI 판정은 v8/detect/infer.py 로 굽습니다)' },
];

var TABS = [
  { id: 'now', label: '현황' },
  { id: 'alert', label: '경보' },
  { id: 'ops', label: '대응' },
  { id: 'info', label: '정보' },
];

function renderScopes() {
  var box = $('scope-tabs');
  if (box.dataset.done) return;
  box.dataset.done = '1';
  SCOPES.forEach(function (s, i) {
    var b = el('button', i === 0 ? 'on' : '');
    b.textContent = s.label;
    b.setAttribute('role', 'tab');
    if (s.why) {
      b.disabled = true; b.style.opacity = '.45'; b.style.cursor = 'not-allowed';
      b.title = s.why;
    }
    box.appendChild(b);
  });
}

function renderGnb() {
  var box = $('gnb');
  if (!box.dataset.done) {
    box.dataset.done = '1';
    TABS.forEach(function (t) {
      var b = el('button');
      b.dataset.t = t.id;
      b.setAttribute('role', 'tab');
      b.innerHTML = esc(t.label) + '<i class="dot" hidden></i>';
      on(b, 'click', function () { setTab(t.id); });
      box.appendChild(b);
    });
  }
  Array.prototype.forEach.call(box.children, function (b) {
    b.classList.toggle('on', b.dataset.t === S.tab);
    var dot = b.querySelector('.dot');
    var n = (S.st && S.st.alerts) ? S.st.alerts.length : 0;
    if (b.dataset.t === 'alert') { dot.hidden = !n; dot.textContent = n; }
  });
  TABS.forEach(function (t) { $('pane-' + t.id).hidden = t.id !== S.tab; });
}

function renderBadge() {
  var evs = (S.st && S.st.alerts) || [];
  var top = S.st && S.st.alert_top;
  var b = $('alert-badge');
  if (!evs.length) {
    b.className = 'alert-badge quiet';
    b.innerHTML = '<i></i><span>발효 중인 경보 없음</span>';
  } else {
    b.className = 'alert-badge';
    b.style.borderColor = 'var(--lv-' + top.level + ')';
    b.style.color = 'var(--lv-' + top.level + ')';
    b.innerHTML = '<i style="background:var(--lv-' + top.level + ')"></i><span>'
      + esc(top.level) + ' ' + evs.length + '건 발효중</span>';
  }
  b.onclick = function () { setTab('alert'); };
}

function renderFootSrc() {
  if (!S.cfg) return;
  $('foot-src').innerHTML = S.cfg.source === 'demo'
    ? '지금 보이는 값은 <b>표본</b>입니다 — 굽기가 들어오면 자동으로 밀려납니다 '
      + '(v9/demo/make.py).'
    : '자료: v8/data/' + esc(S.cfg.primary) + '/index · 굽기 '
      + esc((S.st && S.st.source) || 'v1') + ' 반사율';
}

function setTab(t, silent) {
  S.tab = t;
  renderGnb();
  if (t === 'now' && map) setTimeout(function () { map.invalidateSize(); }, 30);
  /* 주소에 남긴다 — 상황실이 「경보 화면」 링크를 그대로 붙여 보낼 수 있어야 한다 */
  if (!silent && location.hash.slice(1) !== t) {
    history.replaceState(null, '', '#' + t);
  }
  if (!silent) window.scrollTo({ top: 0, behavior: 'smooth' });
}

function tabFromHash() {
  var h = location.hash.slice(1);
  return TABS.some(function (t) { return t.id === h; }) ? h : null;
}

function goDate(d) {
  if (!d || d === S.date) return;
  loadDate(d).then(function () { fitted = false; render(); });
}

/* ── 조각 배선 ──────────────────────────────────────────────────── */
function seg(id, key, after) {
  var box = $(id);
  if (!box) return;
  Array.prototype.forEach.call(box.children, function (b) {
    on(b, 'click', function () {
      S[key] = b.dataset.v;
      Array.prototype.forEach.call(box.children, function (x) {
        x.classList.toggle('on', x === b);
      });
      (after || render)();
    });
  });
}

function initUI() {
  renderScopes();
  renderGnb();

  on($('d-prev'), 'click', function () {
    var i = S.cfg.dates.indexOf(S.date);
    if (i >= 0 && i < S.cfg.dates.length - 1) goDate(S.cfg.dates[i + 1]);
  });
  on($('d-next'), 'click', function () {
    var i = S.cfg.dates.indexOf(S.date);
    if (i > 0) goDate(S.cfg.dates[i - 1]);
  });
  on($('d-sel'), 'change', function () { goDate(this.value); });

  seg('site-seg', 'siteView', renderSites);
  seg('ops-seg', 'opsView', renderOps);
  seg('trend-seg', 'trendKind', renderTrend);
  seg('trend-view', 'trendView', renderTrend);

  on($('theme-btn'), 'click', function () {
    var r = document.documentElement;
    var cur = r.getAttribute('data-theme');
    var next = cur === 'dark' ? 'light' : cur === 'light' ? '' : 'dark';
    if (next) r.setAttribute('data-theme', next); else r.removeAttribute('data-theme');
    try { localStorage.setItem('nuri-theme', next); } catch (e) { /* 사생활 모드 */ }
  });
  try {
    var saved = localStorage.getItem('nuri-theme');
    if (saved) document.documentElement.setAttribute('data-theme', saved);
  } catch (e) { /* 저장소가 막혀 있어도 화면은 떠야 한다 */ }

  var t = null;
  window.addEventListener('resize', function () {
    clearTimeout(t);
    t = setTimeout(function () { renderTrend(); }, 160);
  });

  hook(renderPlace);
  hook(renderHero);
  hook(renderQuality);
  hook(renderMap);
  hook(renderHotList);
  hook(renderSites);
  hook(renderHistory);
  hook(renderTrend);
  hook(renderAlerts);
  hook(renderOps);
  hook(renderScum);
  hook(renderInfo);
  hook(renderGnb);
  hook(renderBadge);
  hook(renderFootSrc);
}

function fail(msg, detail) {
  $('boot').hidden = false;
  $('boot').innerHTML = '<div class="empty" style="max-width:640px;margin:0 auto">'
    + '<b>' + esc(msg) + '</b>' + esc(detail || '') + '</div>';
}

/* 스크립트가 죽으면 반쯤 그려진 화면이 남는다 — 상황실이 그것을 "녹조가 없다" 로
 * 읽으면 안 되므로, 조용히 죽지 말고 무엇이 터졌는지 화면에 적는다. */
window.addEventListener('error', function (e) {
  var box = $('boot');
  if (!box) return;
  box.hidden = false;
  box.innerHTML = '<div class="empty" style="max-width:760px;margin:0 auto;'
    + 'border-color:var(--warn);color:var(--warn)"><b>화면 스크립트가 멈췄습니다</b>'
    + esc((e.message || '') + ' — ' + (e.filename || '').split('/').pop()
          + ':' + (e.lineno || '?')) + '</div>';
});

function boot() {
  loadConfig()
    .then(function (c) {
      if (!c.dates || !c.dates.length) {
        fail('색인된 촬영일이 없습니다',
          '표본조차 없습니다. python v9/demo/make.py 로 표본을 만들거나, '
          + 'python v8/build.py <날짜> → python v8/index.py 로 진짜 자료를 구우십시오.');
        throw new Error('no dates');
      }
      return Promise.all([loadSeries(), loadOps(), loadDate(c.dates[0])]);
    })
    .then(function () {
      $('boot').hidden = true;
      S.tab = tabFromHash() || 'now';
      TABS.forEach(function (t) { $('pane-' + t.id).hidden = t.id !== S.tab; });
      initUI();
      render();
      window.addEventListener('hashchange', function () {
        var t = tabFromHash();
        if (t && t !== S.tab) setTab(t, true);
      });
    })
    .catch(function (e) {
      if (String(e.message) !== 'no dates') {
        console.error(e);
        fail('불러오지 못했습니다', String(e.message || e));
      }
    });
}

boot();
