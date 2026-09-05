/* 부트 · 배선. (길찾기는 nav.js, 새 화면은 pages.js, 작업 표시는 jobsui.js)
 *
 * 그리기 순서는 하나다: 상태를 바꾸고 `render()` 를 부른다. 조각들은 자기가 무엇을
 * 다시 그릴지만 알고 서로를 안 부른다 — 조각끼리 부르기 시작하면 어느 것이 먼저
 * 도는지에 결과가 달라진다. */
'use strict';

/* 상단 배지 — **발효된 단계마다 알약 하나**.
 *
 * 최고 단계 하나로 「2단계 · 6건」이면 그 6건이 전부 2단계인지 2단계 하나에
 * 나머지가 확인인지 구별되지 않는다. 단계마다 제 색으로 따로 세운다.
 * 발효되지 않은 단계는 아예 안 띄운다 — 0 을 늘어놓으면 눈금만 길어진다.
 *
 * 「확인」만 '경보' 를 안 붙인다. 녹조가 얼마나 심한가가 아니라 **판정을 얼마나
 * 믿을지**를 말하는 다른 축이라, 「확인 경보」는 없는 등급을 만드는 말이 된다.
 *
 * CSS 는 **shell.css 에 있다** — `.sh-top` 은 `.nr` 스코프 바깥이라
 * components.css 에 넣으면 `.nr .lvpip` 로 갇혀 영영 안 먹는다. */
var LV_ORDER = ['3단계', '2단계', '1단계', '확인'];

function renderBadge() {
  var evs = (S.st && S.st.alerts) || [];
  var b = $('alert-badge');
  var dummy = (S.cfg && S.cfg.source === 'dummy') || (S.st && S.st.source === 'dummy');
  var n = {};
  evs.forEach(function (e) { n[e.level] = (n[e.level] || 0) + 1; });
  var on = LV_ORDER.filter(function (lv) { return n[lv]; });

  b.className = 'alert-badge lvset';
  b.removeAttribute('style');
  b.innerHTML = (dummy ? '<span class="dummy-pill" title="더미 데이터 생성.bat으로 만든 도움말·교육용 자료">연습 데이터</span>' : '') + (on.length
    ? on.map(function (lv) {
      var what = lv === '확인' ? '확인 ' + n[lv] + '건'
                               : lv + ' 경보 ' + n[lv] + '개 발효 중';
      /* <em> = 휴대폰용 짧은 글(「2단계 5」). 어느 쪽을 보일지는 shell.css 가 폭으로 정한다 */
      return '<span class="lvpip" style="--pip:var(--lv-' + lv + ')" title="'
        + esc(what) + '"><i></i><b>' + esc(what) + '</b><em>' + esc(lv + ' ' + n[lv]) + '</em></span>';
    }).join('')
    : '<span class="lvnone">발효 중인 경보 없음</span>');
  b.title = on.length ? '발효 ' + evs.length + '건 — 누르면 경보 화면' : '발효 중인 경보 없음';
  b.onclick = function () { setPage('alert'); };
}

function renderFootSrc() {
  if (!S.cfg) return;
  $('foot-src').innerHTML = S.cfg.dates && S.cfg.dates.length
    ? (S.cfg.source === 'dummy' ? '<b>연습 데이터</b> · ' : '')
      + '자료: greenalgae/data/' + esc(S.cfg.primary) + '/index · 산출 '
      + esc((S.st && S.st.source) || 'v1') + ' 반사율'
    : '색인된 촬영일 없음 · 산출 › 촬영일에서 전처리·산출하면 채워집니다';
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
  hook(renderSuspects);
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
      /* 빈 상태 — 표본은 없다. 색인이 하나도 없으면 비어 있다고 보인다. 예전에는
       * 여기서 막다른 안내만 띄웠는데, 그러면 nav 가 안 떠 산출 탭에도 못 가 원본을
       * 산출할 수 없었다. 이제는 셸을 띄우고 산출 › 촬영일로 착지시킨다 — 거기서 처리하면
       * 색인이 생기고, 새로고침하면 현황이 채워진다. render() 는 훅마다 try/catch 라
       * S.st 가 없어도 안전하다(state.js:render). */
      var empty = !c.dates || !c.dates.length;
      var load = empty
        ? Promise.all([loadSeries(), loadOps(), loadSites()])
        : Promise.all([loadSeries(), loadOps(), loadSites(), loadDate(c.dates[0])]);
      return load.then(function () {
        $('boot').hidden = true;
        initUI();
        render();
        initJobsUI();
        checkSetupBanner();
        var r = routeFromHash() || { id: 'now', arg: null };
        /* 휴대폰(레일이 바닥 띠)에는 데이터·학습 갈래가 없다(shell.css). 그 주소로 들어오면 현황으로. */
        if (window.matchMedia && window.matchMedia('(max-width: 960px)').matches
            && PAGES[r.id] && (PAGES[r.id].cat === 'make' || PAGES[r.id].cat === 'model')) r = { id: 'now', arg: null };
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
