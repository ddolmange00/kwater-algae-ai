/* 부트 · 배선. (길찾기는 nav.js, 새 화면은 pages.js, 작업 표시는 jobsui.js)
 *
 * 그리기 순서는 하나다: 상태를 바꾸고 `render()` 를 부른다. 조각들은 자기가 무엇을
 * 다시 그릴지만 알고 서로를 안 부른다 — 조각끼리 부르기 시작하면 어느 것이 먼저
 * 도는지에 결과가 달라진다. */
'use strict';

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
  b.onclick = function () { setPage('alert'); };
}

function renderFootSrc() {
  if (!S.cfg) return;
  $('foot-src').innerHTML = S.cfg.source === 'demo'
    ? '표시 값은 <b>표본</b> · 실제 산출물 등록 시 자동 대체 '
      + '(v9/demo/make.py).'
    : '자료: v8/data/' + esc(S.cfg.primary) + '/index · 산출 '
      + esc((S.st && S.st.source) || 'v1') + ' 반사율';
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
  renderRail();
  wireRegionChip();
  initUser();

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
  hook(renderMap);
  hook(renderHotList);
  hook(renderSites);
  hook(renderHistory);
  hook(renderTrend);
  hook(renderAlerts);
  hook(renderOps);
  hook(renderInfo);
  hook(renderRail);
  hook(renderSide);
  hook(renderRegion);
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
    + 'border-color:var(--warn);color:var(--warn)"><b>화면 스크립트 오류</b>'
    + esc((e.message || '') + ' — ' + (e.filename || '').split('/').pop()
          + ':' + (e.lineno || '?')) + '</div>';
});

function boot() {
  initSplash();
  loadConfig()
    .then(function (c) {
      /* 빈 상태 — 표본을 만들지 않으면(--no-demo) 색인이 하나도 없을 수 있다. 예전에는
       * 여기서 막다른 안내만 띄웠는데, 그러면 nav 가 안 떠 산출 탭에도 못 가 원본을
       * 구울 수 없었다. 이제는 셸을 띄우고 산출 › 촬영일로 착지시킨다 — 거기서 구우면
       * 색인이 생기고, 새로고침하면 현황이 채워진다. render() 는 훅마다 try/catch 라
       * S.st 가 없어도 안전하다(state.js:render). */
      var empty = !c.dates || !c.dates.length;
      var load = empty
        ? Promise.resolve()
        : Promise.all([loadSeries(), loadOps(), loadSites(), loadDate(c.dates[0])]);
      return load.then(function () {
        $('boot').hidden = true;
        initUI();
        render();
        initJobsUI();
        checkSetupBanner();
        var r = empty ? { id: 'dates', arg: null }
                      : (routeFromHash() || { id: 'now', arg: null });
        setPage(r.id, r.arg, true);
        window.addEventListener('hashchange', function () {
          var t = routeFromHash();
          if (t && (t.id !== S.tab || t.arg)) setPage(t.id, t.arg, true);
        });
      });
    })
    .catch(function (e) {
      console.error(e);
      fail('불러오기 실패', String(e.message || e));
    });
}

boot();
