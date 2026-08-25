/* 검사대 어댑터 — app.js 를 다시 쓰지 않고 그 위에 씌운다.
 *
 * app.js 가 이 화면의 진실이다(어느 층을 어떻게 얹는가). 여기서는 그 결과를
 * **검사대 자리**로 옮겨 담기만 한다:
 *
 *     #dates 버튼 목록  →  머리의 촬영일 드롭다운 + ◀▶
 *     #base 세그먼트    →  지도 위 배경 칩
 *     showStats(st)     →  지도 아래 **판독 스트립**
 *
 * 판독을 오른쪽 패널이 아니라 지도 아래에 둔 것은 의도다 — 물가 슬라이더를 밀면서
 * 보는 숫자라 재는 대상(지도) 옆에 있어야 한다. 근거는 v8/webkit/MOOD.md.
 */
'use strict';

(function () {
  var Q = function (id) { return document.getElementById(id); };

  /* ── 촬영일: 숨긴 #dates 버튼을 머리의 드롭다운으로 비춘다 ─────── */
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
    if (cur) sel.value = cur.dataset.d;
    var i = btns.indexOf(cur);
    Q('dPrev').disabled = i <= 0;
    Q('dNext').disabled = i < 0 || i >= btns.length - 1;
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

  /* ── 판독 스트립 — showStats 를 감싼다 ───────────────────────────
   * 원본은 물가 편중 한 줄만 냈다. 같은 자료를 「큰 숫자 하나 + 곁수치」로 놓는다.
   * 큰 숫자는 **표시 화소 중앙값** — 지금 얹은 층이 대체로 어느 값인가다. */
  var origStats = window.showStats;
  window.showStats = function (s) {
    if (typeof origStats === 'function') origStats(s);
    fillReadout(s);
  };

  function fillReadout(s) {
    var big = Q('roBig');
    if (!big) return;
    Q('roCut').textContent = (window.shoreM || 0) + ' m';

    if (!s || s.median == null) {
      /* 드론 RGB 처럼 값이 아닌 층만 켜져 있으면 잴 것이 없다. 빈 칸을 두지 말고
         무엇을 켜야 숫자가 나오는지 적는다 — 화면이 고장 난 줄 알면 안 된다. */
      big.textContent = '—';
      Q('roShore').textContent = '—';
      Q('roN').textContent = '—';
      /* `.layer.on` 은 그림이 그려진 뒤에 붙어서 첫 로드에 안 맞는다 —
         체크박스를 직접 본다 (사람이 켠 것이 곧 진실이다) */
      var onCount = [].slice.call(
        document.querySelectorAll('#layers input[type="checkbox"]'))
        .filter(function (c) { return c.checked; }).length;
      Q('roNote').innerHTML = onCount
        ? '지금 켠 층은 값이 아니라 그림입니다 — <b>NDCI</b> 를 켜면 분포가 나옵니다'
        : '오른쪽에서 올릴 층을 고르십시오';
      return;
    }

    big.textContent = s.median.toFixed(3);
    Q('roN').textContent = s.n == null ? '—' : s.n.toLocaleString();

    var r = s.shore_ratio, el = Q('roShore');
    el.textContent = r == null ? '—' : r.toFixed(2) + '배';
    el.className = 'num' + (r != null && r >= 3 ? ' hi' : '');

    Q('roNote').innerHTML = r == null ? ''
      : r >= 3
        ? '상위 10% 판정이 물가에 <b>' + r.toFixed(2) + '배</b> 몰려 있습니다 — 경계 인공물 의심'
        : '물가 편중이 고른 편입니다';
  }

  /* ── 배선 ────────────────────────────────────────────────────── */
  var drew = false;
  function wire() {
    buildChips();
    syncDates();
    if (!drew && Q('roBig')) { drew = true; fillReadout(null); }
    var sel = Q('dSel');
    if (sel && !sel.dataset.wired) {
      sel.dataset.wired = '1';
      sel.onchange = function () {
        var b = [].slice.call(Q('dates').children)
          .filter(function (x) { return x.dataset.d === sel.value; })[0];
        if (b) b.click();
      };
      Q('dPrev').onclick = function () { step(-1); };
      Q('dNext').onclick = function () { step(1); };
    }
  }

  /* app.js 가 목록을 비동기로 채우므로 잠깐 지켜본다 */
  var tries = 0;
  var t = setInterval(function () {
    wire();
    if (++tries > 40) clearInterval(t);
  }, 250);
  document.addEventListener('click', function (e) {
    if (e.target && e.target.closest && e.target.closest('#dates')) setTimeout(syncDates, 30);
  });
  /* 물가 슬라이더를 밀면 판독의 「물가 제외」도 따라 움직여야 한다 */
  document.addEventListener('input', function (e) {
    if (e.target && e.target.id === 'shore' && Q('roCut')) {
      Q('roCut').textContent = e.target.value + ' m';
    }
  });
})();
