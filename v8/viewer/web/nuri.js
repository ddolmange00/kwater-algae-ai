/* 녹조누리 껍데기 어댑터 — app.js 를 다시 쓰지 않고 그 위에 씌운다.
 *
 * app.js 가 이 화면의 진실이다(어느 층을 어떻게 얹는가). 여기서는 그 결과를
 * **녹조누리 자리**에 옮겨 담기만 한다:
 *
 *     #dates 버튼 목록  →  촬영일 드롭다운 + ◀▶      (원본의 날짜 넘기기)
 *     #base 세그먼트    →  지도 위 배경 칩            (원본의 .map-layer-buttons)
 *     showStats(st)     →  히어로 큰 숫자 + 3분할     (원본의 33.5℃ 자리)
 *
 * 이렇게 두면 나중에 녹조누리 탭으로 합칠 때 옮길 것이 이 파일 하나다.
 */
'use strict';

(function () {
  var Q = function (id) { return document.getElementById(id); };

  /* ── 촬영일: 숨긴 #dates 버튼을 드롭다운으로 비춘다 ─────────────── */
  function syncDates() {
    var src = Q('dates'), sel = Q('dSel');
    if (!src || !sel) return;
    var btns = [].slice.call(src.children);
    if (sel.dataset.n !== String(btns.length)) {
      sel.innerHTML = '';
      btns.forEach(function (b) {
        var o = document.createElement('option');
        o.value = b.dataset.d;
        o.textContent = b.textContent;
        sel.appendChild(o);
      });
      sel.dataset.n = String(btns.length);
    }
    var cur = btns.filter(function (b) { return b.classList.contains('on'); })[0];
    if (cur) {
      sel.value = cur.dataset.d;
      Q('mapStamp').textContent = cur.textContent + ' 촬영';
    }
    var i = btns.indexOf(cur);
    Q('dPrev').disabled = i <= 0;
    Q('dNext').disabled = i < 0 || i >= btns.length - 1;
  }

  function click(d) {
    var b = [].slice.call(Q('dates').children)
      .filter(function (x) { return x.dataset.d === d; })[0];
    if (b) b.click();
  }
  function step(dir) {
    var btns = [].slice.call(Q('dates').children);
    var i = btns.findIndex(function (b) { return b.classList.contains('on'); });
    var j = i + dir;
    if (j >= 0 && j < btns.length) btns[j].click();
  }

  /* ── 배경: 숨긴 #base 세그먼트를 지도 칩으로 ────────────────────── */
  var BASE = [{ b: 'sat', n: '위성' }, { b: 'plain', n: '일반' }, { b: 'none', n: '없음' }];
  function buildChips() {
    var box = Q('baseChips'), src = Q('base');
    if (!box || !src || box.dataset.done) return;
    box.dataset.done = '1';
    BASE.forEach(function (o) {
      var c = document.createElement('button');
      c.className = 'chip' + (o.b === 'sat' ? ' on' : '');
      c.innerHTML = '<span>' + o.n + '</span>';
      c.onclick = function () {
        [].slice.call(src.children).forEach(function (b) {
          if (b.dataset.b === o.b) b.click();
        });
        [].slice.call(box.children).forEach(function (x) {
          x.classList.toggle('on', x === c);
        });
      };
      box.appendChild(c);
    });
  }

  /* ── 히어로 — showStats 를 감싼다 ────────────────────────────────
   * 원본은 물가 편중 한 줄만 냈다. 같은 자료로 녹조누리의 「큰 숫자 하나 →
   * 보조지표 셋」을 채운다. 큰 숫자는 **표시 화소의 중앙값**이다 — 지금 얹은
   * 층이 대체로 어느 값인가가 이 화면에서 제일 먼저 알아야 할 하나다. */
  var origStats = window.showStats;
  window.showStats = function (s) {
    if (typeof origStats === 'function') origStats(s);
    fillHero(s);
  };

  function fillHero(s) {
    var big = Q('heroBig'), side = Q('heroSide'), cmp = Q('heroCmp'), tag = Q('heroTag');
    if (!big) return;
    if (!s || s.median == null) {
      /* 드론 RGB 처럼 값이 아닌 층만 켜져 있으면 잴 것이 없다. 빈 칸을 두지 말고
         무엇을 켜야 숫자가 나오는지 적는다 — 화면이 고장 난 줄 알면 안 된다. */
      var n = document.querySelectorAll('.layer.on').length;
      big.textContent = '—';
      side.innerHTML = '';
      cmp.innerHTML = n
        ? '<span class="dim">지금 켠 층은 값이 아니라 그림입니다 — '
          + '<b>NDCI</b> 를 켜면 분포가 나옵니다</span>'
        : '<span class="dim">아래에서 올릴 층을 고르십시오</span>';
      tag.hidden = true;
      Q('heroTrio').innerHTML = '';
      Q('heroFacts').innerHTML =
        '<span class="g">얹는 방식 <b>'
        + (window.mode === 'maptool' ? 'map-tool' : '4326 워핑') + '</b></span>'
        + '<span class="grow"></span>'
        + '<span class="g">눈금 <b>그날 2~98% 분위수</b></span>';
      return;
    }
    big.textContent = s.median.toFixed(3);
    side.innerHTML = '중앙값';

    var r = s.shore_ratio;
    cmp.innerHTML = r == null ? '<span class="dim">물가 편중을 못 쟀습니다</span>'
      : r >= 3 ? '물가에 <b class="up">' + r.toFixed(2) + '배</b> 몰려 있습니다'
        : '물가 편중 <b>' + r.toFixed(2) + '배</b> — 고른 편입니다';

    tag.hidden = r == null;
    if (r != null) {
      tag.textContent = r >= 3 ? '경계 인공물 의심' : r >= 2 ? '물가 살펴볼 것' : '분포 고름';
      tag.style.background = r >= 3 ? 'var(--danger)' : r >= 2 ? 'var(--warn)' : 'var(--ok)';
    }

    Q('heroTrio').innerHTML = [
      ['표시 화소', s.n == null ? '—' : s.n.toLocaleString(), ''],
      ['물가 편중', r == null ? '—' : r.toFixed(2), '배'],
      ['물가 제외', (window.shoreM || 0), 'm'],
    ].map(function (t) {
      return '<li><span class="k">' + t[0] + '</span><span class="v num">' + t[1]
        + (t[2] ? '<small>' + t[2] + '</small>' : '') + '</span></li>';
    }).join('');

    Q('heroFacts').innerHTML =
      '<span class="g">얹는 방식 <b>' + (window.mode === 'maptool' ? 'map-tool' : '4326 워핑') + '</b></span>'
      + '<span class="grow"></span>'
      + '<span class="g">눈금 <b>그날 2~98% 분위수</b></span>';
  }

  /* ── 배선 ────────────────────────────────────────────────────── */
  var drewOnce = false;
  function wire() {
    buildChips();
    syncDates();
    /* showStats 는 값이 있는 층이 그려져야 불린다. 그 전에도 히어로가
       빈 칸이 아니라 「무엇을 켜야 숫자가 나오는지」를 말하게 한다. */
    if (!drewOnce && Q('heroBig')) { drewOnce = true; fillHero(null); }
    var sel = Q('dSel');
    if (sel && !sel.dataset.wired) {
      sel.dataset.wired = '1';
      sel.onchange = function () { click(this.value); };
      Q('dPrev').onclick = function () { step(-1); };
      Q('dNext').onclick = function () { step(1); };
      Q('zin').onclick = function () { if (window.map) map.zoomIn(); };
      Q('zout').onclick = function () { if (window.map) map.zoomOut(); };
    }
  }

  /* app.js 가 목록을 비동기로 채우므로 잠깐 지켜본다 (한 번 채워지면 멈춘다) */
  var tries = 0;
  var t = setInterval(function () {
    wire();
    if (Q('dSel') && Q('dSel').children.length) { syncDates(); }
    if (++tries > 40) clearInterval(t);
  }, 250);
  document.addEventListener('click', function (e) {
    if (e.target && e.target.closest && e.target.closest('#dates')) setTimeout(syncDates, 30);
  });
})();
